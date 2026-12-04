from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, HttpUrl, model_validator

from app.schemas.common import DTO
from app.schemas.writing import Label, Revision


class Rules(DTO):
    voice: Label = '编辑笔记'
    opening: Label = '导读'
    closing: Label = '延伸思考'
    layout: Label = '文章'
    cover: Label = '建议人工选择封面'
    ratio: Literal['16:9','9:16','3:4','4:3','1:1'] = '16:9'
    title: int = Field(60,ge=1,le=500)
    body: int = Field(3000,ge=20,le=200000)
    tags: int = Field(5,ge=0,le=30)
    images: int = Field(9,ge=0,le=32)
    summary: int = Field(120,ge=1,le=1000)


class Profile(DTO):
    platform_key: str
    display_name: str
    region: str
    capabilities: dict
    constraints_json: dict
    publish_url: str | None
    is_enabled: bool


class DraftCreate(DTO):
    document_id: UUID
    version: int = Field(ge=1)
    platform: Label
    request_id: UUID


class Adapt(Revision):
    request_id: UUID
    length: Literal['normal','short','expanded'] = 'normal'
    tone: Label = '自然'


class ImageInput(DTO):
    asset_id: UUID
    purpose: Literal['cover','body','thumbnail','social','poster','custom'] = 'body'
    caption: str = Field('',max_length=500)


class Images(Revision):
    images: list[ImageInput] = Field(max_length=32)

    @model_validator(mode='after')
    def unique(self):
        if len({(i.asset_id,i.purpose) for i in self.images})!=len(self.images) or any(sum(i.purpose==p for i in self.images)>1 for p in ('cover','thumbnail')):
            raise ValueError('重复图片或封面')
        return self


class Edit(Revision):
    title: str = Field(max_length=500)
    body: str = Field(max_length=200000)
    summary: str = Field('',max_length=10000)
    tags: list[Label] = Field(default_factory=list,max_length=30)
    hashtags: list[Label] = Field(default_factory=list,max_length=30)


class Crop(Revision):
    position: int = Field(ge=0,lt=32)
    width: int = Field(ge=32,le=1600)
    height: int = Field(ge=32,le=1600)


class ExportItem(Revision):
    id: UUID


class ExportBatch(DTO):
    drafts: list[ExportItem] = Field(min_length=1,max_length=20)


class DraftItem(DTO):
    id: UUID
    platform: str
    title: str | None
    status: str
    adaptation_version: int
    created_at: datetime
    updated_at: datetime
    source_id: UUID | None
    source_version: int | None


class ImageView(DTO):
    asset_id: UUID
    position: int
    purpose: str
    sha256: str | None
    caption: str


class DraftDetail(DraftItem):
    source_snapshot: dict
    body: str
    summary: str | None
    tags: list
    platform_options: dict
    images: list[ImageView]


class History(DTO):
    number: int
    reason: str
    created_at: datetime


class PreviewData(DTO):
    draft: DraftDetail
    profile: Profile
    notice: str
    warnings: list[str]


class Job(DTO):
    id: UUID
    status: str
    error_message: str | None
    payload: dict
    updated_at: datetime


class Publication(Revision):
    status: Literal['ready','published','failed','deleted']
    request_id: UUID | None = None
    confirmed_platform: str | None = Field(None,max_length=60)
    confirmed_version: int | None = Field(None,ge=1)
    published_url: HttpUrl | None = None
    published_at: AwareDatetime | None = None
    confirmed: bool = False
    notes: str = Field('',max_length=2000)

    @model_validator(mode='after')
    def manual(self):
        if self.published_url and (self.published_url.username or self.published_url.password):
            raise ValueError('链接不能包含凭据')
        if self.published_at and self.published_at>datetime.now(timezone.utc): raise ValueError('发布时间不得在未来')
        if self.status=='published' and not (self.confirmed and self.confirmed_platform and self.confirmed_version==self.base_version and self.published_at and self.published_url):
            raise ValueError('请确认已手动发布，并填写链接及时间')
        return self


class PublicationView(DTO):
    id: UUID
    platform_draft_id: UUID
    status: str
    published_url: str | None
    published_at: datetime | None
    notes: str | None
    created_at: datetime
    metrics_json: dict
    revision_number: int | None
    exported_at: datetime | None
    updated_at: datetime
