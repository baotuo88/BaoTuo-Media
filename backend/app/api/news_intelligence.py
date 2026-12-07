"""Authenticated intelligence APIs; human decisions use existing CSRF checks."""
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select

from app.api.auth import Current, Session, require_admin
from app.models import (BackgroundJob, NewsAIAnalysis, NewsDailyReport, NewsEvent, NewsEventChange, NewsTopic)
from app.schemas.common import Page, Result
from app.schemas.news_intelligence import (AnalysisOrder, AnalysisView, EventEdit, EventItems, EventMerge,
    EventNew, EventSplit, ItemLabels, TopicDraft, TopicEdit, TopicNew, EventGroupAdoption)
from app.services.drafts import required
from app.services.news_analysis import adopt_event_group, adopt_topics, analysis_view, enqueue_analysis
from app.services.news_editorial import (change_event_items, cluster_candidates, create_event, create_topic,
    edit_event, edit_topic, event_detail, event_view, item_labels, merge_events, set_labels, split_event,
    topic_to_draft, topic_view)

router = APIRouter(prefix='/api/v1/news', tags=['新闻分析与选题'], dependencies=[Depends(require_admin)])
PageNo = Annotated[int, Query(ge=1, le=100000)]
PageSize = Annotated[int, Query(ge=1, le=100)]
Search = Annotated[str | None, Query(max_length=300)]


