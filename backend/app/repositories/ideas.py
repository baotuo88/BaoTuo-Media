from uuid import UUID

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Idea


class IdeaRepository:
    """Minimal persistence operations; the caller owns the transaction."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, title: str) -> Idea:
        idea = Idea(title=title)
        self.session.add(idea)
        await self.session.flush()
        return idea

    async def get(self, key: UUID) -> Idea | None:
        return await self.session.get(Idea, key)

    async def rename(self, idea: Idea, title: str) -> None:
        idea.title = title
        idea.updated_at = func.now()
        await self.session.flush()

    async def delete(self, idea: Idea) -> None:
        await self.session.delete(idea)
        await self.session.flush()
