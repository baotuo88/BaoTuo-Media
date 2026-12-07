"""Provider-neutral image results; adapters must preserve delivery type."""
from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class InlineImage:
    data: bytes | str = field(repr=False)
    encoding: Literal['binary', 'base64'] = 'binary'
    mime_type: str | None = None


@dataclass(frozen=True)
class RemoteImage:
    url: str = field(repr=False)


@dataclass(frozen=True)
class PendingImage:
    task_id: str = field(repr=False)


ImageSource = InlineImage | RemoteImage | PendingImage


@dataclass(frozen=True)
class ImageResult:
    images: tuple[ImageSource, ...]
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