async def page_rows(db, query, page, page_size):
    total = int(await db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = list(await db.scalars(query.offset((page - 1) * page_size).limit(page_size)))
    return rows, dict(page=page, page_size=page_size, total=total)


@router.post('/analyses', status_code=202, response_model=Result[AnalysisView])
async def analyze(body: AnalysisOrder, request: Request, db: Session, user: Current):
    row = await enqueue_analysis(db, request.app.state.news_ai, body, user.id)
    return {'data': await analysis_view(db, row)}


@router.get('/analyses', response_model=Result[Page[AnalysisView]])
async def analyses(db: Session, page: PageNo = 1, page_size: PageSize = 20,
                   kind: Literal['analysis', 'topics', 'daily'] | None = None):
    query = select(NewsAIAnalysis)
    if kind:
        query = query.where(NewsAIAnalysis.kind == kind)
    rows, meta = await page_rows(db, query.order_by(NewsAIAnalysis.created_at.desc(), NewsAIAnalysis.id), page, page_size)
    return {'data': {**meta, 'items': [await analysis_view(db, row) for row in rows]}}


@router.get('/analyses/{analysis_id}', response_model=Result[AnalysisView])
async def analysis(analysis_id: UUID, db: Session):
    return {'data': await analysis_view(db, await required(db, NewsAIAnalysis, analysis_id))}


@router.post('/analyses/{analysis_id}/topics', response_model=Result[bool])
async def accept_topics(analysis_id: UUID, body: TopicDraft, db: Session):
    from app.services.provider_keys import AIError
    if not body.review_confirmed:
        raise AIError('review_required', '请核查选题建议后再采纳。', 422)
    await adopt_topics(db, analysis_id)
    return {'data': True}


@router.get('/reports', response_model=Result[Page[dict]])
async def reports(db: Session, page: PageNo = 1, page_size: PageSize = 20, report_date: date | None = None):
    query = select(NewsDailyReport)
    if report_date:
        query = query.where(NewsDailyReport.report_date == report_date)
    rows, meta = await page_rows(db, query.order_by(NewsDailyReport.created_at.desc(), NewsDailyReport.id), page, page_size)
    return {'data': {**meta, 'items': [{k: getattr(row, k) for k in ('id', 'analysis_id', 'report_date',
        'title', 'summary', 'highlights', 'caveats', 'created_at')} for row in rows]}}


@router.post('/analyses/{analysis_id}/events', response_model=Result[dict])
async def accept_event_group(analysis_id: UUID, body: EventGroupAdoption, db: Session, user: Current):
    event_id = await adopt_event_group(db, analysis_id, body, user.id)
    return {'data': await event_detail(db, event_id)}


@router.get('/items/{item_id}/labels', response_model=Result[dict])
async def labels(item_id: UUID, db: Session):
    return {'data': await item_labels(db, item_id)}


@router.put('/items/{item_id}/labels', response_model=Result[dict])
async def save_labels(item_id: UUID, body: ItemLabels, db: Session):
    return {'data': await set_labels(db, item_id, body)}


@router.get('/items/{item_id}/related', response_model=Result[dict])
async def related(item_id: UUID, db: Session):
    return {'data': await cluster_candidates(db, item_id)}


@router.get('/events', response_model=Result[Page[dict]])
async def events(db: Session, page: PageNo = 1, page_size: PageSize = 20, q: Search = None,
                 status: Literal['active', 'archived', 'merged'] | None = None):
    query = select(NewsEvent)
    if q:
        query = query.where(NewsEvent.title.icontains(q, autoescape=True))
    if status:
        query = query.where(NewsEvent.status == status)
    rows, meta = await page_rows(db, query.order_by(NewsEvent.updated_at.desc(), NewsEvent.id), page, page_size)
    return {'data': {**meta, 'items': [event_view(row) for row in rows]}}


@router.post('/events', status_code=201, response_model=Result[dict])
async def new_event(body: EventNew, db: Session, user: Current):
    event = await create_event(db, body, user.id)
    return {'data': await event_detail(db, event.id)}


@router.get('/events/{event_id}', response_model=Result[dict])
async def event(event_id: UUID, db: Session):
    return {'data': await event_detail(db, event_id)}


@router.get('/events/{event_id}/changes', response_model=Result[Page[dict]])
async def event_changes(event_id: UUID, db: Session, page: PageNo = 1, page_size: PageSize = 20):
    await required(db, NewsEvent, event_id)
    rows, meta = await page_rows(db, select(NewsEventChange).where(NewsEventChange.event_id == event_id)
        .order_by(NewsEventChange.created_at.desc(), NewsEventChange.id), page, page_size)
    return {'data': {**meta, 'items': [{k: getattr(row, k) for k in ('id', 'action', 'actor_id', 'details', 'created_at')} for row in rows]}}


@router.put('/events/{event_id}', response_model=Result[dict])
async def update_event(event_id: UUID, body: EventEdit, db: Session, user: Current):
    await edit_event(db, event_id, body, user.id)
    return {'data': await event_detail(db, event_id)}


@router.post('/events/{event_id}/items', response_model=Result[dict])
async def update_event_items(event_id: UUID, body: EventItems, db: Session, user: Current):
    await change_event_items(db, event_id, body, user.id)
    return {'data': await event_detail(db, event_id)}


@router.post('/events/{event_id}/merge', response_model=Result[dict])
async def merge(event_id: UUID, body: EventMerge, db: Session, user: Current):
    await merge_events(db, event_id, body, user.id)
    return {'data': await event_detail(db, event_id)}


@router.post('/events/{event_id}/split', response_model=Result[dict])
async def split(event_id: UUID, body: EventSplit, db: Session, user: Current):
    child = await split_event(db, event_id, body, user.id)
    return {'data': await event_detail(db, child.id)}


@router.get('/topics', response_model=Result[Page[dict]])
async def topics(db: Session, page: PageNo = 1, page_size: PageSize = 20, q: Search = None, favorite: bool | None = None,
                 status: Literal['inbox', 'selected', 'rejected', 'drafted'] | None = None):
    query = select(NewsTopic)
    if q:
        query = query.where(NewsTopic.title.icontains(q, autoescape=True))
    if status:
        query = query.where(NewsTopic.status == status)
    if favorite is not None:
        query = query.where(NewsTopic.favorite == favorite)
    rows, meta = await page_rows(db, query.order_by(NewsTopic.updated_at.desc(), NewsTopic.id), page, page_size)
    return {'data': {**meta, 'items': [await topic_view(db, row) for row in rows]}}


@router.post('/topics', status_code=201, response_model=Result[dict])
async def new_topic(body: TopicNew, db: Session):
    return {'data': await topic_view(db, await create_topic(db, body))}


@router.get('/topics/{topic_id}', response_model=Result[dict])
async def topic(topic_id: UUID, db: Session):
    return {'data': await topic_view(db, await required(db, NewsTopic, topic_id))}


@router.put('/topics/{topic_id}', response_model=Result[dict])
async def update_topic(topic_id: UUID, body: TopicEdit, db: Session):
    return {'data': await topic_view(db, await edit_topic(db, topic_id, body))}


@router.post('/topics/{topic_id}/draft', response_model=Result[dict])
async def draft(topic_id: UUID, body: TopicDraft, db: Session):
    return {'data': await topic_view(db, await topic_to_draft(db, topic_id, body))}


@router.get('/documents/{document_id}/references', response_model=Result[list[dict]])
async def document_references(document_id: UUID, db: Session):
    from app.models import Document
    await required(db, Document, document_id)
    rows = list(await db.scalars(select(NewsTopic).where(NewsTopic.document_id == document_id)))
    return {'data': [await topic_view(db, row) for row in rows]}
