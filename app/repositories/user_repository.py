from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User


class UserRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_id(self, user_id: int) -> User | None:
        return (
            await self.session.execute(select(User).where(User.id == user_id))
        ).scalar_one_or_none()

    async def get_by_username(self, username: str) -> User | None:
        return (
            await self.session.execute(
                select(User).where(func.lower(User.username) == username.lower())
            )
        ).scalar_one_or_none()

    async def add(
        self,
        user: User,
    ) -> User:
        self.session.add(user)

        await self.session.flush()

        return user

    async def update(self, user: User) -> User:
        await self.session.flush()

        return user
