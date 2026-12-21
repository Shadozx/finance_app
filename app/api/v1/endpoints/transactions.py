from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_current_user, get_transaction_service
from app.models import User
from app.schemas import (
    CursorPage,
    TransactionCreate,
    TransactionFilters,
    TransactionListItem,
    TransactionResponse,
    TransactionUpdate,
)
from app.schemas.validators import RecordId
from app.services import TransactionService

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=TransactionResponse,
)
async def create_transaction(
    data: TransactionCreate,
    transaction_service: TransactionService = Depends(get_transaction_service),
    current_user: User = Depends(get_current_user),
):
    return await transaction_service.create_transaction(data, current_user.id)


@router.get("", response_model=CursorPage[TransactionListItem])
async def get_transactions(
    filters: Annotated[TransactionFilters, Query()],
    current_user: User = Depends(get_current_user),
    transaction_service: TransactionService = Depends(get_transaction_service),
):
    return await transaction_service.get_user_transactions(
        current_user.id, filters, filters.limit, filters.cursor_position
    )


@router.get("/{transaction_id}", response_model=TransactionResponse)
async def get_transaction(
    transaction_id: RecordId,
    current_user: User = Depends(get_current_user),
    transaction_service: TransactionService = Depends(get_transaction_service),
):
    return await transaction_service.get_transaction(transaction_id, current_user.id)


@router.put(
    "/{transaction_id}",
    response_model=TransactionResponse,
)
async def update_transaction(
    transaction_id: RecordId,
    data: TransactionUpdate,
    current_user: User = Depends(get_current_user),
    transaction_service: TransactionService = Depends(get_transaction_service),
):
    return await transaction_service.update_transaction(transaction_id, data, current_user.id)


@router.delete(
    "/{transaction_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_transaction(
    transaction_id: RecordId,
    current_user: User = Depends(get_current_user),
    transaction_service: TransactionService = Depends(get_transaction_service),
):
    await transaction_service.delete_transaction(transaction_id, current_user.id)
