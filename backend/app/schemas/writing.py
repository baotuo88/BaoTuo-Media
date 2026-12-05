from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.schemas.common import DTO

Task = Literal['ideas','titles','plan','outline','long','short','continue','section','expand','shorten',
               'polish','rewrite','correct','tone','summary','lead','seo','check']
Key = Annotated[str, StringConstraints(pattern=r'^[a-z][a-z0-9_.-]{0,79}$')]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class Brief(DTO):
    theme: str = Field('', max_length=300)
    keywords: list[Label] = Field(default_factory=list, max_length=30)
    audience: str = Field('', max_length=500)
    platform: str = Field('', max_length=120)
    direction: str = Field('', max_length=120)
    style: str = Field('', max_length=120)
    goal: str = Field('', max_length=500)
    length: int = Field(800, ge=20, le=20000)
    count: int = Field(3, ge=1, le=10)


class Generate(DTO):
    task: Task
    mode: Literal['mock', 'provider'] = Field('provider', description='仅 provider 可生成；mock 仅用于识别并拒绝旧客户端请求。')
    request_id: UUID | None = None
    template_key: Key | None = None
    brief: Brief = Field(default_factory=Brief)
    source: str = Field('', max_length=200000)
    values: dict[Key, Annotated[str, StringConstraints(max_length=4000)]] = Field(default_factory=dict, max_length=20)
    model_id: UUID | None = None
    provider_id: UUID | None = None
    document_id: UUID | None = None

    @model_validator(mode='after')
    def inputs(self):
        if self.mode == 'provider' and self.request_id is None:
            raise ValueError('真实生成需要请求编号，重试时请沿用同一编号')
        if not self.brief.theme.strip() and not self.source.strip():
            raise ValueError('需要主题或素材')
        if self.provider_id and not self.model_id:
            raise ValueError('请指定该供应商下的模型')
        return self


class CandidateChange(DTO):
    favorite: bool | None = None
    status: Literal['inbox','selected','drafted','archived'] | None = None


class DraftNew(DTO):
    title: Title = '未命名草稿'
    idea_id: UUID | None = None


class Revision(DTO):
    base_version: int = Field(ge=1)


class DraftSave(Revision):
    title: Title
    body_markdown: str = Field(max_length=200000)
    summary: str = Field('', max_length=10000)
    tags: list[Label] = Field(default_factory=list, max_length=30)
    status: Literal['draft','review','archived'] = 'draft'


class TemplateEdit(DTO):
    template_key: Key
    category: Task
    name: Label
    system_prompt: str = Field(min_length=1, max_length=8000)
    user_template: str = Field(min_length=1, max_length=16000)
    base_version: int = Field(0, ge=0)
    is_active: bool = True


class Preview(DTO):
    values: dict[Key, Annotated[str, StringConstraints(max_length=200000)]] = Field(max_length=22)


class Listing[T](DTO):
    data: list[T]
    more: bool


class Candidate(DTO):
    id: UUID
    kind: str
    title: str
    summary: str | None
    favorite: bool
    status: str
    keywords: list
    audience: str | None
    content_pillar: str | None
    source_notes: str | None
    updated_at: datetime


class DraftView(DTO):
    id: UUID
    current_version: int
    title: str
    summary: str | None
    body_markdown: str
    tags: list[str]
    status: str


class DraftItem(DTO):
    id: UUID
    current_version: int
    title: str
    tags: list[str]
    status: str
    updated_at: datetime


class VersionItem(DTO):
    id: UUID
    version_no: int
    title: str
    change_note: str | None
    created_at: datetime


class VersionView(DTO):
    version_no: int
    title: str
    body_markdown: str
    details: dict


class TemplateView(DTO):
    id: UUID
    template_key: str
    category: str
    version: int
    name: str
    system_prompt: str
    user_template: str
    variables: list
    is_active: bool


class RouteView(DTO):
    provider_id: UUID | None
    model_id: UUID | None
    model: str
    provider: str


class JobView(DTO):
    id: UUID
    task: Task
    status: str
    mode: Literal['mock', 'provider']
    created_at: datetime
    error_message: str | None
    key: str
    version: int
    route: RouteView
    document_id: UUID | None
    result: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None


class RunView(DTO):
    id: UUID
    provider_id: UUID | None
    model: str | None
    task_type: str
    status: str
    input_tokens: int | None
    output_tokens: int | None
    error_code: str | None
    latency_ms: int | None
    prompt_template_key: str | None
    prompt_version: int | None
    created_at: datetime
    mode: Literal['mock','provider']
    selected_route: RouteView | None
