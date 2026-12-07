"""RSS verification and idempotent persistence helpers."""
from __future__ import annotations

from datetime import datetime, timezone
import unicodedata
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NewsSource
from app.services.news_feed_parser import FeedItem, ParsedFeed, parse_feed
from app.services.news_fetch import SafeNewsFetcher
from app.services.news_items import upsert_news_item
from app.services.news_sources import get_source
from app.services.provider_keys import AIError


def now() -> datetime:
    return datetime.now(timezone.utc)


async def verify_rss_source(db: AsyncSession, source_id: UUID, fetcher: SafeNewsFetcher, *, commit=True) -> NewsSource:
    """Make one explicit safe HTTP request and record endpoint evidence only."""
    source = await get_source(db, source_id)
    if source.kind != "rss" or not source.feed_url:
        raise AIError("source_kind_unsupported", "该来源不是 RSS/Atom 订阅源。", 409)
    if not source.terms_url or source.terms_reviewed_at is None:
        raise AIError("terms_required", "请先记录来源条款地址并完成审核。", 409)
    requested_url = source.feed_url
    requested_terms_url = source.terms_url
    requested_terms_reviewed_at = source.terms_reviewed_at
    requested_revision = source.updated_at
    assert requested_url is not None

    response = await fetcher.fetch(requested_url)
    if response.status_code != 200:
        status = 429 if response.status_code == 429 else (502 if response.status_code >= 500 else 422)
        raise AIError("news_feed_http_status", "订阅地址未返回可验证的成功响应。", status)
    parsed = parse_feed(response.body, base_url=getattr(response, 'final_url', requested_url))
    # Bind verification to the exact URL and terms snapshot fetched above. A
    # concurrent edit must not accidentally verify a replacement feed URL.
    await db.refresh(source, with_for_update=True)
    if (source.deleted_at is not None or source.kind != "rss"
            or source.feed_url != requested_url or source.terms_url != requested_terms_url
            or source.terms_reviewed_at != requested_terms_reviewed_at
            or source.updated_at != requested_revision):
        raise AIError("source_changed_during_verification", "来源配置在验证期间发生变化，请重新验证。", 409)
    verified_at = now()
    source.verification_status = "verified"
    source.verification_type = "rss_live"
    source.verified_at = verified_at
    source.verification_note = f"已通过 {parsed.format.upper()} 格式解析验证；来源条款已由管理员记录并审核。"
    source.safe_error_code = None
    source.updated_at = verified_at
    source.enabled = False
    source.next_crawl_at = None
    # Verification does not enable polling. The administrator must explicitly enable it.
    if commit:
        await db.commit()
        await db.refresh(source)
    return source


async def persist_feed_items(
    db: AsyncSession, source: NewsSource, parsed: ParsedFeed, captured_at: datetime,
) -> tuple[int, int]:
    """Append new source-scoped stories and update last-seen on duplicates."""
    created = 0
    for item in parsed.items:
        if not matches_keywords(item, source.keywords):
            continue
        _, inserted = await upsert_news_item(db, source, item, captured_at)
        created += int(inserted)
    return parsed.entries_seen, created


def matches_keywords(item: FeedItem, keywords: list[str]) -> bool:
    """Empty filter accepts all; otherwise any literal title/summary match."""
    if not keywords:
        return True
    text = unicodedata.normalize('NFKC', f'{item.title} {item.summary or ""}').casefold()
    return any(unicodedata.normalize('NFKC', keyword).casefold() in text for keyword in keywords)
