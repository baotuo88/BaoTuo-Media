"""Local, deterministic cover typography. Never dispatches an AI call."""
import asyncio
import hashlib
import io
import os
from pathlib import Path
from uuid import UUID, uuid4

from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps
from sqlalchemy import select

from app.models import BackgroundJob, MediaAsset, PlatformDerivative
from app.schemas.covers import CoverDesign
from app.services.drafts import required
from app.services.image_jobs import persist, store_lock
from app.services.image_store import decode
from app.services.provider_keys import AIError
from app.services.system_settings import configure_store


def font_data(kind):
    # Paths are server configuration only; never accept paths or font uploads from clients.
    override = os.getenv('BT_COVER_FONT_'+kind.upper())
    windows = Path(os.getenv('WINDIR', 'C:/Windows'))/'Fonts'
    defaults = [Path('/usr/share/fonts/opentype/noto')/('NotoSansCJK-Regular.ttc' if kind == 'sans' else 'NotoSerifCJK-Regular.ttc'),
                windows/('msyh.ttc' if kind == 'sans' else 'simsun.ttc')]
    paths = [Path(override)] if override else defaults
    for path in paths:
        if not path.is_file():
            continue
        try:
            if path.stat().st_size > 64*1024**2:
                break
            data = path.read_bytes()
            index = 0
            if not override and path.name.startswith('Noto'):
                # Choose the Simplified Chinese face from the installed collection by name.
                for i in range(5):
                    if ImageFont.truetype(io.BytesIO(data), 24, index=i).getname()[0].endswith(' SC'):
                        index = i
                        break
            font = ImageFont.truetype(io.BytesIO(data), 24, index=index)
            return data, index, ' / '.join(font.getname())
        except (OSError, ValueError):
            break
    raise AIError('cover_font_unavailable', '封面字体未安装或不可读取，请管理员配置服务端字体。', 409)


def fonts():
    result = []
    for key in ('sans', 'serif'):
        try:
            _, _, name = font_data(key)
            result.append({'id': key, 'name': name, 'ready': True, 'reason': None})
        except AIError as exc:
            result.append({'id': key, 'name': '无衬线' if key == 'sans' else '衬线', 'ready': False, 'reason': exc.message})
    return result


def lines(text, font, width, maximum):
    if not text:
        return []
    # Reject missing glyphs rather than silently exporting square placeholders.
    missing = font.getmask(chr(0x0378))
    missing_key = (missing.size, bytes(missing))
    for char in set(text)-set(' \n'):
        mask = font.getmask(char)
        if (mask.size, bytes(mask)) == missing_key:
            raise AIError('cover_missing_glyph', '所选字体不支持部分文字，请更换字体或移除特殊字符。', 422)
    wrapped = []
    for paragraph in text.split('\n'):
        current = ''
        for char in paragraph:
            candidate = current+char
            box = font.getbbox(candidate)
            if box[2]-box[0] > width:
                if not current:
                    raise AIError('cover_overflow', '文字超出可用宽度，请减小字号或留白。', 422)
                wrapped.append(current)
                current = char
            else:
                current = candidate
        wrapped.append(current)
    if len(wrapped) > maximum:
        raise AIError('cover_overflow', '文字行数过多，请缩短文字或减小字号。', 422)
    return wrapped


