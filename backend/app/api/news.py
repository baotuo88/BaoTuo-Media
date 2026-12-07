from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select

from app.api.auth import Current, Session, require_admin
from app.models import BackgroundJob, NewsCrawlTask
from app.schemas.common import ErrorResponse, Result
from app.schemas.news import (
    NewsCrawlLogPage, NewsCrawlOrder, NewsHotSnapshotPage, NewsHotlistPlatform, NewsItemPage, NewsItemPatch, NewsItemView, NewsSourceCreate,
    NewsSourcePage, NewsSourcePatch, NewsSourceView, NewsTaskPage, NewsTaskView,
    PlatformKey, NewsDashboard,
)
from app.services.news_sources import (
    archive_source, create_source, get_item, get_source, list_hot_snapshots, list_items, update_item,
    list_sources, list_task_logs, list_source_logs, update_source, validate_snapshot_window,
)
from app.services.news_hotlist_jobs import enqueue_hotlist, retry_hotlist_task
from app.services.news_http_hotlists import platform_catalog
from app.services.news_verification import verify_source_with_log
from app.schemas.news_content import ContentJobPage, ContentJobView, ContentOrder, ContentView
from app.services.news_content_jobs import (
    KIND as CONTENT_JOB_KIND, enqueue_content, get_content, job_view, revoke_content,
)

router = APIRouter(
    prefix='/api/v1/news',
    tags=['新闻情报中心'],
    dependencies=[Depends(require_admin)],
    responses={n: {'model': ErrorResponse} for n in (401, 403, 404, 409, 422)},
)

PageNumber = Annotated[int, Query(ge=1, le=100000)]
PageSize = Annotated[int, Query(ge=1, le=100)]


@router.get('/dashboard', response_model=Result[NewsDashboard])
async def overview(db: Session, local_date: Annotated[date | None, Query(ge=date(1900, 1, 1), le=date(9998, 12, 31))] = None):
    from app.services.news_dashboard import dashboard
    return {'data': await dashboard(db, local_date)}


@router.get('/hotlists/platforms', response_model=Result[list[NewsHotlistPlatform]])
async def hotlist_platforms(request: Request, db: Session):
    """Show the planned platform catalog without claiming unverified access."""
    return {'data': await platform_catalog(db, request.app.state.news_hotlists)}


@router.get('/sources', response_model=Result[NewsSourcePage])
async def sources(db: Session, page: PageNumber = 1, page_size: PageSize = 20,
                  kind: Literal['rss', 'hotlist', 'manual'] | None = None,
                  platform_key: PlatformKey | None = None,
                  enabled: bool | None = None,
                  verification_status: Literal['unverified', 'verified'] | None = None):
    rows, total = await list_sources(db, page=page, page_size=page_size, kind=kind,
                                     enabled=enabled, verification_status=verification_status, platform_key=platform_key)
    return {'data': {'page': page, 'page_size': page_size, 'items': rows, 'total': total}}


@router.post('/sources', status_code=201, response_model=Result[NewsSourceView])
async def add_source(body: NewsSourceCreate, db: Session, request: Request):
    return {'data': await create_source(db, body, request.app.state.news_hotlists)}


@router.post('/sources/{source_id}/crawl', status_code=202, response_model=Result[NewsTaskView])
async def crawl_source(source_id: UUID, body: NewsCrawlOrder, db: Session, request: Request):
    task = await enqueue_hotlist(
        db, request.app.state.news_hotlist_worker, source_id, body.request_id,
    )
    return {'data': task}


@router.post('/sources/{source_id}/verify', response_model=Result[NewsSourceView])
async def verify_source(source_id: UUID, db: Session, request: Request):
    source = await verify_source_with_log(db, source_id, request.app.state.news_fetcher)
    return {'data': source}


@router.get('/sources/{source_id}', response_model=Result[NewsSourceView])
async def source(source_id: UUID, db: Session):
    return {'data': await get_source(db, source_id)}


@router.get('/sources/{source_id}/logs', response_model=Result[NewsCrawlLogPage])
async def source_logs(source_id: UUID, db: Session, page: PageNumber = 1, page_size: PageSize = 50,
                      level: Literal['info', 'warning', 'error'] | None = None):
    rows, total = await list_source_logs(db, source_id, page=page, page_size=page_size, level=level)
    return {'data': {'page': page, 'page_size': page_size, 'items': rows, 'total': total}}


@router.patch('/sources/{source_id}', response_model=Result[NewsSourceView])
async def edit_source(source_id: UUID, body: NewsSourcePatch, db: Session, request: Request):
    return {'data': await update_source(db, source_id, body, request.app.state.news_hotlists)}


@router.delete('/sources/{source_id}', status_code=204)
async def delete_source(source_id: UUID, db: Session):
    await archive_source(db, source_id)
    return Response(status_code=204)


@router.get('/items', response_model=Result[NewsItemPage])
async def items(db: Session, page: PageNumber = 1, page_size: PageSize = 20,
                source_id: UUID | None = None,
                q: Annotated[str | None, Query(max_length=300)] = None,
                favorite: bool | None = None,
                category: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
                  tag: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
                seen_after: datetime | None = None, seen_before: datetime | None = None):
    rows, total = await list_items(db, page=page, page_size=page_size, source_id=source_id,
                                   query_text=q.strip() if q else None, favorite=favorite,
                                   category=category, seen_after=seen_after, seen_before=seen_before, tag=tag)
    return {'data': {'page': page, 'page_size': page_size, 'items': rows, 'total': total}}


