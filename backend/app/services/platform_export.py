import asyncio
import html
import io
import json
import re
import zipfile

from sqlalchemy import select

from app.models import MediaAsset, PlatformImage
from app.schemas.platform import Rules
from app.services.provider_keys import AIError

LIMIT=32*1024*1024
NOTICE='本地模拟预览，不代表平台最终发布效果。'


async def files(db,d):
    return (await db.execute(select(PlatformImage,MediaAsset).join(MediaAsset,MediaAsset.id==PlatformImage.asset_id)
        .where(PlatformImage.draft_id==d.id,PlatformImage.number==d.adaptation_version).order_by(PlatformImage.position))).all()


def inspect(d,p,rows,store):
    r=Rules.model_validate({k:v for k,v in p.constraints_json.items() if k in Rules.model_fields}); warnings=[]
    if not (d.title or '').strip(): warnings.append('标题为空')
    if not d.body.strip(): warnings.append('正文为空')
    if len(d.title or '')>r.title: warnings.append('标题超过内部建议长度')
    if len(d.body)>r.body: warnings.append('正文超过内部建议长度')
    if len(d.tags)>r.tags or len(d.platform_options.get('hashtags',[]))>r.tags: warnings.append('标签数量超过建议')
    if len(rows)>r.images or (len(rows)>1 and not p.capabilities.get('multi_image')): warnings.append('图片数量超过建议')
    if any(len(t)>500 for t in d.body.split('\n')): warnings.append('含超长段落')
    if not p.capabilities.get('html') and re.search(r'<[A-Za-z][^>]*>',d.body): warnings.append('含平台配置未支持的 HTML')
    if not p.capabilities.get('markdown') and re.search(r'(?m)^#{1,6} |\*\*|!\[|```',d.body): warnings.append('含平台配置未支持的 Markdown')
    if re.search(r'!\[[^\]]*\]\(\s*\)',d.body) or any(x not in {str(a.id) for _,a in rows} for x in re.findall(r'/images/assets/([\w-]+)/file',d.body)):
        warnings.append('正文中存在空或未关联的图片引用')
    x,y=map(int,r.ratio.split(':'))
    for i,a in rows:
        if not i.sha256 or not a.sha256 or i.sha256!=a.sha256: warnings.append(f'图片 {i.position+1} 缺少有效哈希')
        try: exists=store.path(a.storage_path).is_file()
        except AIError: exists=False
        if not exists: warnings.append(f'图片 {i.position+1} 文件缺失或路径无效')
        if a.width and a.height and abs(a.width/a.height/(x/y)-1)>.12: warnings.append(f'图片 {i.position+1} 的建议比例为 {r.ratio}')
    return warnings


def render(d,fmt,placements):
    title=d.title or ''; summary=d.summary or ''; topics=' '.join(d.platform_options.get('hashtags',[])); tags=' · '.join(d.tags)
    pieces=d.body.split('\n\n')
    if fmt=='html':
        e=html.escape
        pics=''.join(f'<figure><img src="{url}" alt="{e(cap)}"><figcaption>{e(cap)}</figcaption></figure>' for url,cap in placements)
        return ('<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src \'self\'"></head><body>'
            +f'<article><h1>{e(title)}</h1><aside>{e(summary)}</aside>'+''.join('<p>'+e(s).replace('\n','<br>')+'</p>' for s in pieces)
            +pics+f'<footer>{e(tags)} {e(topics)}</footer></article></body></html>').encode()
    refs='\n'.join((f'![图片]({url})\n{cap}' if fmt=='md' else f'{cap} {url}') for url,cap in placements)
    return '\n\n'.join(filter(None,[('# ' if fmt=='md' else '')+title,summary,d.body,refs,tags,topics])).encode()


async def package(d,p,rows,store,fmt):
    entries=[]; budget=sum(a.size_bytes for _,a in rows)
    if fmt=='zip' and budget>LIMIT: raise AIError('export_limit','图片包超过 32 MiB。',413)
    for i,a in rows:
        ext={'image/png':'png','image/webp':'webp','image/jpeg':'jpeg'}.get(a.mime_type)
        if not ext or not i.sha256: raise AIError('invalid_asset','图片未通过核验。',409)
        name=f'images/{i.position:02}-{a.id}.{ext}' if fmt=='zip' else f'/api/v1/platform/drafts/{d.id}/images/{a.id}/file'
        entries.append((name,i.caption))
    if fmt!='zip': return render(d,fmt,entries)
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_STORED) as z:
        for ext in ('md','html','txt'): z.writestr('article.'+ext,render(d,ext,entries))
        z.writestr('manifest.json',json.dumps({'platform':p.platform_key,'preferred':p.capabilities.get('format'),'revision':d.adaptation_version,
            'source_version':d.source_snapshot.get('version'),'mock':d.platform_options.get('mock',False),'images':[
            {'path':name,'purpose':i.purpose,'sha256':i.sha256,'caption':i.caption} for (name,_),(i,a) in zip(entries,rows)]},ensure_ascii=False))
        for (name,_),(i,a) in zip(entries,rows):
            data=await asyncio.to_thread(store.read,a.storage_path,i.sha256)
            if out.tell()+len(data)+8192>LIMIT: raise AIError('export_limit','导出包超过 32 MiB。',413)
            z.writestr(name,data)
    return out.getvalue()
