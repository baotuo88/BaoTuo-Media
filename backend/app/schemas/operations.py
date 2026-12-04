from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, field_validator

from app.schemas.common import DTO
from app.schemas.writing import Revision

Action=Literal['submit','start','approve','reject','revise','withdraw','return']


class Decision(Revision):
    note: str = Field('',max_length=2000)


class EventView(DTO):
    id: UUID
    draft_id: UUID
    version: int
    action: str
    before: str
    after: str
    actor_name: str
    note: str
    created_at: datetime


class Finding(DTO):
    level: Literal['error','warning','info']
    message: str


class MetricInput(DTO):
    kind: str = Field(min_length=1,max_length=64,description='字母、数字、下划线或连字符')
    value: int = Field(strict=True,ge=0,le=10**12)
    observed_at: AwareDatetime
    notes: str = Field('',max_length=1000)

    @field_validator('kind')
    @classmethod
    def metric_name(cls,v):
        if not all(c.isalnum() or c in '_-' for c in v): raise ValueError('指标名格式无效')
        return v

    @field_validator('observed_at')
    @classmethod
    def observed(cls,v):
        if v>datetime.now(timezone.utc): raise ValueError('不能录入未来统计值')
        return v


class MetricView(MetricInput):
    id: UUID
    record_id: UUID
    created_at: datetime
    source: Literal['manual']='manual'


class MetricTotal(DTO):
    platform: str
    kind: str
    value: int
    records: int


class DeskFields(DTO):
    source_title: str | None
    image_count: int
    reviewer: str | None
    reviewed_at: datetime | None
    approved_at: datetime | None
    last_exported_at: datetime | None
    publication_count: int
    last_published_at: datetime | None
    publication_status: str | None
