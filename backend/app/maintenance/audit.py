import asyncio
import hashlib
import json
from pathlib import Path

from alembic.script import ScriptDirectory
from PIL import Image

from app.models import Base
from app.services.image_store import KEY, MIMES
from .vault import digest, regular, require

# Read packaged migrations so adding a revision cannot silently disable backups.
# get_current_head also rejects ambiguous multiple-head migration trees.
HEAD=ScriptDirectory(str(Path(__file__).resolve().parents[2]/'alembic')).get_current_head()
if HEAD is None:
    raise RuntimeError('Packaged database migrations have no head')
VERSION='1.0.0'
TABLES=tuple(sorted(Base.metadata.tables))


async def counts(conn):
    return {t:await conn.fetchval(f'SELECT count(*) FROM "{t}"') for t in TABLES}


def probe(root,n,size,sha,mime,width,height):
    if not isinstance(n,str) or not KEY.fullmatch(n): return ['unmanaged_path']
    p=root/n
    if not p.exists(): return ['missing']
    problems=[]
    try:
        regular(p)
        if size is not None and p.stat().st_size!=size: problems.append('size')
        if not sha or digest(p)!=sha: problems.append('hash')
        with Image.open(p,formats=list(MIMES)) as im:
            if MIMES.get(im.format)!=mime: problems.append('mime')
            if width and height and im.size!=(width,height): problems.append('dimensions')
            require(im.width*im.height<=8000000,'pixel_limit'); im.load()
    except Exception: problems.append('decode_or_unsafe_file')
    return problems


async def inspect(conn,root):
    require(root.is_dir() and root.resolve()==root,'media_root_missing'); inventory={}; issues=[]; known=set()
    for a in await conn.fetch('SELECT id, storage_path, thumbnail, sha256, mime_type,width,height,size_bytes,provenance FROM media_assets'):
        meta=json.loads(a['provenance']); original=a['storage_path']; thumb=a['thumbnail']
        for n,size,sha,mime,w,h,role in [(original,a['size_bytes'],a['sha256'],a['mime_type'],a['width'],a['height'],'original'),
            (thumb,None,meta.get('thumb_sha256'),'image/jpeg',None,None,'thumbnail')]:
            known.add(n); problems=await asyncio.to_thread(probe,root,n,size,sha,mime,w,h)
            if problems: issues.append({'id':str(a['id']),'role':role,'problems':problems,'plan':'restore_from_verified_copy'})
            else: inventory[n]=[(root/n).stat().st_size,sha]
    for name in ('original','generated','thumb'):
        folder=root/name
        if not folder.exists(): continue
        require(folder.resolve()==folder and folder.is_dir(),'unsafe_media_folder')
        for p in folder.iterdir():
            if p.relative_to(root).as_posix() not in known:
                issues.append({'role':name,'file':p.name if KEY.fullmatch(name+'/'+p.name) else '[unmanaged]', 'problems':['orphan'],'plan':'inspect_manually_no_delete'})
    # FK constraints are reapplied by pg_restore. These checks also cover JSON snapshots and logical links.
    checks={
        'version_image': 'SELECT count(*) FROM version_images i LEFT JOIN document_versions v ON v.id=i.version_id LEFT JOIN media_assets a ON a.id=i.asset_id WHERE v.id IS NULL OR a.id IS NULL',
        'platform_revision': 'SELECT count(*) FROM platform_drafts d LEFT JOIN platform_revisions v ON v.draft_id=d.id AND v.number=d.adaptation_version WHERE v.number IS NULL',
        'platform_image': 'SELECT count(*) FROM platform_images i LEFT JOIN media_assets a ON a.id=i.asset_id LEFT JOIN platform_revisions v ON (v.draft_id,v.number)=(i.draft_id,i.number) WHERE a.id IS NULL OR v.number IS NULL OR i.sha256 IS DISTINCT FROM a.sha256',
        'source_hash': "SELECT count(*) FROM platform_drafts WHERE NOT source_snapshot ? 'legacy' AND source_snapshot->>'hash' IS DISTINCT FROM encode(digest(source_snapshot->>'body','sha256'),'hex')",
        'source_images': """SELECT count(*) FROM platform_drafts d WHERE NOT source_snapshot ? 'legacy' AND d.source_snapshot->'images' IS DISTINCT FROM
          (SELECT coalesce(jsonb_agg(jsonb_build_object('asset_id',i.asset_id,'position',i.position,'purpose',i.purpose,'sha256',i.sha256,'caption',i.caption) ORDER BY i.position),'[]'::jsonb) FROM platform_images i WHERE i.draft_id=d.id AND i.number=1)""",
        'publication_revision': 'SELECT count(*) FROM publishing_records r LEFT JOIN platform_revisions v ON (v.draft_id,v.number)=(r.platform_draft_id,r.revision_number) WHERE r.revision_number IS NOT NULL AND v.number IS NULL',
        'legacy_unbound_publications': 'SELECT count(*) FROM publishing_records WHERE revision_number IS NULL',
    }
    relations={k:await conn.fetchval(q) for k,q in checks.items()}
    ok=not any(v for k,v in relations.items() if not k.startswith('legacy_')) and not any(x['problems']!=['orphan'] for x in issues)
    return inventory,{'ok':ok,'issues':issues,'relations':relations,'files':len(inventory),'bytes':sum(v[0] for v in inventory.values()),'read_only':True}
