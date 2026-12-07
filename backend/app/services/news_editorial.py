"""Human-reviewed labels, event links and the existing creation workflow."""
import hashlib
import json
import unicodedata
from datetime import timedelta
from difflib import SequenceMatcher
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from app.models import (Document, Idea, NewsEvent, NewsEventChange, NewsEventItem, NewsItem,
                        NewsItemTag, NewsTag, NewsTopic, NewsTopicReference)
from app.services.drafts import required, snapshot
from app.services.provider_keys import AIError
from app.services.writing_jobs import now

EDITORIAL_LOCK = 60006007


def fingerprint(item):
    values = [str(item.id), str(item.source_id), item.title, item.summary, item.canonical_url,
              item.published_at.isoformat() if item.published_at else None]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def reference(item):
    return dict(id=str(item.id), source_id=str(item.source_id), title=item.title,
                url=item.canonical_url, source_name=item.source_name_snapshot,
                published_at=item.published_at.isoformat() if item.published_at else None,
                first_seen_at=item.first_seen_at.isoformat(), fingerprint=fingerprint(item))


async def selected_items(db, ids):
    if len(set(ids)) != len(ids):
        raise AIError('duplicate_items', '新闻编号不能重复。', 422)
    rows = list(await db.scalars(select(NewsItem).where(NewsItem.id.in_(ids)).order_by(NewsItem.id)))
    if len(rows) != len(ids):
        raise AIError('not_found', '部分新闻记录已不存在。', 404)
    return rows


async def set_labels(db, item_id, body):
    item = await required(db, NewsItem, item_id, True)
    if fingerprint(item) != body.input_hash:
        raise AIError('news_input_changed', '新闻内容已变化，请重新核对分类建议。', 409)
    await db.execute(delete(NewsItemTag).where(NewsItemTag.news_item_id == item_id))
    for label in sorted(set(body.tags)):
        await db.execute(insert(NewsTag).values(name=label).on_conflict_do_nothing(index_elements=['name']))
        tag_id = await db.scalar(select(NewsTag.id).where(NewsTag.name == label))
        db.add(NewsItemTag(news_item_id=item_id, tag_id=tag_id))
    item.category, item.updated_at = body.category, now()
    await db.commit()
    return await item_labels(db, item_id)


async def item_labels(db, item_id):
    item = await required(db, NewsItem, item_id)
    tags = list(await db.scalars(select(NewsTag.name).join(NewsItemTag).where(
        NewsItemTag.news_item_id == item_id).order_by(NewsTag.name)))
    return dict(item_id=str(item_id), category=item.category, tags=tags, input_hash=fingerprint(item))


async def editorial_lock(db):
    # One ordering for merge/split/add operations avoids cross-event deadlocks.
    await db.execute(select(func.pg_advisory_xact_lock(EDITORIAL_LOCK)))


def editable(event, version):
    if event.version != version or event.status == 'merged':
        raise AIError('version_conflict', '事件已变化或已合并，请刷新后重试。', 409)


def changed(db, event, actor_id, action, details):
    db.add(NewsEventChange(event_id=event.id, actor_id=actor_id, action=action, details=details))


async def event_bounds(db, event):
    await db.flush()
    bounds = (await db.execute(select(func.min(NewsItem.first_seen_at), func.max(NewsItem.last_seen_at))
        .join(NewsEventItem, NewsEventItem.news_item_id == NewsItem.id)
        .where(NewsEventItem.event_id == event.id))).one()
    if bounds[0]:
        event.first_seen_at, event.last_seen_at = bounds
    event.updated_at, event.version = now(), event.version + 1


async def create_event_record(db, title, summary, items, actor_id, analysis_id=None):
    event = NewsEvent(title=title, summary=summary, first_seen_at=min(i.first_seen_at for i in items),
                      last_seen_at=max(i.last_seen_at for i in items))
    db.add(event)
    await db.flush()
    db.add_all(NewsEventItem(event_id=event.id, news_item_id=i.id) for i in items)
    changed(db, event, actor_id, 'create', {'item_ids': [str(i.id) for i in items], 'analysis_id': str(analysis_id) if analysis_id else None})
    return event


async def create_event(db, body, actor_id):
    await editorial_lock(db)
    items = await selected_items(db, body.item_ids)
    event = await create_event_record(db, body.title, body.summary, items, actor_id)
    await db.commit()
    return event


async def edit_event(db, event_id, body, actor_id):
    await editorial_lock(db)
    event = await required(db, NewsEvent, event_id, True)
    editable(event, body.base_version)
    previous = dict(title=event.title, summary=event.summary, status=event.status)
    event.title, event.summary, event.status = body.title, body.summary, body.status
    event.version, event.updated_at = event.version + 1, now()
    changed(db, event, actor_id, 'edit', {'before': previous, 'after': body.model_dump(exclude={'base_version'})})
    await db.commit()
    return event


