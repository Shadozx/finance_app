from uuid import UUID

from sessionwarden import SessionNotFound

from app.core.auth import AppAuthService
from app.core.exceptions import NotFoundException
from app.models import UserSession
from app.schemas import Page, UserSessionResponse

SESSION_NOT_FOUND_MESSAGE = "Session not found"


class UserSessionService:
    def __init__(self, *, auth_service: AppAuthService):
        self.auth_service = auth_service

    async def get_user_sessions(
        self,
        user_id: int,
        current_session_id: UUID,
        *,
        limit: int,
        offset: int,
    ) -> Page[UserSessionResponse]:
        page = await self.auth_service.get_user_sessions(user_id, limit=limit, offset=offset)

        return Page(
            items=[
                self._to_response(user_session, current_session_id) for user_session in page.items
            ],
            limit=page.limit,
            offset=page.offset,
            has_more=page.has_more,
        )

    async def revoke_session(self, user_id: int, session_id: UUID) -> None:
        try:
            await self.auth_service.revoke_session(user_id, session_id)
        except SessionNotFound as err:
            raise NotFoundException(SESSION_NOT_FOUND_MESSAGE) from err

    async def revoke_other_sessions(self, user_id: int, current_session_id: UUID) -> None:
        await self.auth_service.revoke_other_sessions(
            user_id, current_session_id=current_session_id
        )

    def _to_response(
        self, user_session: UserSession, current_session_id: UUID
    ) -> UserSessionResponse:
        return UserSessionResponse(
            id=user_session.id,
            user_agent=user_session.user_agent,
            created_at=user_session.created_at,
            last_used_at=user_session.last_used_at,
            is_current=user_session.id == current_session_id,
        )
