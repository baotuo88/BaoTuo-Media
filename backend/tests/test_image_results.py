import base64
import hashlib
import io

import pytest
from PIL import Image

from app.adapters.image_result import ImageResult, InlineImage, PendingImage, RemoteImage
from app.services.image_results import inline_picture, validate_images
from app.services.provider_keys import AIError


def picture(fmt='PNG', size=(48, 32)):
    output = io.BytesIO()
    Image.new('RGB', size, 'navy').save(output, fmt)
    return output.getvalue()


@pytest.mark.parametrize('fmt', ['PNG', 'JPEG', 'WEBP'])
@pytest.mark.parametrize('encoding', ['binary', 'base64'])
def test_inline_preserves_original_and_builds_thumbnail(fmt, encoding):
    original = picture(fmt)
    data = original if encoding == 'binary' else base64.b64encode(original).decode('ascii')
    image = inline_picture(InlineImage(data, encoding), len(original))
    assert image.original == original
    assert image.digest == hashlib.sha256(original).hexdigest()
    assert (image.width, image.height, image.fmt) == (48, 32, fmt.lower())
    with Image.open(io.BytesIO(image.thumb)) as thumb:
        assert thumb.format == 'JPEG' and thumb.width <= 320 and thumb.height <= 320


@pytest.mark.parametrize('data', ['%%%%', '不是编码', 'data:image/png;base64,AAAA', 'AAAA\n', ''])
def test_rejects_invalid_base64(data):
    with pytest.raises(AIError, match='invalid_image_encoding'):
        inline_picture(InlineImage(data, 'base64'), 1024)


@pytest.mark.parametrize('encoding', ['binary', 'base64'])
def test_exact_byte_limit(encoding):
    original = picture()
    data = original if encoding == 'binary' else base64.b64encode(original).decode('ascii')
    with pytest.raises(AIError, match='image_size_limit'):
        inline_picture(InlineImage(data, encoding), len(original) - 1)


def test_base64_limit_checked_before_allocation(monkeypatch):
    def unexpected_decode(*args, **kwargs):
        pytest.fail('Oversized input must be rejected before base64 decoding')
    monkeypatch.setattr('app.services.image_results.base64.b64decode', unexpected_decode)
    with pytest.raises(AIError, match='image_size_limit'):
        inline_picture(InlineImage('A' * 100, 'base64'), 4)


@pytest.mark.parametrize('source', [
    InlineImage(b'<svg/>'), InlineImage(b'\x89PNG\r\n\x1a\ncorrupt'),
    InlineImage('not bytes'), InlineImage(b'abc', 'base64'),
])
def test_rejects_invalid_files_and_encoding_types(source):
    with pytest.raises(AIError):
        inline_picture(source, 1024)


def test_rejects_mime_mismatch_and_excess_pixels():
    with pytest.raises(AIError, match='invalid_image'):
        inline_picture(InlineImage(picture(), mime_type='image/jpeg'), 1024)
    with pytest.raises(AIError, match='invalid_image'):
        inline_picture(InlineImage(picture(size=(3000, 3000))), 1024 * 1024)


def test_rejects_animation():
    output = io.BytesIO()
    Image.new('RGB', (32, 32), 'navy').save(
        output, 'PNG', save_all=True, append_images=[Image.new('RGB', (32, 32), 'white')])
    with pytest.raises(AIError, match='invalid_image'):
        inline_picture(InlineImage(output.getvalue()), 1024 * 1024)


def test_partial_result_keeps_order_valid_images_and_missing_slot():
    result = ImageResult((InlineImage(picture()), InlineImage(b'broken'), InlineImage(picture('JPEG'))))
    items = validate_images(result, 4, 1024)
    assert [x.index for x in items] == [0, 1, 2, 3]
    assert [x.error_code for x in items] == [None, 'invalid_image', None, 'missing_image']
    assert items[0].picture.fmt == 'png' and items[2].picture.fmt == 'jpeg'
    assert result.input_tokens is None and result.output_tokens is None and result.total_tokens is None


def test_url_and_async_ids_are_not_downloaded_or_decoded():
    result = ImageResult((RemoteImage('https://private.invalid/image?token=PRIVATE'), PendingImage('PRIVATE')))
    items = validate_images(result, 2, 1024)
    assert [x.error_code for x in items] == ['remote_image_unsupported', 'image_result_pending']
    assert all(x.picture is None for x in items)
    assert 'PRIVATE' not in repr(result) + repr(items)


def test_extra_results_rejected_and_empty_results_explicit():
    with pytest.raises(AIError, match='invalid_image_count'):
        validate_images(ImageResult((InlineImage(picture()),) * 2), 1, 1024)
    assert validate_images(ImageResult(()), 1, 1024)[0].error_code == 'missing_image'


@pytest.mark.parametrize(('count', 'limit'), [(0, 1024), (5, 1024), (True, 1024), (1, 0), (1, 33 * 1024**2)])
def test_invalid_validation_limits(count, limit):
    with pytest.raises(ValueError):
        validate_images(ImageResult(()), count, limit)


def test_storage_publish_is_exclusive_and_cleans_failed_temporary(tmp_path,monkeypatch):
    from app.services.image_store import LocalImages
    store=LocalImages()
    store.root=tmp_path
    key='original/'+'a'*32+'.png'
    store.put(key,b'original')
    with pytest.raises(FileExistsError):
        store.put(key,b'replacement')
    assert store.read(key,None)==b'original'
    def full(_): raise OSError('disk full')
    monkeypatch.setattr('app.services.image_store.os.fsync',full)
    with pytest.raises(OSError):
        store.put('original/'+'b'*32+'.png',b'new')
    assert list((tmp_path/'original').iterdir())==[tmp_path/key]
