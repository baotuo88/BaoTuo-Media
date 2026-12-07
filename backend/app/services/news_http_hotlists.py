"""Source-scoped HTTP adapters for an explicit BaoTuo JSON exchange contract.

This is our contract, not a claim of compatibility with an untested third-party
API. There is no built-in endpoint, cookie, API key, or generated news content.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from typing import Literal

from pydantic import Field, StrictInt, ValidationError
from sqlalchemy import select

from app.models import NewsSource
from app.schemas.common import DTO
from app.services.news_hotlists import HotListEntry, PLANNED_PLATFORMS, validate_entries
from app.services.news_sources import get_source, validate_hotlist_api_url
from app.services.provider_keys import AIError

HTTP_VERIFICATION = 'hotlist_http_live'
CONTRACT = 'baotuo.hotlist.v1'


class HTTPEntry(DTO):
    list_key: str = Field(min_length=1, max_length=100)
    rank: StrictInt = Field(ge=1, le=100000)
    title: str = Field(min_length=1, max_length=1000)
    url: str = Field(min_length=1, max_length=2048)
    heat_value: Decimal | None = None
    heat_unit: str | None = Field(None, min_length=1, max_length=60)


class HTTPPayload(DTO):
    schema_version: Literal['baotuo.hotlist.v1']
    platform_key: str
    items: list[HTTPEntry] = Field(min_length=1, max_length=1000)


def endpoint_adapter_key(url: str) -> str:
    return 'http.normalized.v1.' + hashlib.sha256(url.encode('utf-8')).hexdigest()


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def decode_hotlist(body: bytes, platform_key: str) -> list[HotListEntry]:
    try:
        if not isinstance(body, bytes) or not body or len(body) > 2 * 1024 * 1024:
            raise ValueError('invalid JSON size')
        payload = HTTPPayload.model_validate(json.loads(body, object_pairs_hook=_unique_object,
                                                        parse_float=Decimal))
        if payload.platform_key != platform_key or platform_key not in {p.key for p in PLANNED_PLATFORMS}:
            raise ValueError('platform mismatch')
        return validate_entries([HotListEntry(item.list_key, item.rank, item.title,
            item.url, item.heat_value, item.heat_unit) for item in payload.items])
    except (ValueError, ValidationError, TypeError, RecursionError, UnicodeError):
        raise AIError('hotlist_payload_invalid', '热榜接口返回不符合已声明的数据协议或平台。', 502) from None


@dataclass(frozen=True, slots=True)
class HTTPHotlistAdapter:
    url: str
    platform_key: str

    async def collect(self, fetcher):
        response = await fetcher.fetch(self.url)
        if response.status_code != 200:
            status = 429 if response.status_code == 429 else 502 if response.status_code >= 500 else 422
            raise AIError('news_hotlist_http_status', '热榜接口未返回成功响应。', status)
        # Do not silently switch the reviewed service through an HTTP redirect.
        if response.final_url != self.url:
            raise AIError('hotlist_endpoint_redirected', '热榜接口已重定向，请审核并配置最终地址后重新验证。', 409)
        return decode_hotlist(response.body, self.platform_key)


def http_source_error(source):
    if (source.kind != 'hotlist' or not source.hotlist_api_url
            or source.platform_key not in {p.key for p in PLANNED_PLATFORMS}
            or source.deleted_at is not None or not source.enabled
            or source.verification_status != 'verified' or source.verified_at is None
            or source.verification_type != HTTP_VERIFICATION
            or not source.verification_note or not source.terms_url or source.terms_reviewed_at is None
            or source.adapter_key != endpoint_adapter_key(source.hotlist_api_url)):
        return AIError('source_not_ready', '热榜 HTTP 来源未启用或缺少匹配的验证及条款记录。', 409)
    return None


async def verify_http_hotlist(db, source_id, fetcher, *, commit=True):
    source = await get_source(db, source_id)
    url = validate_hotlist_api_url(source.kind, source.hotlist_api_url)
    if not url or source.platform_key not in {p.key for p in PLANNED_PLATFORMS}:
        raise AIError('hotlist_not_configured', '请先配置支持当前协议的热榜 HTTPS 接口。', 409)
    if source.terms_reviewed_at is None or not source.terms_url:
        raise AIError('terms_required', '请先审核接口服务和平台数据使用范围，并记录条款。', 409)
    revision = (url, source.platform_key, source.terms_url, source.terms_reviewed_at, source.updated_at)
    # Validation deliberately does not persist returned stories or start polling.
    await HTTPHotlistAdapter(url, source.platform_key).collect(fetcher)
    await db.refresh(source, with_for_update=True)
    current = (source.hotlist_api_url, source.platform_key, source.terms_url,
               source.terms_reviewed_at, source.updated_at)
    if source.deleted_at is not None or current != revision:
        raise AIError('source_changed_during_verification', '来源配置在验证期间改变，请重新验证。', 409)
    source.verification_status = 'verified'
    source.verification_type = HTTP_VERIFICATION
    source.verified_at = datetime.now(timezone.utc)
    source.adapter_key = endpoint_adapter_key(url)
    source.verification_note = '已通过管理员配置的 HTTPS 接口验证 baotuo.hotlist.v1；接口及平台数据条款由管理员确认。'
    source.enabled = False
    source.next_crawl_at = None
    source.safe_error_code = None
    source.updated_at = source.verified_at
    if commit:
        await db.commit()
        await db.refresh(source)
    return source


async def platform_catalog(db, registry):
    """Persisted per-source evidence survives restarts; no startup network calls."""
    catalog = {row['platform_key']: row for row in registry.catalog()}
    sources = await db.scalars(select(NewsSource).where(
        NewsSource.kind == 'hotlist', NewsSource.hotlist_api_url.is_not(None),
        NewsSource.deleted_at.is_(None), NewsSource.verification_status == 'verified',
        NewsSource.verification_type == HTTP_VERIFICATION,
    ).order_by(NewsSource.enabled.desc(), NewsSource.verified_at.desc(), NewsSource.id))
    selected = set()
    for source in sources:
        row = catalog.get(source.platform_key)
        if (row is None or source.verified_at is None
                or not source.terms_url or source.terms_reviewed_at is None or not source.verification_note
                or source.adapter_key != endpoint_adapter_key(source.hotlist_api_url)):
            continue
        if row['available']:
            continue
        if source.platform_key in selected and not (source.enabled and not source.safe_error_code):
            continue
        selected.add(source.platform_key)
        row.update(integration_status='integrated', available=bool(source.enabled and not source.safe_error_code),
                   adapter_key=source.adapter_key, verification_type=source.verification_type,
                   verified_at=source.verified_at, verification_note=source.verification_note,
                   terms_url=source.terms_url, terms_reviewed_at=source.terms_reviewed_at)
    return list(catalog.values())
