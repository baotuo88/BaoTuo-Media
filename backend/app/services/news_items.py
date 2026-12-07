"""Source-scoped identity and non-destructive item persistence for collectors."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NewsEvent, NewsEventItem, NewsItem, NewsSource
from app.services.news_feed_parser import FeedItem
from app.services.provider_keys import AIError


async def upsert_news_item(
    db: AsyncSession, source: NewsSource, item: FeedItem, captured_at: datetime,
) -> tuple[UUID, bool]:
    values = dict(
        source_id=source.id, source_native_id=item.native_id,
        canonical_url=item.url, canonical_url_hash=item.url_hash, title=item.title,
        published_at=item.published_at, author=item.author, summary=item.summary,
        source_name_snapshot=source.name, category=source.category,
        first_seen_at=captured_at, last_seen_at=captured_at,
        created_at=captured_at, updated_at=captured_at,
    )
    item_id = await db.scalar(
        pg_insert(NewsItem).values(**values).on_conflict_do_nothing().returning(NewsItem.id)
    )
    if item_id is not None:
        return item_id, True
    # A publisher's native ID remains authoritative if its link changes. Keep
    # the original canonical link so existing content attribution is preserved.
    item_id = await db.scalar(select(NewsItem.id).where(
        NewsItem.source_id == source.id, NewsItem.source_native_id == item.native_id,
    ).limit(1))
    if item_id is None and item.url_hash:
        item_id = await db.scalar(select(NewsItem.id).where(
            NewsItem.source_id == source.id, NewsItem.canonical_url_hash == item.url_hash,
        ).limit(1))
    if item_id is None:
        raise AIError('news_identity_conflict', '新闻标识发生冲突，请重试采集。', 409)
    await db.execute(update(NewsItem).where(NewsItem.id == item_id).values(
        title=item.title,
        published_at=func.coalesce(item.published_at, NewsItem.published_at),
        author=func.coalesce(item.author, NewsItem.author),
        summary=func.coalesce(item.summary, NewsItem.summary),
        last_seen_at=func.greatest(captured_at, NewsItem.last_seen_at),
        updated_at=func.greatest(captured_at, NewsItem.updated_at),
    ))
    # A repeat observation advances its linked events without changing their
    # human-reviewed title/summary or losing independent source records.
    await db.execute(update(NewsEvent).where(NewsEvent.last_seen_at < captured_at,
        select(NewsEventItem.event_id).where(NewsEventItem.event_id == NewsEvent.id,
            NewsEventItem.news_item_id == item_id).exists()).values(
                last_seen_at=captured_at, updated_at=func.greatest(captured_at, NewsEvent.updated_at),
                version=NewsEvent.version + 1))
    return item_id, False
