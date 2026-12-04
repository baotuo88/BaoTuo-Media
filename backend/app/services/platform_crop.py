import asyncio
import io

from PIL import Image, ImageOps

from app.models import MediaAsset, PlatformDerivative
from app.services.drafts import required, fields
from app.services.image_jobs import persist, store_lock
from app.services.image_store import decode
from app.services.platform_drafts import CONTENT, append, editable, images
from app.services.provider_keys import AIError
from app.services.writing_jobs import now


def crop(store,a,b,sha):
    raw=store.read(a.storage_path,sha)
    with Image.open(io.BytesIO(raw)) as image:
        if image.width*image.height>8000000: raise AIError('invalid_image','图片超过处理上限。',422)
        out=io.BytesIO(); ImageOps.fit(ImageOps.exif_transpose(image).convert('RGB'),(b.width,b.height)).save(out,'JPEG',quality=90)
    return decode(out.getvalue(),'image/jpeg')


async def derive(db,d,b,store):
    editable(d,b.base_version); refs=await images(db,d)
    if b.position>=len(refs): raise AIError('not_referenced','图片位置无效。',422)
    ref=refs[b.position]; a=await required(db,MediaAsset,ref['asset_id']); await store_lock(db)
    if not ref['sha256']: raise AIError('legacy_asset','源图缺少核验信息。',409)
    pic=await asyncio.to_thread(crop,store,a,b,ref['sha256']); created=[]
    try:
        child=await persist(db,store,pic,'crop.jpg',created); child.source_type='derivative'; child.adopted_at=now()
        params={'method':'center-fit','width':b.width,'height':b.height,'original_hash':ref['sha256']}
        child.provenance={**child.provenance,'mock':bool(a.provenance.get('mock')),'original_id':str(a.id),'crop':params}
        await db.flush(); db.add(PlatformDerivative(asset_id=child.id,original_id=a.id,crop=params))
        refs[b.position]={**ref,'asset_id':child.id,'sha256':child.sha256}; await append(db,d,fields(d,CONTENT),refs,'crop','draft')
        await db.commit()
    except Exception:
        # Keep managed files on uncertain commit; storage inventory surfaces any orphan.
        await db.rollback(); raise