async def change_event_items(db, event_id, body, actor_id):
    await editorial_lock(db)
    event = await required(db, NewsEvent, event_id, True)
    editable(event, body.base_version)
    items = await selected_items(db, body.item_ids)
    ids = {i.id for i in items}
    existing = set(await db.scalars(select(NewsEventItem.news_item_id).where(NewsEventItem.event_id == event.id)))
    if body.action == 'remove':
        if not ids.issubset(existing) or not existing - ids:
            raise AIError('invalid_event_items', '移除后事件须至少保留一条新闻，且只能移除已有新闻。', 409)
        await db.execute(delete(NewsEventItem).where(NewsEventItem.event_id == event.id, NewsEventItem.news_item_id.in_(ids)))
    else:
        if len(existing | ids) > 100:
            raise AIError('event_too_large', '单事件最多关联 100 条新闻。', 409)
        db.add_all(NewsEventItem(event_id=event.id, news_item_id=i) for i in sorted(ids - existing))
    await event_bounds(db, event)
    changed(db, event, actor_id, body.action, {'item_ids': [str(i) for i in sorted(ids)]})
    await db.commit()
    return event


async def merge_events(db, event_id, body, actor_id):
    if event_id == body.other_id:
        raise AIError('invalid_event_merge', '不能将事件与自身合并。', 422)
    await editorial_lock(db)
    event = await required(db, NewsEvent, event_id, True)
    other = await required(db, NewsEvent, body.other_id, True)
    editable(event, body.base_version)
    editable(other, body.other_version)
    own = set(await db.scalars(select(NewsEventItem.news_item_id).where(NewsEventItem.event_id == event_id)))
    extra = set(await db.scalars(select(NewsEventItem.news_item_id).where(NewsEventItem.event_id == other.id)))
    if len(own | extra) > 100:
        raise AIError('event_too_large', '合并后超过单事件 100 条新闻上限。', 409)
    db.add_all(NewsEventItem(event_id=event.id, news_item_id=i) for i in sorted(extra - own))
    await db.execute(delete(NewsEventItem).where(NewsEventItem.event_id == other.id))
    other.status, other.merged_into_id = 'merged', event.id
    other.version, other.updated_at = other.version + 1, now()
    await event_bounds(db, event)
    changed(db, event, actor_id, 'merge', {'from_event': str(other.id), 'item_ids': [str(i) for i in sorted(extra)]})
    changed(db, other, actor_id, 'merged_into', {'event_id': str(event.id)})
    await db.commit()
    return event


async def split_event(db, event_id, body, actor_id):
    await editorial_lock(db)
    event = await required(db, NewsEvent, event_id, True)
    editable(event, body.base_version)
    own = set(await db.scalars(select(NewsEventItem.news_item_id).where(NewsEventItem.event_id == event_id)))
    ids = set(body.item_ids)
    if len(ids) != len(body.item_ids) or not ids.issubset(own) or not own - ids:
        raise AIError('invalid_event_split', '拆分须选择部分现有新闻，两个事件都须保留新闻。', 409)
    items = await selected_items(db, list(ids))
    child = NewsEvent(title=body.title, summary='', first_seen_at=min(i.first_seen_at for i in items),
                      last_seen_at=max(i.last_seen_at for i in items))
    db.add(child)
    await db.flush()
    db.add_all(NewsEventItem(event_id=child.id, news_item_id=i) for i in sorted(ids))
    await db.execute(delete(NewsEventItem).where(NewsEventItem.event_id == event.id, NewsEventItem.news_item_id.in_(ids)))
    await event_bounds(db, event)
    changed(db, event, actor_id, 'split', {'into_event': str(child.id), 'item_ids': [str(i) for i in sorted(ids)]})
    changed(db, child, actor_id, 'split_from', {'event_id': str(event.id)})
    await db.commit()
    return child


def event_view(event):
    return {k: getattr(event, k) for k in ('id', 'title', 'summary', 'status', 'version', 'merged_into_id',
        'first_seen_at', 'last_seen_at', 'created_at', 'updated_at')}


async def event_detail(db, event_id):
    event = await required(db, NewsEvent, event_id)
    items = list(await db.scalars(select(NewsItem).join(NewsEventItem, NewsEventItem.news_item_id == NewsItem.id)
        .where(NewsEventItem.event_id == event_id).order_by(NewsItem.first_seen_at, NewsItem.id).limit(100)))
    # Observation times come from retained source records, never a generated chronology.
    return {**event_view(event), 'items': [reference(i) | {'last_seen_at': i.last_seen_at.isoformat()} for i in items]}


def normalized(title):
    return ''.join(c for c in unicodedata.normalize('NFKC', title).casefold() if c.isalnum())[:1000]


