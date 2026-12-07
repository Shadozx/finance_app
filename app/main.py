from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sessionwarden import AuthServiceBusy
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException

from app.api.v1.endpoints import (
    accounts,
    auth,
    budgets,
    categories,
    currencies,
    health,
    statistics,
    transaction_templates,
    transactions,
    transfers,
    users,
)
from app.core.auth import password_hasher
from app.core.config import Environment, settings
from app.core.exception_handlers import (
    app_exception_handler,
    global_exception_handler,
    http_exception_handler,
    integrity_error_handler,
    password_hash_queue_full_handler,
    request_validation_handler,
)
from app.core.exceptions import REQUEST_VALIDATION_FAILED_MESSAGE, AppException
from app.core.logging_config import setup_logging
from app.core.middleware import (
    MAX_REQUEST_BODY_BYTES,
    RequestBodyLimitMiddleware,
    RequestIDMiddleware,
    SecurityHeadersMiddleware,
    UnhandledExceptionMiddleware,
)
from app.core.openapi import API_DESCRIPTION, configure_openapi, problem_response
from app.core.rate_limiter import limiter


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        password_hasher.shutdown()


is_prod = settings.ENVIRONMENT == Environment.PROD

app = FastAPI(
    title=settings.PROJECT_NAME,
    description=API_DESCRIPTION,
    version=settings.VERSION,
    lifespan=lifespan,
    docs_url=None if is_prod else "/docs",
    redoc_url=None if is_prod else "/redoc",
    openapi_url=None if is_prod else "/openapi.json",
    responses={
        422: problem_response(REQUEST_VALIDATION_FAILED_MESSAGE),
        "default": problem_response("Error"),
    },
)

setup_logging(settings)

app.state.limiter = limiter

# Innermost: BaseHTTPMiddleware calls receive inside an anyio task group, which would wrap
# the 413 raised from receive into an ExceptionGroup that FastAPI turns into a 400.
# Still inside RequestIDMiddleware, so a 413 is logged and carries X-Request-ID
app.add_middleware(RequestBodyLimitMiddleware, max_body_size=MAX_REQUEST_BODY_BYTES)

app.add_middleware(SlowAPIMiddleware)

# Inside RequestIDMiddleware and CORSMiddleware, so a 500 passes through both
# and is logged before the request context is cleared
app.add_middleware(UnhandledExceptionMiddleware)

app.add_middleware(RequestIDMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[str(origin) for origin in settings.CORS_ORIGINS],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Outermost: the layers added before it generate responses of their own (413, 500, the CORS
# preflight, and a 429 from SlowAPIMiddleware once default limits exist; the 429 of a decorated
# route comes from the exception handlers), and inside any of them those responses would leave
# without the headers.
# The preflight gets them too, so there is one rule with no exceptions; no-store does not
# affect it, since a browser caches a preflight by Access-Control-Max-Age only
app.add_middleware(SecurityHeadersMiddleware)

app.include_router(auth.router, prefix="/api/v1")
app.include_router(users.router, prefix="/api/v1")
app.include_router(categories.router, prefix="/api/v1")
app.include_router(currencies.router, prefix="/api/v1")
app.include_router(transaction_templates.router, prefix="/api/v1")
app.include_router(transactions.router, prefix="/api/v1")
app.include_router(transfers.router, prefix="/api/v1")
app.include_router(statistics.router, prefix="/api/v1")
app.include_router(budgets.router, prefix="/api/v1")
app.include_router(accounts.router, prefix="/api/v1")
app.include_router(health.router, prefix="/api/v1")

app.add_exception_handler(IntegrityError, integrity_error_handler)  # type: ignore[arg-type]
app.add_exception_handler(RequestValidationError, request_validation_handler)  # type: ignore[arg-type]
app.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore[arg-type]

# Starlette types handler as (Request, Exception); ours narrows to AppException —
# safe, Starlette only dispatches matching type
app.add_exception_handler(AppException, app_exception_handler)  # type: ignore[arg-type]
app.add_exception_handler(AuthServiceBusy, password_hash_queue_full_handler)  # type: ignore[arg-type]
app.add_exception_handler(Exception, global_exception_handler)


configure_openapi(app)

if __name__ == "__main__":
    # uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True, reload_dirs=[os.path.abspath("app")])
    uvicorn.run("app.main:app", host="0.0.0.0", port=8020, reload=False, access_log=False)

# test user
# {
#   "username": "user1234",
#   "email": "testuser1234@gmail.com",
#   "password": "qWerty12#"
# }
# {
#   "username": "testuser123456789",
#   "email": "user@example.com",
#   "password": "userTest1"
# }
