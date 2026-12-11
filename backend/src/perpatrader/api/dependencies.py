from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from perpatrader.application.runs import RunService
from perpatrader.infrastructure.db.run_repository import SqlAlchemyRunRepository


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    async for session in request.app.state.database.session():
        yield session


def get_run_service(session: Annotated[AsyncSession, Depends(get_session)]) -> RunService:
    return RunService(SqlAlchemyRunRepository(session))