async def cluster_candidates(db, item_id):
    item = await required(db, NewsItem, item_id)
    candidates = list(await db.scalars(select(NewsItem).where(NewsItem.id != item.id,
        NewsItem.first_seen_at >= item.first_seen_at - timedelta(days=3),
        NewsItem.first_seen_at <= item.first_seen_at + timedelta(days=3))
        .order_by(NewsItem.first_seen_at.desc(), NewsItem.id).limit(300)))
    title = normalized(item.title)
    result = []
    for other in candidates:
        target = normalized(other.title)
        title_score = SequenceMatcher(None, title, target, autojunk=False).ratio() if title and target else 0
        a, b = normalized(item.summary or '')[:1200], normalized(other.summary or '')[:1200]
        summary_score = SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0
        # Lexical candidates only. No semantic-model or factual equivalence claim.
        if len(title) >= 4 and title_score >= .65:
            result.append(dict(item=reference(other), title_similarity=round(title_score, 4),
                summary_similarity=round(summary_score, 4), reason='三日窗口内标题字面相似，须人工核对实体、时间与事实'))
    result.sort(key=lambda r: (-r['title_similarity'], -r['summary_similarity'], r['item']['id']))
    return {'item_id': str(item_id), 'method': 'lexical.v1', 'candidate_limit': 300, 'items': result[:20]}


async def create_topic_record(db, title, rationale, items, scores=None, analysis_id=None, position=None):
    topic = NewsTopic(title=title, rationale=rationale, scores=scores or {}, analysis_id=analysis_id, position=position)
    db.add(topic)
    await db.flush()
    db.add_all(NewsTopicReference(topic_id=topic.id, news_item_id=i.id, title_snapshot=i.title,
        url_snapshot=i.canonical_url, source_name_snapshot=i.source_name_snapshot) for i in items)
    return topic


async def topic_view(db, topic):
    refs = list(await db.scalars(select(NewsTopicReference).where(NewsTopicReference.topic_id == topic.id)
        .order_by(NewsTopicReference.news_item_id)))
    return {**{k: getattr(topic, k) for k in ('id', 'analysis_id', 'title', 'rationale', 'scores', 'status',
        'favorite', 'version', 'idea_id', 'document_id', 'created_at', 'updated_at')},
        'references': [dict(item_id=r.news_item_id, title=r.title_snapshot, url=r.url_snapshot,
                            source_name=r.source_name_snapshot) for r in refs]}


async def create_topic(db, body):
    items = await selected_items(db, body.item_ids)
    topic = await create_topic_record(db, body.title, body.rationale, items)
    await db.commit()
    return topic


async def edit_topic(db, topic_id, body):
    topic = await required(db, NewsTopic, topic_id, True)
    if topic.version != body.base_version or topic.document_id:
        raise AIError('version_conflict', '选题已变化或已建稿，请刷新或在原编辑器继续。', 409)
    for name in ('title', 'rationale', 'favorite', 'status'):
        setattr(topic, name, getattr(body, name))
    topic.version, topic.updated_at = topic.version + 1, now()
    await db.commit()
    return topic


async def topic_to_draft(db, topic_id, body):
    if not body.review_confirmed:
        raise AIError('review_required', '请先核查选题及原始新闻。', 422)
    topic = await required(db, NewsTopic, topic_id, True)
    if topic.document_id:
        # Stable entity link makes double clicks and lost-response retries idempotent.
        return topic
    if topic.version != body.base_version or topic.status != 'selected':
        raise AIError('topic_not_selected', '请刷新并人工将选题设为入选后再建稿。', 409)
    refs = list(await db.scalars(select(NewsTopicReference).where(NewsTopicReference.topic_id == topic.id)
        .order_by(NewsTopicReference.news_item_id)))
    if not refs:
        raise AIError('topic_no_references', '选题缺少原始来源。', 409)
    # Only provenance and an editorial reason are copied; never a news full text.
    notes = '新闻选题 ' + str(topic.id) + '\n' + topic.rationale + '\n' + '\n'.join(
        r.source_name_snapshot + ' · ' + r.title_snapshot + '\n' + (r.url_snapshot or '无原文链接') for r in refs)
    idea = Idea(kind='idea', title=topic.title, summary=topic.rationale, source_notes=notes,
                source_url=refs[0].url_snapshot, status='drafted', keywords=[])
    db.add(idea)
    await db.flush()
    doc = Document(idea_id=idea.id, title=topic.title, body_markdown='', summary=topic.rationale, tags=[], status='draft')
    db.add(doc)
    await db.flush()
    await snapshot(db, doc, '新闻选题创建草稿 · ' + str(topic.id))
    topic.idea_id, topic.document_id, topic.status = idea.id, doc.id, 'drafted'
    topic.version, topic.updated_at = topic.version + 1, now()
    await db.commit()
    return topic
