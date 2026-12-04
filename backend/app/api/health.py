from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.schemas.common import ErrorResponse, Health, Result
from app.services.health import check_database
import asyncio
import os
from pathlib import Path
from sqlalchemy import text
from app.api.auth import Current,Session
from app.maintenance.diagnostics import summary

router = APIRouter(prefix='/api/v1')


@router.get('/health', responses={503: {'model': ErrorResponse, 'description': 'Database unavailable'}})
async def health(request: Request, session: Annotated[AsyncSession, Depends(get_session)]) -> Result[Health]:
    await check_database(session, request.app.state.settings.db_health_timeout)
    return Result(data=Health())


@router.get('/maintenance/status',tags=['运维诊断'])
async def diagnostics(request:Request,db:Session,user:Current)->Result[dict]:
    state=request.app.state; await check_database(db,state.settings.db_health_timeout)
    info=await asyncio.to_thread(summary,state.images.store,Path(os.environ.get('BACKUP_ROOT','data/backups')).absolute())
    pool=state.db.engine.pool
    return Result(data={**info,'api':'up','postgres':'up','migration':await db.scalar(text('SELECT version_num FROM alembic_version')),
        'pool':{'size':pool.size(),'checked_out':pool.checkedout()},'workers':{k:{'running':len(getattr(state,k).running),'active':bool(getattr(state,k).loop and not getattr(state,k).loop.done())} for k in ('images','platform','writing')}})
