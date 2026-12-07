"""Validate inline provider results without network requests or persistence."""
import base64
import binascii
from dataclasses import dataclass, field

from app.adapters.image_result import ImageResult, InlineImage, PendingImage, RemoteImage
from app.services.image_store import Picture, decode
from app.services.provider_keys import AIError


@dataclass(frozen=True)
class ValidatedImage:
    index: int
    picture: Picture | None = field(default=None, repr=False)
    error_code: str | None = None


def inline_picture(source: InlineImage, max_bytes: int) -> Picture:
    if type(max_bytes) is not int or not 0 < max_bytes <= 32 * 1024**2:
        raise ValueError('Invalid image byte limit')
    if source.encoding == 'base64':
        # Bound allocation before decoding; then enforce the exact byte limit.
        if not isinstance(source.data, str) or not source.data:
            raise AIError('invalid_image_encoding', '图片编码无效。', 422)
        if len(source.data) > 4 * ((max_bytes + 2) // 3):
            raise AIError('image_size_limit', '供应商返回的图片超过文件大小上限。', 413)
        try:
            data = base64.b64decode(source.data, validate=True)
        except (ValueError, binascii.Error):
            raise AIError('invalid_image_encoding', '图片编码无效。', 422) from None
    elif source.encoding == 'binary' and isinstance(source.data, bytes):
        data = source.data
    else:
        raise AIError('invalid_image_encoding', '图片编码无效。', 422)
    if len(data) > max_bytes:
        raise AIError('image_size_limit', '供应商返回的图片超过文件大小上限。', 413)
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        mime = 'image/png'
    elif data.startswith(b'\xff\xd8\xff'):
        mime = 'image/jpeg'
    elif data.startswith(b'RIFF') and data[8:12] == b'WEBP':
        mime = 'image/webp'
    else:
        raise AIError('invalid_image', '供应商未返回支持的静态图片。', 422)
    if source.mime_type is not None and source.mime_type != mime:
        raise AIError('invalid_image', '图片声明类型与实际文件不符。', 422)
    return decode(data, mime)


def validate_images(result: ImageResult, expected_count: int, max_bytes: int) -> list[ValidatedImage]:
    """Keep successful slots and explicit failures; never retry a generation."""
    if type(expected_count) is not int or not 1 <= expected_count <= 4:
        raise ValueError('Invalid expected image count')
    if type(max_bytes) is not int or not 0 < max_bytes <= 32 * 1024**2:
        raise ValueError('Invalid image byte limit')
    if len(result.images) > expected_count:
        raise AIError('invalid_image_count', '供应商返回的图片数量超过请求数量。', 502)
    validated = []
    for index in range(expected_count):
        if index >= len(result.images):
            validated.append(ValidatedImage(index, error_code='missing_image'))
            continue
        source = result.images[index]
        if isinstance(source, RemoteImage):
            # URL fetching requires a separate allowlisted downloader.
            validated.append(ValidatedImage(index, error_code='remote_image_unsupported'))
        elif isinstance(source, PendingImage):
            # A provider task ID must go through its own polling workflow.
            validated.append(ValidatedImage(index, error_code='image_result_pending'))
        elif isinstance(source, InlineImage):
            try:
                validated.append(ValidatedImage(index, picture=inline_picture(source, max_bytes)))
            except AIError as exc:
                validated.append(ValidatedImage(index, error_code=exc.code))
        else:
            validated.append(ValidatedImage(index, error_code='invalid_image_result'))
    return validated