@router.get('/items/{item_id}', response_model=Result[NewsItemView])
async def item(item_id: UUID, db: Session):
    return {'data': await get_item(db, item_id)}


@router.patch('/items/{item_id}', response_model=Result[NewsItemView])
async def edit_item(item_id: UUID, body: NewsItemPatch, db: Session):
    return {'data': await update_item(db, item_id, body)}


@router.get('/items/{item_id}/content', response_model=Result[ContentView])
async def item_content(item_id: UUID, db: Session, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return {'data': await get_content(db, item_id)}


@router.post('/items/{item_id}/extract', status_code=202, response_model=Result[ContentJobView])
async def extract_content(item_id: UUID, body: ContentOrder, db: Session, request: Request, user: Current):
    job = await enqueue_content(db, request.app.state.news_content_worker, item_id, body, user.id)
    return {'data': job_view(job)}


@router.delete('/items/{item_id}/content', status_code=204)
async def clear_content(item_id: UUID, db: Session):
    await revoke_content(db, item_id)
    return Response(status_code=204)


@router.get('/content-jobs', response_model=Result[ContentJobPage])
async def content_jobs(db: Session, page: PageNumber = 1, page_size: PageSize = 20,
                       item_id: UUID | None = None):
    from sqlalchemy import func
    query = select(BackgroundJob).where(BackgroundJob.job_type == CONTENT_JOB_KIND)
    if item_id:
        query = query.where(BackgroundJob.payload['item_id'].astext == str(item_id))
    total = int(await db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = await db.scalars(query.order_by(BackgroundJob.created_at.desc(), BackgroundJob.id)
                            .offset((page - 1) * page_size).limit(page_size))
    return {'data': {'page': page, 'page_size': page_size, 'total': total,
                      'items': [job_view(row) for row in rows]}}


@router.get('/content-jobs/{job_id}', response_model=Result[ContentJobView])
async def content_job(job_id: UUID, db: Session):
    job = await db.get(BackgroundJob, job_id)
    if job is None or job.job_type != CONTENT_JOB_KIND:
        from app.services.provider_keys import AIError
        raise AIError('not_found', '正文任务不存在。', 404)
    return {'data': job_view(job)}


@router.get('/tasks', response_model=Result[NewsTaskPage])
async def tasks(db: Session, page: PageNumber = 1, page_size: PageSize = 20,
                source_id: UUID | None = None,
                status: Literal['queued', 'running', 'succeeded', 'partial', 'failed', 'cancelled', 'unknown'] | None = None):
    query = select(NewsCrawlTask)
    if source_id:
        query = query.where(NewsCrawlTask.source_id == source_id)
    if status:
        query = query.where(NewsCrawlTask.status == status)
    from sqlalchemy import func
    total = int(await db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = await db.scalars(query.order_by(NewsCrawlTask.created_at.desc(), NewsCrawlTask.id)
                            .offset((page - 1) * page_size).limit(page_size))
    return {'data': {'page': page, 'page_size': page_size, 'items': list(rows), 'total': total}}


@router.get('/tasks/{task_id}/logs', response_model=Result[NewsCrawlLogPage])
async def task_logs(task_id: UUID, db: Session, page: PageNumber = 1, page_size: PageSize = 50):
    rows, total = await list_task_logs(db, task_id, page=page, page_size=page_size)
    return {'data': {'page': page, 'page_size': page_size, 'items': rows, 'total': total}}


@router.get('/tasks/{task_id}', response_model=Result[NewsTaskView])
async def task_detail(task_id: UUID, db: Session):
    task = await db.get(NewsCrawlTask, task_id)
    if task is None:
        from app.services.provider_keys import AIError
        raise AIError('not_found', '采集任务不存在。', 404)
    return {'data': task}


@router.post('/tasks/{task_id}/retry', status_code=202, response_model=Result[NewsTaskView])
async def retry_task(task_id: UUID, body: NewsCrawlOrder, db: Session, request: Request):
    task = await retry_hotlist_task(
        db, request.app.state.news_hotlist_worker, task_id, body.request_id,
    )
    return {'data': task}


@router.get('/hot-snapshots', response_model=Result[NewsHotSnapshotPage])
async def hot_snapshots(db: Session, page: PageNumber = 1, page_size: PageSize = 50,
                        source_id: UUID | None = None,
                        platform_key: PlatformKey | None = None,
                        list_key: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
                        q: Annotated[str | None, Query(max_length=300)] = None,
                        captured_after: datetime | None = None,
                        captured_before: datetime | None = None):
    validate_snapshot_window(captured_after, captured_before)
    rows, total = await list_hot_snapshots(
        db, page=page, page_size=page_size, source_id=source_id,
        list_key=list_key, query_text=q.strip() if q else None,
        captured_after=captured_after, captured_before=captured_before,
        platform_key=platform_key,
    )
    return {'data': {'page': page, 'page_size': page_size, 'items': rows, 'total': total}}
