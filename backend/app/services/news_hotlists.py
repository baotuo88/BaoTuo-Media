"""Verified hot-list adapter contract and truthful platform catalog.

No adapter is registered by default. A platform is reported as integrated only
when production code registers an adapter together with verification evidence.
This module itself performs no network requests and creates no sample records.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Protocol, Sequence
from urllib.parse import urlsplit

from app.services.provider_keys import AIError
from app.services.news_sources import validate_feed_url, validate_terms_url


@dataclass(frozen=True, slots=True)
class PlannedPlatform:
    key: str
    name: str


PLANNED_PLATFORMS: tuple[PlannedPlatform, ...] = (
    PlannedPlatform('weibo', '微博'),
    PlannedPlatform('douyin', '抖音'),
    PlannedPlatform('zhihu', '知乎'),
    PlannedPlatform('baidu', '百度'),
    PlannedPlatform('bilibili', 'B站'),
    PlannedPlatform('toutiao', '今日头条'),
    PlannedPlatform('xiaohongshu', '小红书'),
    PlannedPlatform('kuaishou', '快手'),
    PlannedPlatform('tieba', '贴吧'),
)
_PLATFORM_KEYS = {platform.key for platform in PLANNED_PLATFORMS}
_LIST_KEY = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,99}$')


@dataclass(frozen=True, slots=True)
class AdapterEvidence:
    """Auditable evidence that permits a platform to be called integrated.

    `verified_at` and `terms_reviewed_at` must represent completed human review;
    adapter metadata must never be inferred from a package's advertised list.
    """

    adapter_key: str
    platform_key: str
    verified_at: datetime | None
    verification_type: str | None
    verification_note: str | None
    terms_url: str | None
    terms_reviewed_at: datetime | None

    @property
    def ready(self) -> bool:
        return bool(
            isinstance(self.adapter_key, str) and self.adapter_key
            and isinstance(self.platform_key, str) and self.platform_key
            and isinstance(self.verified_at, datetime)
            and isinstance(self.verification_type, str) and self.verification_type
            and isinstance(self.verification_note, str) and self.verification_note
            and isinstance(self.terms_url, str) and self.terms_url
            and isinstance(self.terms_reviewed_at, datetime)
        )


@dataclass(frozen=True, slots=True)
class HotListEntry:
    list_key: str
    rank: int
    title: str
    url: str | None = None
    heat_value: Decimal | int | float | str | None = None
    heat_unit: str | None = None


class HotListAdapter(Protocol):
    evidence: AdapterEvidence

    async def collect(self, fetcher) -> Sequence[HotListEntry]:
        """Fetch live data through the shared SSRF-safe HTTP client."""


class HotListAdapterRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, HotListAdapter] = {}

    def register(self, adapter: HotListAdapter) -> None:
        evidence = getattr(adapter, 'evidence', None)
        if (not isinstance(evidence, AdapterEvidence) or not evidence.ready
                or not callable(getattr(adapter, 'collect', None))):
            raise AIError('hotlist_adapter_unverified', '热榜适配器缺少真实验证或条款审核证据。', 409)
        try:
            validate_terms_url(evidence.terms_url)
            validate_feed_url(evidence.terms_url)
        except AIError as exc:
            raise AIError('hotlist_adapter_unverified', '热榜适配器缺少有效的 HTTPS 条款地址。', 409) from exc
        for timestamp in (evidence.verified_at, evidence.terms_reviewed_at):
            if timestamp is None or timestamp.tzinfo is None or timestamp.utcoffset() is None:
                raise AIError('hotlist_adapter_unverified', '热榜验证和条款审核时间必须包含时区。', 409)
            if timestamp.astimezone(timezone.utc) > datetime.now(timezone.utc):
                raise AIError('hotlist_adapter_unverified', '热榜验证和条款审核时间不能晚于当前时间。', 409)
        if (evidence.verified_at < evidence.terms_reviewed_at
                or len(evidence.verification_type) > 30
                or len(evidence.verification_note) > 500):
            raise AIError('hotlist_adapter_unverified', '热榜验证证据的时间顺序或长度不合法。', 409)
        if evidence.platform_key not in _PLATFORM_KEYS:
            raise AIError('hotlist_platform_unsupported', '平台不在当前接入范围内。', 422)
        if not isinstance(evidence.adapter_key, str) or not re.fullmatch(r'[a-z][a-z0-9_.-]{0,99}', evidence.adapter_key):
            raise AIError('hotlist_adapter_invalid', '适配器标识格式不合法。', 422)
        if evidence.platform_key in self._adapters:
            raise AIError('hotlist_adapter_exists', '该平台已注册适配器。', 409)
        if any(row.evidence.adapter_key == evidence.adapter_key for row in self._adapters.values()):
            raise AIError('hotlist_adapter_exists', '该适配器标识已被使用。', 409)
        self._adapters[evidence.platform_key] = adapter

    def get(self, platform_key: str) -> HotListAdapter | None:
        return self._adapters.get(platform_key)

    def catalog(self) -> list[dict]:
        result = []
        for platform in PLANNED_PLATFORMS:
            adapter = self._adapters.get(platform.key)
            evidence = adapter.evidence if adapter else None
            result.append({
                'platform_key': platform.key,
                'platform_name': platform.name,
                'integration_status': 'integrated' if evidence and evidence.ready else 'not_integrated',
                'available': bool(evidence and evidence.ready),
                'adapter_key': evidence.adapter_key if evidence and evidence.ready else None,
                'verification_type': evidence.verification_type if evidence and evidence.ready else None,
                'verified_at': evidence.verified_at if evidence and evidence.ready else None,
                'verification_note': evidence.verification_note if evidence and evidence.ready else None,
                'terms_url': evidence.terms_url if evidence and evidence.ready else None,
                'terms_reviewed_at': evidence.terms_reviewed_at if evidence and evidence.ready else None,
            })
        return result


def validate_entries(entries: Sequence[HotListEntry]) -> list[HotListEntry]:
    """Reject malformed adapter output before it can become a snapshot."""
    if not entries or len(entries) > 1000:
        raise AIError('hotlist_payload_invalid', '热榜返回条目数量不合法。', 502)
    normalized: list[HotListEntry] = []
    unique_ranks: set[tuple[str, int]] = set()
    for item in entries:
        if not isinstance(item, HotListEntry):
            raise AIError('hotlist_payload_invalid', '热榜适配器返回了不支持的数据结构。', 502)
        title = item.title.strip() if isinstance(item.title, str) else ''
        list_key = item.list_key.strip() if isinstance(item.list_key, str) else ''
        if not title or len(title) > 1000 or not _LIST_KEY.fullmatch(list_key):
            raise AIError('hotlist_payload_invalid', '热榜标题或榜单标识不合法。', 502)
        if isinstance(item.rank, bool) or not isinstance(item.rank, int) or not 1 <= item.rank <= 100000:
            raise AIError('hotlist_payload_invalid', '热榜排名不合法。', 502)
        rank_key = (list_key, item.rank)
        if rank_key in unique_ranks:
            raise AIError('hotlist_payload_invalid', '同一榜单出现重复排名。', 502)
        unique_ranks.add(rank_key)
        url = _validate_outbound_link(item.url)
        heat = _validate_heat(item.heat_value)
        if item.heat_unit is not None and not isinstance(item.heat_unit, str):
            raise AIError('hotlist_payload_invalid', '热度单位不合法。', 502)
        unit = item.heat_unit.strip() if isinstance(item.heat_unit, str) else None
        if unit is not None and (not unit or len(unit) > 60):
            raise AIError('hotlist_payload_invalid', '热度单位不合法。', 502)
        normalized.append(HotListEntry(list_key, item.rank, title, url, heat, unit))
    return normalized


def _validate_heat(value) -> Decimal | None:
    if value is None:
        return None
    try:
        heat = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise AIError('hotlist_payload_invalid', '热度数值不合法。', 502) from None
    if not heat.is_finite() or heat < 0 or heat.adjusted() > 17 or heat.as_tuple().exponent < -6:
        raise AIError('hotlist_payload_invalid', '热度数值超出允许范围。', 502)
    return heat


def _validate_outbound_link(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 2048:
        raise AIError('hotlist_payload_invalid', '原文链接长度不合法。', 502)
    try:
        parsed = urlsplit(value.strip())
        _ = parsed.port
    except ValueError:
        raise AIError('hotlist_payload_invalid', '原文链接格式不合法。', 502) from None
    if (parsed.scheme.lower() not in {'http', 'https'} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None or parsed.fragment):
        raise AIError('hotlist_payload_invalid', '原文链接必须是无凭据的 HTTP(S) 地址。', 502)
    try:
        return validate_feed_url(value.strip())
    except AIError:
        raise AIError('hotlist_payload_invalid', '原文链接不能指向本机、内网或包含凭据。', 502) from None
