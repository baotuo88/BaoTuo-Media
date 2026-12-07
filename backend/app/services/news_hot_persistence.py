"""Persist each observation while retaining one source-scoped news identity."""
import hashlib
import unicodedata
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NewsCrawlTask, NewsHotSnapshot, NewsSource
from app.services.news_feed_parser import FeedItem, canonical_item_url
from app.services.news_hotlists import HotListEntry
from app.services.news_items import upsert_news_item
from app.services.provider_keys import AIError


async def persist_hot_entries(
    db: AsyncSession, source: NewsSource, task: NewsCrawlTask,
    entries: list[HotListEntry], captured_at: datetime,
) -> tuple[int, int]:
    created = 0
    for entry in entries:
        url, url_hash = canonical_item_url(entry.url)
        if entry.url is not None and url is None:
            raise AIError('hotlist_payload_invalid', '热榜原文链接不能安全规范化。', 502)
        identity = 'url:' + url_hash if url_hash else 'title:' + unicodedata.normalize('NFKC', entry.title).casefold()
        native_id = 'hot:v1:' + hashlib.sha256(identity.encode('utf-8')).hexdigest()
        item = FeedItem(native_id, entry.title, url, url_hash, None, None, None)
        item_id, inserted = await upsert_news_item(db, source, item, captured_at)
        created += int(inserted)
        db.add(NewsHotSnapshot(
            source_id=source.id, crawl_task_id=task.id, news_item_id=item_id,
            list_key=entry.list_key, rank=entry.rank, title_snapshot=entry.title,
            url_snapshot=entry.url, heat_value=entry.heat_value,
            heat_unit=entry.heat_unit, captured_at=captured_at,
        ))
    return len(entries), created
