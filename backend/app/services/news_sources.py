"""Source configuration rules. This module never performs network requests."""
import ipaddress
import re
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NewsCrawlLog, NewsCrawlTask, NewsHotSnapshot, NewsItem, NewsSource
from app.services.provider_keys import AIError

_CREDENTIAL_QUERY_PARTS = {
    'access', 'auth', 'authorization', 'cookie', 'credential', 'csrf', 'key',
    'password', 'private', 'secret', 'session', 'signature', 'signing', 'token',
}
_LOCAL_SUFFIXES = ('.localhost', '.local', '.internal', '.lan', '.home.arpa')


def now() -> datetime:
    return datetime.now(timezone.utc)


def validate_feed_url(value: str | None) -> str | None:
    """Reject malformed/private-looking feed URLs before storage.

    This is only configuration validation. It is not an SSRF-safe fetcher and
    must never be used as authorization to make an outbound request.
    """
    if value is None:
        return None
    value = value.strip()
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise AIError('invalid_source_url', '订阅地址格式不合法。', 422) from exc
    if parsed.scheme.lower() not in {'http', 'https'} or not host:
        raise AIError('invalid_source_url', '订阅地址必须是有效的 HTTP(S) 地址。', 422)
    if parsed.username is not None or parsed.password is not None or parsed.fragment:
        raise AIError('invalid_source_url', '订阅地址不能包含用户信息或片段。', 422)
    if port is not None and port != (443 if parsed.scheme.lower() == 'https' else 80):
        raise AIError('invalid_source_url', '订阅地址端口不受支持。', 422)
    normalized_host = host.rstrip('.').lower()
    try:
        ipaddress.ip_address(normalized_host)
    except ValueError:
        pass
    else:
        raise AIError('invalid_source_url', '订阅地址不能使用 IP 字面量。', 422)
    if ('.' not in normalized_host or normalized_host.endswith(_LOCAL_SUFFIXES)
            or re.fullmatch(r'[0-9.]+', normalized_host)
            or normalized_host.startswith('0x')):
        raise AIError('invalid_source_url', '订阅地址必须使用公开域名。', 422)
    try:
        ascii_host = normalized_host.encode('idna').decode('ascii')
    except UnicodeError as exc:
        raise AIError('invalid_source_url', '订阅地址域名格式不合法。', 422) from exc
    if len(ascii_host) > 253:
        raise AIError('invalid_source_url', '订阅地址域名过长。', 422)
    if any(_is_credential_query_key(key) for key, _ in parse_qsl(parsed.query, keep_blank_values=True)):
        raise AIError('invalid_source_url', '订阅地址查询参数不能包含凭据。', 422)
    return value


def _is_credential_query_key(key: str) -> bool:
    # Split snake/kebab/dotted and camelCase spellings, while avoiding false
    # positives such as an innocent parameter named ``monkey``.
    camel_split = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', '_', key)
    parts = re.findall(r'[a-z0-9]+', camel_split.casefold())
    compact = ''.join(parts)
    return bool(_CREDENTIAL_QUERY_PARTS.intersection(parts)) or compact in {
        'apikey', 'accesskey', 'accesstoken', 'clientsecret', 'privatekey',
        'keyid', 'awsaccesskeyid', 'xamzsignature', 'xamzcredential',
    }


