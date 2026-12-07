from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, field_validator, model_validator

from app.schemas.common import DTO, Page

NewsName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Category = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
PlatformKey = Annotated[str, StringConstraints(pattern=r'^[a-z][a-z0-9_-]{0,59}$')]


class NewsSourceCreate(DTO):
    name: NewsName
    kind: Literal['rss', 'hotlist', 'manual']
    platform_key: PlatformKey | None = None
    feed_url: str | None = Field(None, min_length=1, max_length=2048)
    hotlist_api_url: str | None = Field(None, min_length=1, max_length=2048)
    terms_url: str | None = Field(None, min_length=1, max_length=2048)
    terms_reviewed: bool = False
    poll_interval_seconds: int = Field(1800, ge=60, le=86400)
    category: Category = 'general'
    keywords: list[Keyword] = Field(default_factory=list, max_length=30)

    @field_validator('feed_url', 'terms_url', 'hotlist_api_url')
    @classmethod
    def trim_urls(cls, value: str | None) -> str | None:
        return value.strip() if value else value

    @model_validator(mode='after')
    def check_kind(self):
        if self.kind == 'rss' and not self.feed_url:
            raise ValueError('RSS 来源必须提供订阅地址')
        if self.kind != 'rss' and self.feed_url:
            raise ValueError('只有 RSS 来源可以提供订阅地址')
        if self.kind == 'hotlist' and not self.platform_key:
            raise ValueError('热榜来源必须指定平台标识')
        if self.kind != 'hotlist' and self.platform_key:
            raise ValueError('只有热榜来源可以指定平台标识')
        if self.kind != 'hotlist' and self.hotlist_api_url:
            raise ValueError('只有热榜来源可以配置热榜 API')
        if self.terms_reviewed and not self.terms_url:
            raise ValueError('确认已审核条款时必须提供条款地址')
        return self


class NewsSourcePatch(DTO):
    name: NewsName | None = None
    feed_url: str | None = Field(None, min_length=1, max_length=2048)
    hotlist_api_url: str | None = Field(None, min_length=1, max_length=2048)
    terms_url: str | None = Field(None, min_length=1, max_length=2048)
    terms_reviewed: bool | None = None
    poll_interval_seconds: int | None = Field(None, ge=60, le=86400)
    category: Category | None = None
    keywords: list[Keyword] | None = Field(None, max_length=30)
    enabled: bool | None = None

    @field_validator('feed_url', 'terms_url', 'hotlist_api_url')
    @classmethod
    def trim_urls(cls, value: str | None) -> str | None:
        return value.strip() if value else value

    @model_validator(mode='after')
    def reject_null_for_non_nullable_fields(self):
        # Optional here means "may be omitted" for PATCH, not that a database
        # NOT NULL field may be cleared. Keep explicit nulls from reaching the
        # ORM and turning a client validation error into a server error.
        for field_name in (
            'name', 'poll_interval_seconds', 'category', 'keywords',
            'terms_reviewed', 'enabled',
        ):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f'{field_name} cannot be null')
        return self


class NewsSourceView(DTO):
    id: UUID
    source_key: str
    name: str
    kind: str
    platform_key: str | None
    feed_url: str | None
    adapter_key: str | None
    hotlist_api_url: str | None
    verification_status: str
    verification_type: str | None
    verified_at: datetime | None
    verification_note: str | None
    enabled: bool
    terms_url: str | None
    terms_reviewed_at: datetime | None
    poll_interval_seconds: int
    category: str
    keywords: list[str]
    last_attempt_at: datetime | None
    last_success_at: datetime | None
    next_crawl_at: datetime | None
    safe_error_code: str | None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


class NewsItemView(DTO):
    id: UUID
    source_id: UUID
    source_name_snapshot: str
    title: str
    published_at: datetime | None
    author: str | None
    summary: str | None
    canonical_url: str | None
    category: str
    favorite: bool
    first_seen_at: datetime
    last_seen_at: datetime


class NewsItemPatch(DTO):
    favorite: bool


class NewsTaskView(DTO):
    id: UUID
    source_id: UUID
    trigger: str
    status: str
    attempt: int
    started_at: datetime | None
    finished_at: datetime | None
    next_retry_at: datetime | None
    items_seen: int
    items_created: int
    safe_error_code: str | None
    created_at: datetime


class NewsCrawlOrder(DTO):
    request_id: UUID


class NewsCrawlLogView(DTO):
    id: UUID
    task_id: UUID
    source_id: UUID
    level: Literal['info', 'warning', 'error']
    phase: str
    safe_error_code: str | None
    safe_message: str | None
    redacted_host: str | None
    http_status: int | None
    elapsed_ms: int | None
    safe_metadata: dict
    occurred_at: datetime


class NewsSourcePage(Page[NewsSourceView]):
    pass


class NewsItemPage(Page[NewsItemView]):
    pass


class NewsTaskPage(Page[NewsTaskView]):
    pass


class NewsCrawlLogPage(Page[NewsCrawlLogView]):
    pass


class NewsHotSnapshotView(DTO):
    id: UUID
    source_id: UUID
    crawl_task_id: UUID
    news_item_id: UUID | None
    list_key: str
    rank: int
    title_snapshot: str
    url_snapshot: str | None
    heat_value: Decimal | None
    heat_unit: str | None
    captured_at: datetime
    previous_rank: int | None = None
    rank_change: int | None = None
    heat_change: Decimal | None = None
    comparison_captured_at: datetime | None = None
    is_new: bool | None = None


class NewsHotSnapshotPage(Page[NewsHotSnapshotView]):
    pass


class NewsHotlistPlatform(DTO):
    platform_key: PlatformKey
    platform_name: str
    integration_status: Literal['integrated', 'not_integrated']
    available: bool
    adapter_key: str | None
    verification_type: str | None
    verified_at: datetime | None
    verification_note: str | None
    terms_url: str | None
    terms_reviewed_at: datetime | None


class NewsSourceCount(DTO):
    source_id: UUID
    name: str
    enabled: bool
    archived: bool
    item_count: int


class NewsActivityDay(DTO):
    local_date: date
    news_count: int
    snapshot_count: int


class NewsDashboard(DTO):
    local_date: date
    timezone: str
    today_news_count: int
    today_hot_snapshot_count: int
    source_count: int
    enabled_source_count: int
    task_counts: dict[str, int]
    latest_items: list[NewsItemView]
    latest_tasks: list[NewsTaskView]
    source_counts: list[NewsSourceCount]
    activity_series: list[NewsActivityDay]
