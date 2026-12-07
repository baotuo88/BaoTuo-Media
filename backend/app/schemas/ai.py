from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field, SecretStr, field_validator, model_validator

from app.schemas.common import DTO

Kind = Literal['text', 'image']
ProtocolName = Literal['openai-compatible', 'openai-basic']
ImageSize = Annotated[str, Field(pattern=r'^(auto|[1-9][0-9]{1,4}x[1-9][0-9]{1,4})$')]
ImageQuality = Annotated[str, Field(pattern=r'^[a-zA-Z0-9_-]{1,32}$')]


def clean_base(value: str) -> str:
    from httpx import URL
    parsed = urlsplit(value)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or '\\' in value or not value.isascii()
            or any(ord(c) < 33 for c in value) or '%' in parsed.path or '..' in parsed.path):
        raise ValueError('需要不含认证信息、查询参数的 HTTPS Base URL')
    return str(URL(value)).rstrip('/')


class ProviderInput(DTO):
    name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(max_length=2048)
    protocol: ProtocolName = 'openai-compatible'
    timeout: int = Field(30, ge=1, le=900)
    retries: int = Field(1, ge=0, le=2)
    is_enabled: bool = True
    api_key: SecretStr | None = Field(None, min_length=1, max_length=4096)
    _clean = field_validator('base_url')(clean_base)

    @field_validator('api_key')
    @classmethod
    def valid_header(cls, key):
        if key and not all(33 <= ord(c) <= 126 for c in key.get_secret_value()):
            raise ValueError('invalid key')
        return key


class ProviderView(DTO):
    id: UUID
    name: str
    base_url: str | None
    protocol: str
    timeout: int
    retries: int
    is_enabled: bool
    key_mask: str | None


class Capabilities(DTO):
    streaming: bool = False
    negative_prompt: bool = False
    image_sizes: list[ImageSize] = Field(default_factory=list,max_length=20)
    max_images: int = Field(1,ge=1,le=4)
    image_protocol: Literal['images-b64', 'images-native'] | None = None
    image_qualities: list[ImageQuality] = Field(default_factory=list, max_length=12)
    image_formats: list[Literal['png', 'jpeg', 'webp']] = Field(default_factory=list, max_length=3)


class Parameters(DTO):
    temperature: float | None = Field(None, ge=0, le=2)
    max_tokens: int | None = Field(None, ge=1, le=131072)
    size: str | None = Field(None, pattern=r'^(auto|[1-9][0-9]{1,4}x[1-9][0-9]{1,4})$')
    quality: ImageQuality | None = None
    output_format: Literal['png', 'jpeg', 'webp'] | None = None


class ModelInput(DTO):
    name: str = Field(min_length=1, max_length=160)
    model_type: Kind
    capabilities: Capabilities = Field(default_factory=Capabilities)
    parameters: Parameters = Field(default_factory=Parameters)
    is_enabled: bool = True
    is_default: bool = False

    @model_validator(mode='after')
    def consistent(self):
        caps, params = self.capabilities, self.parameters
        if self.model_type == 'text' and (caps.image_protocol or caps.image_qualities or caps.image_formats
                                         or params.quality or params.output_format):
            raise ValueError('图片参数不可用于文本模型')
        if params.quality and params.quality not in caps.image_qualities:
            raise ValueError('默认质量必须包含在声明的图片质量中')
        if params.output_format and params.output_format not in caps.image_formats:
            raise ValueError('默认格式必须包含在声明的图片格式中')
        if caps.image_protocol and params.size and params.size not in caps.image_sizes:
            raise ValueError('默认尺寸必须包含在声明的图片尺寸中')
        if self.model_type=='text' and (self.capabilities.image_sizes or self.capabilities.negative_prompt or self.capabilities.max_images!=1):
            raise ValueError('图片能力不可用于文本模型')
        if self.is_default and not self.is_enabled:
            raise ValueError('停用模型不能作为默认模型')
        if self.model_type == 'text' and self.parameters.size is not None:
            raise ValueError('文本模型不支持图片尺寸')
        if self.model_type == 'image' and (self.capabilities.streaming or self.parameters.max_tokens is not None
                                          or self.parameters.temperature is not None):
            raise ValueError('图片模型不支持文本参数')
        return self


class ModelView(ModelInput):
    id: UUID
    provider_id: UUID
    created_at: datetime
    updated_at: datetime


class Probe(DTO):
    latency_ms: int
    model_count: int
