from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from app.api.auth import Session, require_admin
from app.models import BackgroundJob, Document
from app.schemas.common import Result
from app.services.drafts import required
from app.services.illustrations import KIND, PlanOrder, PlanView, enqueue, view
from app.services.provider_keys import AIError

router = APIRouter(prefix='/api/v1/illustrations', tags=['文章配图规划'], dependencies=[Depends(require_admin)])


@router.post('/documents/{id}/plans', status_code=202, response_model=Result[PlanView])
async def create(id: UUID, body: PlanOrder, db: Session, request: Request):
    return {'data': view(await enqueue(db, request.app.state.illustrations, id, body))}


@router.get('/documents/{id}/plans', response_model=Result[list[PlanView]])
async def history(id: UUID, db: Session, request: Request):
    await required(db, Document, id)
    request.app.state.illustrations.kick()
    rows = await db.scalars(select(BackgroundJob).where(BackgroundJob.job_type == KIND,
        BackgroundJob.payload['document_id'].astext == str(id)).order_by(BackgroundJob.created_at.desc()).limit(20))
    return {'data': [view(row) for row in rows]}


@router.get('/plans/{id}', response_model=Result[PlanView])
async def job(id: UUID, db: Session, request: Request):
    request.app.state.illustrations.kick()
    row = await required(db, BackgroundJob, id)
    if row.job_type != KIND:
        raise AIError('not_found', '配图规划不存在。', 404)
    return {'data': view(row)}
