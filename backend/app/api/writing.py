import hashlib
import json
import asyncio
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import distinct_on

from app.api.auth import Session, require_admin
from app.models import AIRun, BackgroundJob, Document, DocumentVersion, Idea, PromptTemplate
from app.schemas.writing import CandidateChange, DraftNew, DraftSave, Generate, Preview, Revision, TemplateEdit
from app.schemas.writing import Candidate, DraftItem, DraftView, JobView, Listing, RunView, TemplateView, VersionItem, VersionView
from app.schemas.common import ErrorResponse, Result
from app.schemas.writing_diff import VersionComparison
from app.services.writing_diff import compare_text, metadata
from app.services.drafts import FIELDS, fields, required, save, snapshot, placements
from app.services.provider_keys import AIError
from app.services.writing_jobs import now
from app.services.writing_text import render, render_request, variables

router = APIRouter(prefix='/api/v1/writing', tags=['创作工作台'], dependencies=[Depends(require_admin)],
                   responses={n:{'model':ErrorResponse} for n in (401,403,404,409,422)})
Page = Annotated[int, Query(ge=1,le=100000)]
DOC = ('id','current_version',*FIELDS)
IDEA = ('id','kind','title','summary','favorite','status','keywords','audience','content_pillar','source_notes','updated_at')
PROMPT = ('id','template_key','category','version','name','system_prompt','user_template','variables','is_active')


async def listing(db, query, page, names):
    rows = (await db.scalars(query.offset((page-1)*20).limit(21))).all()
    return {'data':[fields(row,names) for row in rows[:20]], 'more':len(rows)>20}


@router.get('/candidates', response_model=Listing[Candidate])
async def candidates(db: Session, kind: Literal['idea','title']='idea', page: Page=1):
    return await listing(db,select(Idea).where(Idea.kind==kind).order_by(Idea.updated_at.desc(),Idea.id),page,IDEA)


@router.patch('/candidates/{item_id}', response_model=Result[Candidate])
async def change_candidate(item_id: UUID, body: CandidateChange, db: Session):
    row = await required(db,Idea,item_id,True)
    for k,v in body.model_dump(exclude_none=True).items():
        setattr(row,k,v)
    row.updated_at = now()
    await db.commit()
    return {'data':fields(row,IDEA)}


@router.post('/documents', status_code=201, response_model=Result[DraftView])
async def new_document(body: DraftNew, db: Session):
    idea = await required(db,Idea,body.idea_id,True) if body.idea_id else None
    doc = Document(title=idea.title if idea else body.title, idea_id=body.idea_id, summary='', tags=[], status='draft')
    db.add(doc)
    await db.flush()
    await snapshot(db,doc,'创建草稿')
    if idea:
        idea.status, idea.updated_at = 'drafted', now()
    await db.commit()
    return {'data':fields(doc,DOC)}


@router.get('/documents', response_model=Listing[DraftItem])
async def documents(db: Session, page: Page=1):
    return await listing(db,select(Document).order_by(Document.updated_at.desc(),Document.id),page,
                         ('id','title','status','tags','current_version','updated_at'))


@router.get('/documents/{doc_id}', response_model=Result[DraftView])
async def document(doc_id: UUID, db: Session):
    return {'data':fields(await required(db,Document,doc_id),DOC)}


@router.put('/documents/{doc_id}', response_model=Result[DraftView])
async def update_document(doc_id: UUID, body: DraftSave, db: Session):
    return {'data':await save(db,doc_id,body.base_version,body.model_dump(exclude={'base_version'}),'编辑保存')}


@router.get('/documents/{doc_id}/versions', response_model=Listing[VersionItem])
async def versions(doc_id: UUID, db: Session, page: Page=1):
    return await listing(db,select(DocumentVersion).where(DocumentVersion.document_id==doc_id)
                         .order_by(DocumentVersion.version_no.desc()),page,('id','version_no','title','change_note','created_at'))


async def historical(db, doc_id, n):
    row = await db.scalar(select(DocumentVersion).where(DocumentVersion.document_id==doc_id,DocumentVersion.version_no==n))
    if not row:
        raise AIError('not_found','历史版本不存在。',404)
    return row


