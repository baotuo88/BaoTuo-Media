from typing import Literal
from datetime import datetime
from uuid import UUID
from pydantic import Field,model_validator
from app.schemas.common import DTO
from app.schemas.writing import Label

Purpose=Literal['cover','body','social','poster','thumbnail','custom']
SIZES=['256x256','512x512','1024x1024','768x512','512x768','1024x576','576x1024']


class ImageOrder(DTO):
    prompt: str=Field(min_length=1,max_length=6000)
    negative: str=Field('',max_length=2000)
    size: str=Field('512x512',max_length=16)
    count: int=Field(1,ge=1,le=4)
    style: str=Field('',max_length=80)
    purpose: Purpose='cover'
    model_id: UUID|None=None
    provider_id: UUID|None=None
    parent_id: UUID|None=None
    mode: Literal['mock', 'provider'] = 'mock'
    request_id: UUID|None=None
    charge_confirmed: bool=False
    quality: str|None=Field(None,max_length=32)
    output_format: Literal['png','jpeg','webp']|None=None
    plan_id: UUID|None=None
    plan_item: int|None=Field(None,ge=0,le=5)

    @model_validator(mode='after')
    def planning_reference(self):
        if (self.plan_id is None) != (self.plan_item is None):
            raise ValueError('规划编号和项目序号必须同时提供')
        return self


class AssetEdit(DTO):
    category: Label|None=None
    tags: list[Label]|None=Field(None,max_length=30)
    favorite: bool|None=None
    adopt: bool=False


class Batch(DTO):
    ids: list[UUID]=Field(min_length=1,max_length=100)


class Place(DTO):
    asset_id: UUID
    purpose: Purpose


class Placement(DTO):
    base_version:int=Field(ge=1)
    offset:int|None=Field(None,ge=0,le=400000)
    images:list[Place]=Field(max_length=100)

    @model_validator(mode='after')
    def distinct(self):
        if len({(x.asset_id,x.purpose) for x in self.images})!=len(self.images):
            raise ValueError('同一位置类型不可重复插入同一图片')
        if any(sum(x.purpose==p for x in self.images)>1 for p in ('cover','thumbnail')):
            raise ValueError('封面与缩略图各限一张')
        return self


class ImageRoute(DTO):
    model_id:UUID|None
    provider_id:UUID|None
    model:str
    provider:str
    sizes:list[str]
    negative:bool
    max_count:int
    default:bool
    image_protocol: str|None=None
    qualities:list[str]=Field(default_factory=list)
    formats:list[str]=Field(default_factory=list)
    ready:bool=False
    unavailable_reason:str|None=None


class ImageTask(DTO):
    id:UUID
    status:str
    error_message:str|None
    created_at:datetime
    updated_at:datetime
    mode:Literal['mock','provider']
    params:ImageOrder
    route:ImageRoute
    retry_of:UUID|None
    assets:list[UUID]
    items:list[dict]=Field(default_factory=list)
    input_tokens:int|None=None
    output_tokens:int|None=None
    total_tokens:int|None=None
    can_recover:bool=False
    phase:str|None=None


class AssetView(DTO):
    id:UUID
    original_name:str
    mime_type:str
    width:int|None
    height:int|None
    size_bytes:int
    sha256:str|None
    created_at:datetime
    category:str
    tags:list[str]
    favorite:bool
    adopted_at:datetime|None
    source_type:str
    job_id:UUID|None


class Reference(DTO):
    id:UUID
    title:str
    version_no:int
    current_version:int
    purpose:str
    position:int


class AssetDetails(AssetView):
    provenance:dict
    variants:list[UUID]
    references:list[Reference]


class Links(DTO):
    version:int
    images:list[Place]


class StorageView(DTO):
    used:int
    quota:int
    warning:bool
    warn_percent:int
    retention_days:int
    orphans:list[str]
    missing:list[str]
    candidates:list[AssetView]