def render(store, asset, design):
    raw = store.read(asset.storage_path, asset.sha256)
    decode(raw, asset.mime_type)  # Reject corrupt, animated and oversized sources before allocation.
    data, index, name = font_data(design.font)
    title_font = ImageFont.truetype(io.BytesIO(data), design.title_size, index=index)
    subtitle_font = ImageFont.truetype(io.BytesIO(data), design.subtitle_size, index=index)
    width, height = map(int, design.size.split('x'))
    with Image.open(io.BytesIO(raw)) as opened:
        source = ImageOps.exif_transpose(opened).convert('RGBA')
        source.load()
    canvas = Image.new('RGBA', (width, height), design.background_color)
    fitted = (ImageOps.fit(source, (width, height), method=Image.Resampling.LANCZOS) if design.fit == 'cover'
              else ImageOps.contain(source, (width, height), method=Image.Resampling.LANCZOS))
    canvas.alpha_composite(fitted, ((width-fitted.width)//2, (height-fitted.height)//2))
    available = width-2*design.margin
    title_lines = lines(design.title, title_font, available, 4)
    subtitle_lines = lines(design.subtitle, subtitle_font, available, 4)
    rows = []
    for group, content, font in [('title', title_lines, title_font), ('subtitle', subtitle_lines, subtitle_font)]:
        for line in content:
            box = font.getbbox(line or '国')
            rows.append((group, line, font, box, max(font.size, box[3]-box[1])))
    total = sum(r[4] for r in rows) + design.spacing*(len(rows)-1)
    if total > height-2*design.margin:
        raise AIError('cover_overflow', '文字超出安全区域，请缩短文字、减小字号或调整留白。', 422)
    y = {'top': design.margin, 'center': (height-total)//2, 'bottom': height-design.margin-total}[design.position]
    padding = min(24, design.margin//2)
    overlay = Image.new('RGBA', canvas.size)
    ImageDraw.Draw(overlay).rectangle((design.margin-padding, y-padding, width-design.margin+padding, y+total+padding),
        fill=(*ImageColor.getrgb(design.panel_color), round(design.panel_opacity*255/100)))
    canvas = Image.alpha_composite(canvas, overlay)
    draw = ImageDraw.Draw(canvas)
    layout_rows = []
    for group, line, font, box, row_height in rows:
        text_width = box[2]-box[0] if line else 0
        x = design.margin if design.align == 'left' else (width-text_width)//2
        if line:
            draw.text((x-box[0], y-box[1]), line, font=font, fill=design.text_color)
        layout_rows.append({'kind': group, 'text': line, 'x': x, 'y': y, 'width': text_width, 'height': row_height})
        y += row_height+design.spacing
    out = io.BytesIO()
    canvas.convert('RGB').save(out, 'PNG' if design.output_format == 'png' else 'JPEG', **({'quality': 92} if design.output_format == 'jpeg' else {}))
    binary = out.getvalue()
    if len(binary) > store.upload_limit:
        raise AIError('upload_limit', '封面输出超过素材文件上限，请改用 JPEG 或较小尺寸。', 413)
    picture = decode(binary, 'image/'+design.output_format)
    return picture, {'renderer': 'cover-v1', 'font_name': name, 'font_sha256': hashlib.sha256(data).hexdigest(),
                     'font_index': index, 'rows': layout_rows}


async def source(db, store, id):
    # Match the deletion lock order: store first, asset second.
    await store_lock(db)
    await configure_store(db, store)
    asset = await required(db, MediaAsset, id, True)
    if not asset.sha256 or not asset.thumbnail:
        raise AIError('legacy_asset', '请先人工核验并重新导入历史原图。', 409)
    return asset


async def save(db, store, id, body):
    await store_lock(db)
    key = 'image.cover:'+str(body.request_id)
    params = {'source_id': str(id), **body.model_dump(mode='json', exclude={'request_id'})}
    previous = await db.scalar(select(BackgroundJob).where(BackgroundJob.idempotency_key == key))
    if previous:
        if previous.payload['params'] != params:
            raise AIError('request_conflict', '此请求编号已用于其他封面参数。', 409)
        asset = await db.get(MediaAsset, UUID(previous.payload['asset_id']))
        if asset is None:
            raise AIError('cover_deleted', '该请求保存的封面已删除，不会自动重新创建。', 410)
        return asset
    original = await source(db, store, id)
    picture, layout = await asyncio.to_thread(render, store, original, body.design)
    if picture.digest != body.preview_sha256:
        raise AIError('cover_preview_changed', '图片、字体或参数与预览不一致，请重新预览再保存。', 409)
    # Reuse the existing derivative FK graph so deletion and backups protect parent images.
    child = await persist(db, store, picture, 'cover-'+uuid4().hex[:8]+'.'+picture.fmt, [])
    child.source_type, child.category = 'derivative', 'cover'
    recipe = {'method': 'cover-v1', 'design': body.design.model_dump(), 'source_sha256': original.sha256, 'layout': layout}
    child.provenance = {**child.provenance, 'mock': bool(original.provenance.get('mock')) or original.source_type == 'mock',
                        'original_id': str(original.id), 'params': {'parent_id': str(original.id)}, 'cover': recipe}
    await db.flush()
    db.add(PlatformDerivative(asset_id=child.id, original_id=original.id, crop=recipe))
    db.add(BackgroundJob(job_type='image.cover', status='success', idempotency_key=key, max_attempts=1,
                         payload={'mode': 'local', 'params': params, 'asset_id': str(child.id)}))
    await db.commit()
    return child
