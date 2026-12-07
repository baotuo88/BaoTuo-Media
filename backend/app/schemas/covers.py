import unicodedata
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, field_validator

from app.schemas.common import DTO

Color = Annotated[str, StringConstraints(pattern=r'^#[0-9a-fA-F]{6}$')]
Digest = Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{64}$')]


class CoverDesign(DTO):
    title: str = Field(min_length=1, max_length=120)
    subtitle: str = Field('', max_length=180)
    size: Literal['1200x630', '1080x1080', '1080x1440', '1920x1080'] = '1200x630'
    font: Literal['sans', 'serif'] = 'sans'
    title_size: int = Field(72, ge=16, le=160)
    subtitle_size: int = Field(32, ge=12, le=80)
    margin: int = Field(64, ge=24, le=160)
    spacing: int = Field(12, ge=0, le=40)
    position: Literal['top', 'center', 'bottom'] = 'bottom'
    align: Literal['left', 'center'] = 'left'
    fit: Literal['cover', 'contain'] = 'cover'
    text_color: Color = '#ffffff'
    background_color: Color = '#172d27'
    panel_color: Color = '#000000'
    panel_opacity: int = Field(60, ge=0, le=90)
    output_format: Literal['png', 'jpeg'] = 'png'

    @field_validator('title', 'subtitle')
    @classmethod
    def safe_text(cls, value, info):
        value = unicodedata.normalize('NFC', value.replace('\r\n', '\n')).strip()
        if any(unicodedata.category(c).startswith('C') and c != '\n' for c in value):
            raise ValueError('不支持控制字符或隐藏格式字符')
        if info.field_name == 'title' and not value:
            raise ValueError('标题不能为空')
        return value


class CoverSave(DTO):
    request_id: UUID
    design: CoverDesign
    preview_sha256: Digest


class CoverPreview(DTO):
    image_base64: str
    mime_type: str
    sha256: str
    source_sha256: str
    width: int
    height: int
    layout: dict


class CoverFont(DTO):
    id: str
    name: str
    ready: bool
    reason: str | None = None