def validate_terms_url(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise AIError('invalid_terms_url', '条款地址格式不合法。', 422) from exc
    if (parsed.scheme.lower() != 'https' or not host or parsed.username is not None
            or parsed.password is not None or parsed.fragment or port not in (None, 443)):
        raise AIError('invalid_terms_url', '条款地址必须是无凭据的 HTTPS 地址。', 422)
    return value


def validate_source_feed_url(kind: str, value: str | None) -> str | None:
    """Apply source-kind invariants before persistence; this does not fetch URLs."""
    if kind == 'rss':
        result = validate_feed_url(value)
        if result is None:
            raise AIError('invalid_source_url', 'RSS 来源必须保留订阅地址。', 422)
        return result
    if value is not None:
        raise AIError('invalid_source_url', '只有 RSS 来源可以配置订阅地址。', 422)
    return None


def validate_hotlist_api_url(kind: str, value: str | None) -> str | None:
    if value is None:
        return None
    if kind != 'hotlist':
        raise AIError('invalid_source_url', '只有热榜来源可以配置热榜 API。', 422)
    validated = validate_feed_url(value)
    if not validated or urlsplit(validated).scheme.lower() != 'https':
        raise AIError('invalid_source_url', '热榜 API 必须使用标准端口的公开 HTTPS 地址。', 422)
    return validated


def validate_snapshot_window(captured_after: datetime | None,
                             captured_before: datetime | None) -> None:
    validate_history_window(captured_after, captured_before)


def validate_history_window(captured_after: datetime | None,
                            captured_before: datetime | None) -> None:
    """Validate an unambiguous, half-open UTC-capable history window."""
    for value in (captured_after, captured_before):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise AIError('invalid_time_range', '历史查询时间必须包含时区。', 422)
    if captured_after is not None and captured_before is not None and captured_after >= captured_before:
        raise AIError('invalid_time_range', '历史查询开始时间必须早于结束时间。', 422)


async def get_source(db: AsyncSession, source_id):
    row = await db.scalar(select(NewsSource).where(NewsSource.id == source_id, NewsSource.deleted_at.is_(None)))
    if row is None:
        raise AIError('not_found', '新闻来源不存在。', 404)
    return row


def invalidate_source_verification(row: NewsSource) -> None:
    row.verification_status = 'unverified'
    row.adapter_key = None
    row.verification_type = None
    row.verified_at = None
    row.verification_note = None
    row.enabled = False
    row.last_success_at = None
    row.next_crawl_at = None
    row.safe_error_code = None


async def create_source(db: AsyncSession, body, hotlist_registry=None) -> NewsSource:
    feed_url = validate_source_feed_url(body.kind, body.feed_url)
    hotlist_api_url = validate_hotlist_api_url(body.kind, body.hotlist_api_url)
    if hotlist_api_url:
        from app.services.news_hotlists import PLANNED_PLATFORMS
        if body.platform_key not in {platform.key for platform in PLANNED_PLATFORMS}:
            raise AIError('hotlist_platform_unsupported', '热榜 API 平台不在当前接入范围内。', 422)
    terms_url = validate_terms_url(body.terms_url)
    adapter = hotlist_registry.get(body.platform_key) if body.kind == 'hotlist' and hotlist_registry else None
    evidence = getattr(adapter, 'evidence', None)
    verified = bool(
        not hotlist_api_url and evidence and evidence.ready and body.terms_reviewed
        and terms_url == evidence.terms_url
        and evidence.platform_key == body.platform_key
    )
    identifier = uuid4()
    row = NewsSource(
        id=identifier,
        source_key=f'news-{identifier.hex}',
        name=body.name,
        kind=body.kind,
        platform_key=body.platform_key,
        feed_url=feed_url,
        adapter_key=evidence.adapter_key if verified else None,
        hotlist_api_url=hotlist_api_url,
        terms_url=terms_url,
        terms_reviewed_at=now() if body.terms_reviewed else None,
        poll_interval_seconds=body.poll_interval_seconds,
        category=body.category,
        keywords=body.keywords,
        verification_status='verified' if verified else 'unverified',
        verification_type=evidence.verification_type if verified else None,
        verified_at=evidence.verified_at if verified else None,
        verification_note=evidence.verification_note if verified else None,
        enabled=False,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def update_source(db: AsyncSession, source_id, body, hotlist_registry=None) -> NewsSource:
    row = await get_source(db, source_id)
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        return row

    # Validate activation against the resulting configuration before mutating
    # the ORM object, so a combined edit cannot switch an unverified URL on.
    changed_feed = False
    if 'feed_url' in changes:
        proposed_feed = validate_source_feed_url(row.kind, changes['feed_url'])
        changed_feed = proposed_feed != row.feed_url
    changed_api = False
    if 'hotlist_api_url' in changes:
        proposed_api = validate_hotlist_api_url(row.kind, changes['hotlist_api_url'])
        if proposed_api:
            from app.services.news_hotlists import PLANNED_PLATFORMS
            if row.platform_key not in {platform.key for platform in PLANNED_PLATFORMS}:
                raise AIError('hotlist_platform_unsupported', '热榜 API 平台不在当前接入范围内。', 422)
        changed_api = proposed_api != row.hotlist_api_url
    changed_terms = False
    if 'terms_url' in changes:
        proposed_terms = validate_terms_url(changes['terms_url'])
        changed_terms = proposed_terms != row.terms_url
    invalidates_verification = changed_feed or changed_api or changed_terms or changes.get('terms_reviewed') is False
    if changes.get('enabled') is True and (
        invalidates_verification
        or row.verification_status != 'verified'
        or row.terms_reviewed_at is None
        or not row.terms_url
    ):
        raise AIError('source_not_ready', '来源尚未完成条款审核和真实接入验证，不能启用。', 409)
    if 'feed_url' in changes:
        new_url = proposed_feed
        if new_url != row.feed_url:
            row.feed_url = new_url
            invalidate_source_verification(row)
            row.terms_reviewed_at = None
    if changed_api:
        row.hotlist_api_url = proposed_api
        invalidate_source_verification(row)
        row.terms_reviewed_at = None
    if 'terms_url' in changes:
        new_terms = proposed_terms
        if new_terms != row.terms_url:
            row.terms_url = new_terms
            row.terms_reviewed_at = None
            invalidate_source_verification(row)
    if changes.get('terms_reviewed') is True:
        if not row.terms_url:
            raise AIError('terms_required', '记录条款审核前必须提供条款地址。', 422)
        row.terms_reviewed_at = now()
    elif changes.get('terms_reviewed') is False:
        row.terms_reviewed_at = None
        invalidate_source_verification(row)
    if row.kind == 'hotlist' and not row.hotlist_api_url and changes.get('terms_reviewed') is True and hotlist_registry:
        adapter = hotlist_registry.get(row.platform_key or '')
        evidence = getattr(adapter, 'evidence', None)
        if (evidence and evidence.ready and evidence.platform_key == row.platform_key
                and evidence.terms_url == row.terms_url and row.terms_reviewed_at is not None):
            row.adapter_key = evidence.adapter_key
            row.verification_status = 'verified'
            row.verification_type = evidence.verification_type
            row.verified_at = evidence.verified_at
            row.verification_note = evidence.verification_note
    for key in ('name', 'poll_interval_seconds', 'category', 'keywords'):
        if key in changes:
            setattr(row, key, changes[key])
    if changes.get('enabled') is False:
        row.enabled = False
    elif changes.get('enabled') is True:
        row.enabled = True
    row.updated_at = now()
    await db.commit()
    await db.refresh(row)
    return row


async def archive_source(db: AsyncSession, source_id) -> None:
    row = await get_source(db, source_id)
    row.enabled = False
    row.deleted_at = now()
    row.updated_at = row.deleted_at
    await db.commit()


async def list_sources(db: AsyncSession, *, page: int, page_size: int, kind: str | None = None,
                       enabled: bool | None = None, verification_status: str | None = None,
                       platform_key: str | None = None):
    query = select(NewsSource).where(NewsSource.deleted_at.is_(None))
    if kind:
        query = query.where(NewsSource.kind == kind)
    if platform_key:
        query = query.where(NewsSource.platform_key == platform_key)
    if enabled is not None:
        query = query.where(NewsSource.enabled.is_(enabled))
    if verification_status:
        query = query.where(NewsSource.verification_status == verification_status)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = await db.scalars(query.order_by(NewsSource.created_at.desc(), NewsSource.id).offset((page - 1) * page_size).limit(page_size))
    return list(rows), int(total or 0)


async def list_items(db: AsyncSession, *, page: int, page_size: int, source_id=None,
                     query_text: str | None = None, favorite: bool | None = None,
                     category: str | None = None, seen_after: datetime | None = None,
                     seen_before: datetime | None = None, tag: str | None = None):
    validate_history_window(seen_after, seen_before)
    query = select(NewsItem)
    if source_id:
        query = query.where(NewsItem.source_id == source_id)
    if favorite is not None:
        query = query.where(NewsItem.favorite.is_(favorite))
    if category:
        query = query.where(NewsItem.category == category)
    if tag:
        from app.models import NewsItemTag, NewsTag
        query = query.where(select(NewsItemTag.news_item_id).join(NewsTag)
            .where(NewsItemTag.news_item_id == NewsItem.id, NewsTag.name == tag).exists())
    if seen_after:
        query = query.where(NewsItem.first_seen_at >= seen_after)
    if seen_before:
        query = query.where(NewsItem.first_seen_at < seen_before)
    if query_text:
        escaped = query_text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        pattern = f'%{escaped}%'
        query = query.where(NewsItem.title.ilike(pattern, escape='\\') | NewsItem.summary.ilike(pattern, escape='\\'))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = await db.scalars(query.order_by(NewsItem.first_seen_at.desc(), NewsItem.id).offset((page - 1) * page_size).limit(page_size))
    return list(rows), int(total or 0)


async def list_hot_snapshots(db: AsyncSession, *, page: int, page_size: int, source_id=None,
                            list_key: str | None = None, query_text: str | None = None,
                            captured_after: datetime | None = None,
                            captured_before: datetime | None = None, platform_key: str | None = None):
    validate_snapshot_window(captured_after, captured_before)
    query = select(NewsHotSnapshot)
    if platform_key:
        query = query.join(NewsSource, NewsSource.id == NewsHotSnapshot.source_id).where(NewsSource.platform_key == platform_key)
    if source_id:
        query = query.where(NewsHotSnapshot.source_id == source_id)
    if list_key:
        query = query.where(NewsHotSnapshot.list_key == list_key)
    if captured_after:
        query = query.where(NewsHotSnapshot.captured_at >= captured_after)
    if captured_before:
        query = query.where(NewsHotSnapshot.captured_at < captured_before)
    if query_text:
        escaped = query_text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        query = query.where(NewsHotSnapshot.title_snapshot.ilike(f'%{escaped}%', escape='\\'))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = await db.scalars(query.order_by(NewsHotSnapshot.captured_at.desc(), NewsHotSnapshot.id)
                            .offset((page - 1) * page_size).limit(page_size))
    from app.services.news_snapshot_changes import add_snapshot_changes
    return await add_snapshot_changes(db, list(rows)), int(total or 0)


async def list_task_logs(db: AsyncSession, task_id, *, page: int, page_size: int):
    task = await db.get(NewsCrawlTask, task_id)
    if task is None:
        raise AIError('not_found', '采集任务不存在。', 404)
    query = select(NewsCrawlLog).where(NewsCrawlLog.task_id == task_id)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = await db.scalars(query.order_by(NewsCrawlLog.occurred_at.desc(), NewsCrawlLog.id)
                            .offset((page - 1) * page_size).limit(page_size))
    return list(rows), int(total or 0)


async def list_source_logs(db: AsyncSession, source_id, *, page: int, page_size: int,
                           level: str | None = None):
    await get_source(db, source_id)
    query = select(NewsCrawlLog).where(NewsCrawlLog.source_id == source_id)
    if level:
        query = query.where(NewsCrawlLog.level == level)
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = await db.scalars(query.order_by(NewsCrawlLog.occurred_at.desc(), NewsCrawlLog.id)
                            .offset((page - 1) * page_size).limit(page_size))
    return list(rows), int(total or 0)


async def get_item(db: AsyncSession, item_id):
    row = await db.get(NewsItem, item_id)
    if row is None:
        raise AIError('not_found', '新闻不存在。', 404)
    return row


async def update_item(db: AsyncSession, item_id, body) -> NewsItem:
    row = await get_item(db, item_id)
    row.favorite = body.favorite
    row.updated_at = now()
    await db.commit()
    await db.refresh(row)
    return row
