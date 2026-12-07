"""Bounded inputs, attributed suggestions and versioned human decisions."""
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator
from app.schemas.common import DTO

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Refs = Annotated[list[UUID], Field(min_length=1, max_length=20)]
Kind = Literal['analysis', 'daily', 'topics']


class AnalysisOrder(DTO):
    request_id: UUID
    kind: Kind = 'analysis'
    item_ids: list[UUID] = Field(default_factory=list, max_length=20)
    event_id: UUID | None = None
    report_date: date | None = Field(None, ge=date(1900, 1, 1), le=date(9998, 12, 31))
    model_id: UUID | None = None
    charge_confirmed: bool = False
    sharing_confirmed: bool = False

    @model_validator(mode='after')
    def selection(self):
        if len(set(self.item_ids)) != len(self.item_ids):
            raise ValueError('新闻编号不能重复')
        if self.kind == 'daily':
            if self.item_ids or self.event_id or self.report_date is None:
                raise ValueError('日报按上海日期选择新闻，不接受额外新闻或事件编号')
        elif self.report_date or bool(self.item_ids) == bool(self.event_id):
            raise ValueError('请选择新闻或单个事件')
        return self


class EventGroup(DTO):
    title: Title
    reason: Note
    references: Refs


class InsightResult(DTO):
    summary: Note
    category: Label
    keywords: list[Label] = Field(max_length=20)
    entities: list[Label] = Field(max_length=20)
    event_analysis: Note
    heat_analysis: Note
    value_analysis: Note
    trend_analysis: Note
    fact_checks: list[Note] = Field(min_length=1, max_length=10)
    references: Refs
    event_groups: list[EventGroup] = Field(default_factory=list, max_length=10)


class Score(DTO):
    value: float | None = Field(ge=0, le=100)
    reason: Note


class Scores(DTO):
    timeliness: Score
    attention: Score
    value: Score
    difficulty: Score


class TopicSuggestion(DTO):
    title: Title
    rationale: Note
    scores: Scores
    references: Refs


class TopicResult(DTO):
    topics: list[TopicSuggestion] = Field(min_length=1, max_length=5)
    caveats: list[Note] = Field(min_length=1, max_length=10)


class Highlight(DTO):
    title: Title
    summary: Note
    references: Refs


class DailyResult(DTO):
    title: Title
    summary: Note
    highlights: list[Highlight] = Field(min_length=1, max_length=10)
    caveats: list[Note] = Field(min_length=1, max_length=10)


RESULT_SCHEMAS = {'analysis': InsightResult, 'daily': DailyResult, 'topics': TopicResult}


class AnalysisView(DTO):
    id: UUID
    kind: Kind
    status: str
    provider_id: UUID | None
    provider_name: str
    model: str
    prompt_version: int
    schema_hash: str
    input_hash: str
    references: list[dict]
    result: dict | None
    applied_at: datetime | None
    generated_at: datetime | None
    created_at: datetime
    safe_error_code: str | None
    input_tokens: int | None
    output_tokens: int | None
    input_count: int
    available_count: int | None
    report_date: date | None
    adopted_event_groups: dict[str, UUID]


class EventGroupAdoption(DTO):
    group_index: int = Field(ge=0, le=9)
    review_confirmed: bool = False


class ItemLabels(DTO):
    # A content fingerprint avoids silently applying stale classifications.
    input_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    category: Label
    tags: list[Label] = Field(max_length=20)


class EventNew(DTO):
    title: Title
    summary: str = Field('', max_length=4000)
    item_ids: list[UUID] = Field(min_length=1, max_length=100)


class EventEdit(DTO):
    base_version: int = Field(ge=1)
    title: Title
    summary: str = Field('', max_length=4000)
    status: Literal['active', 'archived'] = 'active'


class EventItems(DTO):
    base_version: int = Field(ge=1)
    item_ids: list[UUID] = Field(min_length=1, max_length=100)
    action: Literal['add', 'remove']


class EventMerge(DTO):
    base_version: int = Field(ge=1)
    other_id: UUID
    other_version: int = Field(ge=1)


class EventSplit(DTO):
    base_version: int = Field(ge=1)
    title: Title
    item_ids: list[UUID] = Field(min_length=1, max_length=99)


class TopicNew(DTO):
    title: Title
    rationale: Note
    item_ids: list[UUID] = Field(min_length=1, max_length=20)


class TopicEdit(DTO):
    base_version: int = Field(ge=1)
    title: Title
    rationale: Note
    favorite: bool
    status: Literal['inbox', 'selected', 'rejected']


class TopicDraft(DTO):
    base_version: int = Field(ge=1)
    review_confirmed: bool = False