@router.get('/documents/{doc_id}/versions/{n}', response_model=Result[VersionView])
async def version(doc_id: UUID, n: int, db: Session):
    row = await historical(db,doc_id,n)
    return {'data':fields(row,('title','body_markdown','details','version_no'))}


@router.post('/documents/{doc_id}/versions/{n}/restore', response_model=Result[DraftView])
async def restore(doc_id: UUID, n: int, body: Revision, db: Session):
    row = await historical(db,doc_id,n)
    changes = {**fields(row,('title','body_markdown')), **{k:v for k,v in row.details.items() if k in ('summary','tags','status')}}
    return {'data':await save(db,doc_id,body.base_version,changes,f'恢复版本 {n}',await placements(db,row.id))}


@router.get('/documents/{doc_id}/versions/{n}/compare', response_model=Result[VersionComparison])
async def compare_versions(doc_id: UUID, n: int, against: Annotated[int, Query(ge=1)], db: Session):
    before, after = await historical(db, doc_id, n), await historical(db, doc_id, against)
    comparison = await asyncio.to_thread(compare_text, before.body_markdown, after.body_markdown)
    return {'data': {'before': metadata(before), 'after': metadata(after), **comparison}}


def latest(key):
    return select(PromptTemplate).where(PromptTemplate.template_key==key).order_by(PromptTemplate.version.desc()).limit(1)


@router.get('/templates', response_model=Result[list[TemplateView]])
async def templates(db: Session, key: str | None=None):
    q = select(PromptTemplate).order_by(PromptTemplate.template_key, PromptTemplate.version.desc())
    rows = await db.scalars(q.where(PromptTemplate.template_key==key) if key else q.ext(distinct_on(PromptTemplate.template_key)))
    return {'data':[fields(row,PROMPT) for row in rows]}


@router.post('/templates', status_code=201, response_model=Result[TemplateView])
async def write_template(body: TemplateEdit, db: Session):
    await db.execute(select(func.pg_advisory_xact_lock(40004002)))
    key = body.template_key
    old = await db.scalar(latest(key))
    if not old and key.startswith('writing.'):
        raise AIError('reserved_key','系统模板名称保留。',422)
    if (old.version if old else 0)!=body.base_version:
        raise AIError('version_conflict','模板已更新，请重新打开。',409)
    row = PromptTemplate(**body.model_dump(exclude={'base_version'}),version=body.base_version+1,
                         variables=variables(body.system_prompt,body.user_template))
    db.add(row)
    await db.commit()
    return {'data':fields(row,PROMPT)}


@router.post('/templates/{item_id}/preview', response_model=Result[str])
async def preview(item_id: UUID, body: Preview, db: Session):
    row = await required(db,PromptTemplate,item_id)
    return {'data':render(row.system_prompt,row.user_template,body.values)}


@router.delete('/templates/{key}', response_model=Result[bool])
async def remove_template(key: str, db: Session):
    if key.startswith('writing.'):
        raise AIError('system_template','系统模板可停用，不可删除。',409)
    await db.execute(select(func.pg_advisory_xact_lock(40004002)))
    if not await db.scalar(latest(key)):
        raise AIError('not_found','模板不存在。',404)
    await db.execute(delete(PromptTemplate).where(PromptTemplate.template_key==key))
    await db.commit()
    return {'data':True}


def job_info(row, detail=False):
    p = row.payload
    return {**fields(row,('id','status','error_message','created_at')), 'mode':p.get('mode','mock'),
            **{k:p.get(k) for k in ('task','key','version','route','document_id')},
            **{k:p.get(k) for k in ('input_tokens','output_tokens','latency_ms')},
            **({'result':p.get('result')} if detail else {})}


