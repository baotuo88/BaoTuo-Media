from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from app.api.auth import Session, require_admin
from app.models import BackgroundJob
from app.schemas.common import Result
from app.schemas.platform import DraftDetail
from app.schemas.writing import Revision
from app.services.drafts import required
from app.services.platform_ai import SuggestionOrder, apply, enqueue, view
from app.services.platform_drafts import detail
from app.services.provider_keys import AIError

router = APIRouter(prefix='/api/v1/platform', tags=['真实平台改写'], dependencies=[Depends(require_admin)])


@router.post('/drafts/{id}/suggestions',status_code=202,response_model=Result[dict])
async def create(id:UUID,body:SuggestionOrder,db:Session,request:Request):
    return {'data':view(await enqueue(db,request.app.state.platform_ai,id,body))}


@router.get('/drafts/{id}/suggestions',response_model=Result[list[dict]])
async def history(id:UUID,db:Session,request:Request):
    request.app.state.platform_ai.kick()
    rows = await db.scalars(select(BackgroundJob).where(BackgroundJob.job_type=='platform.ai',
        BackgroundJob.payload['draft_id'].astext==str(id)).order_by(BackgroundJob.created_at.desc()).limit(20))
    return {'data':[view(row) for row in rows]}


@router.get('/suggestions/{id}',response_model=Result[dict])
async def job(id:UUID,db:Session,request:Request):
    request.app.state.platform_ai.kick()
    row = await required(db,BackgroundJob,id)
    if row.job_type!='platform.ai':
        raise AIError('not_found','平台建议不存在。',404)
    return {'data':view(row)}


@router.post('/suggestions/{id}/apply',response_model=Result[DraftDetail])
async def adopt(id:UUID,body:Revision,db:Session):
    return {'data':await detail(db,await apply(db,id,body))}