@router.post('/jobs', status_code=202, response_model=Result[JobView])
async def submit(body: Generate, db: Session, request: Request):
    if body.mode == 'mock':
        from app.services.generation_policy import reject_simulation
        reject_simulation()
    fingerprint = hashlib.sha256(json.dumps(body.model_dump(mode='json', exclude={'request_id'}),
                                            sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    token = 'writing:' + str(body.request_id) if body.request_id else None
    if token:
        # Short transaction, no network calls. Shared by every API process.
        await db.execute(select(func.pg_advisory_xact_lock(40004003)))
        existing = await db.scalar(select(BackgroundJob).where(BackgroundJob.idempotency_key == token))
        if existing:
            if existing.payload.get('request_hash') != fingerprint:
                raise AIError('request_conflict', '该请求编号已经用于其他内容，请创建新请求。', 409)
            await db.commit()
            request.app.state.writing.kick()
            return {'data':job_info(existing, True)}
    key = body.template_key or 'writing.'+body.task
    tpl = await db.scalar(latest(key))
    if not tpl or not tpl.is_active or tpl.category!=body.task:
        raise AIError('template_unavailable','没有启用的匹配任务模板。',409)
    if body.document_id:
        await required(db,Document,body.document_id)
    ai = request.app.state.ai
    route = await ai.writing_route(db,body.model_id,body.provider_id,body.mode)
    execution = await ai.writing_snapshot(db,route) if body.mode == 'provider' else None
    payload = {'key':key, 'version':tpl.version, 'prompt':render_request(tpl,body), 'route':route,
               'execution':execution, 'request_hash':fingerprint,
               **body.model_dump(mode='json',include={'task','source','brief','document_id','mode'})}
    row = BackgroundJob(job_type='writing',payload=payload,max_attempts=1,idempotency_key=token)
    db.add(row)
    await db.commit()
    request.app.state.writing.kick()
    return {'data':job_info(row)}


@router.get('/jobs', response_model=Listing[JobView])
async def jobs(db: Session, request: Request, page: Page=1):
    request.app.state.writing.kick()
    rows = (await db.scalars(select(BackgroundJob).where(BackgroundJob.job_type=='writing')
            .order_by(BackgroundJob.created_at.desc(),BackgroundJob.id).offset((page-1)*20).limit(21))).all()
    return {'data':[job_info(row) for row in rows[:20]], 'more':len(rows)>20}


async def writing_job(db, job_id, lock=False):
    row = await required(db,BackgroundJob,job_id,lock)
    if row.job_type!='writing':
        raise AIError('not_found','创作任务不存在。',404)
    return row


@router.get('/jobs/{job_id}', response_model=Result[JobView])
async def job(job_id: UUID, db: Session, request: Request):
    request.app.state.writing.kick()
    return {'data':job_info(await writing_job(db,job_id),True)}


@router.post('/jobs/{job_id}/cancel', response_model=Result[JobView])
async def cancel(job_id: UUID, db: Session, request: Request):
    row = await writing_job(db,job_id,True)
    if row.status in ('queued','running'):
        worker = request.app.state.writing
        await worker.finish(db,row,'cancelled','cancelled',elapsed=int((now()-row.locked_at).total_seconds()*1000) if row.locked_at else None)
        await db.commit()
        if job_id in worker.running:
            worker.running[job_id].cancel()
        worker.kick()
    return {'data':job_info(row)}


@router.get('/runs', response_model=Listing[RunView])
async def runs(db: Session, page: Page=1):
    rows = (await db.execute(select(AIRun,BackgroundJob).outerjoin(BackgroundJob,BackgroundJob.id==AIRun.id)
            .order_by(AIRun.created_at.desc(),AIRun.id).offset((page-1)*20).limit(21))).all()
    return {'data':[{**fields(r,('id','provider_id','model','task_type','status','input_tokens','output_tokens',
                 'error_code','latency_ms','prompt_template_key','prompt_version','created_at')),
                  'mode':j.payload.get('mode','mock') if j and j.job_type=='writing' else
                         ('mock' if j and j.job_type in ('image.mock','platform.mock') else 'provider'),
                 'selected_route':j.payload.get('route') if j and j.job_type=='writing' else None} for r,j in rows[:20]], 'more':len(rows)>20}
