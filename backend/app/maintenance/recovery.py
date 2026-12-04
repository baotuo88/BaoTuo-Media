import asyncio
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import asyncpg
from sqlalchemy.engine import make_url

from app.services.provider_keys import unseal
from .audit import HEAD,VERSION,counts,inspect
from .vault import CONTENTS,ID,PAYLOAD,Fault,crypt,digest,distinct,exclusive,key,private,require,signed,unpack,utc,verify


def dbargs(url,name=None):
    u=make_url(url); require(u.drivername in ('postgresql','postgresql+asyncpg') and u.database and u.host,'invalid_dsn')
    return dict(database=name or u.database,host=u.host,port=u.port or 5432,user=u.username,password=u.password)


@asynccontextmanager
async def connection(url,name=None):
    c=await asyncpg.connect(**dbargs(url,name),timeout=10)
    try:
        require(c.get_server_version().major==16,'postgres16_required'); yield c
    finally: await c.close()


@asynccontextmanager
async def snapshot(url):
    async with connection(url) as c:
        # Session lock first: acquiring a transaction lock inside REPEATABLE READ could pin an older snapshot while waiting.
        await c.execute("SET statement_timeout='120s'"); await c.execute('SELECT pg_advisory_lock(50005002)')
        async with c.transaction(isolation='repeatable_read',readonly=True): yield c


def tool(url,program,*args,name=None):
    binary=shutil.which(program,path=os.environ.get('PG16_BIN') or os.environ.get('PATH')); require(binary,'postgres_tool_missing')
    p=dbargs(url,name); env={k:v for k,v in os.environ.items() if k.upper() in ('PATH','SYSTEMROOT','WINDIR','TEMP','TMP','LANG','LC_ALL')}
    if os.getenv('BT_PG_LIB'): env['LD_LIBRARY_PATH']=os.environ['BT_PG_LIB']
    require(re.search(rb'\b16\.',subprocess.check_output([binary,'--version'],env=env)),'postgres16_tools_required')
    env.update(PGHOST=p['host'],PGPORT=str(p['port']),PGUSER=p['user'],PGPASSWORD=p['password'] or '',PGDATABASE=p['database'],PGCONNECT_TIMEOUT='10')
    result=subprocess.run([binary,*map(str,args)],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    require(result.returncode==0,program+'_failed')


def journal(root,action,status,**fields):
    path=root/'audit.jsonl'; require(path==path.resolve(),'unsafe_path')
    with path.open('a',encoding='ascii') as f: f.write(json.dumps(dict(time=utc(),action=action,status=status,**fields))+'\n')


def pack(path,media,inventory):
    with tarfile.open(path,'x',format=tarfile.USTAR_FORMAT) as tar:
        for n,(size,_) in sorted(inventory.items()):
            info=tarfile.TarInfo(n); info.size=size; info.mode=0o600
            with (media/n).open('rb') as f: tar.addfile(info,f)
    unpack(path,inventory)


async def backup(url,media,root,id=None):
    key('manifest')
    require(os.environ['BT_BACKUP_KEY'].lower()!=os.getenv('APP_SECRET_KEY','').lower(),'independent_backup_key_required')
    root=private(root,True); media=Path(media).absolute(); distinct(root,media); id=id or 'bt-'+uuid4().hex
    require(ID.fullmatch(id),'invalid_backup_id'); final=root/id; stage=root/(id+'.partial'); require(not os.path.lexists(final),'backup_exists')
    with exclusive(root):
        require(not os.path.lexists(stage),'partial_exists'); stage.mkdir(mode=0o700); require(not os.path.lexists(final),'backup_exists'); journal(root,'backup','started',id=id)
        try:
            # Plain intermediates live only in a private scratch directory. Prefer an encrypted scratch volume.
            with tempfile.TemporaryDirectory(dir=stage) as work:
                work=Path(work); dump=work/'db'; tar=work/'media'; timestamp=utc()
                async with snapshot(url) as c:
                    rev=await c.fetchval('SELECT version_num FROM alembic_version'); require(rev==HEAD,'migration_mismatch')
                    token=await c.fetchval('SELECT pg_export_snapshot()'); records=await counts(c); inventory,report=await inspect(c,media); require(report['ok'],'inventory_failed')
                    await asyncio.to_thread(tool,url,'pg_dump','--format=custom','--no-owner','--no-acl','--snapshot='+token,'--file',dump)
                    await asyncio.to_thread(pack,tar,media,inventory)
                await asyncio.to_thread(tool,url,'pg_restore','--list',dump)
                for plain,n in ((dump,PAYLOAD[0]),(tar,PAYLOAD[1])):
                    await asyncio.to_thread(crypt,plain,stage/n,id+'/'+n)
                (stage/PAYLOAD[2]).write_text(VERSION,encoding='ascii'); (stage/PAYLOAD[3]).write_text(rev,encoding='ascii')
                m=dict(format=1,id=id,result='verified',time=timestamp,application=VERSION,migration=rev,records=records,files=inventory,
                       file_count=len(inventory),total_bytes=report['bytes'],orphan_count=len(report['issues']),hashes={n:digest(stage/n) for n in PAYLOAD})
                signed(stage,m)
            if os.name=='posix':
                for n in CONTENTS: (stage/n).chmod(0o600)
            verify(stage,id)
            stage.rename(final); journal(root,'backup','verified',id=id); return m
        except BaseException:
            journal(root,'backup','failed',id=id); raise


def recovery_target(admin,name,media,root,base):
    require(re.fullmatch(r'bt_restore_[a-f0-9]{16,32}',name),'isolated_database_name_required')
    require(dbargs(admin)['database']=='postgres','maintenance_database_required')
    require(name!=make_url(os.environ['DATABASE_URL']).database if os.environ.get('DATABASE_URL') else True,'production_target')
    dest=Path(media).absolute(); base=private(base,True); require(dest.parent==base and dest.name==name and dest.resolve()==dest,'isolated_media_required')
    distinct(base,root); distinct(base,Path(os.environ.get('MEDIA_ROOT','data/media')).resolve()); require(not dest.exists(),'media_target_exists'); return dest


async def restore(admin,name,media,root,id,base,confirm=False):
    root=private(root); dest=recovery_target(admin,name,media,root,base); require(ID.fullmatch(id),'invalid_backup_id')
    with exclusive(root):
        m=verify(root/id,id); require(m['migration']==HEAD and m['application']==VERSION,'unsupported_backup_version')
        async with connection(admin) as mgr:
            require(not await mgr.fetchval('SELECT EXISTS(SELECT FROM pg_database WHERE datname=$1)',name),'database_target_exists')
            if not confirm: return dict(action='plan_only',target_database=name,target_media=str(dest),risk='create_new_database_and_directory_only')
            dest.mkdir(mode=0o700); journal(root,'restore','started',id=id,target=name)
            try:
                with tempfile.TemporaryDirectory(dir=dest) as tmp:
                    tmp=Path(tmp); dump=tmp/'db'; archive=tmp/'media'
                    for plain,n in ((dump,PAYLOAD[0]),(archive,PAYLOAD[1])): await asyncio.to_thread(crypt,root/id/n,plain,id+'/'+n,True)
                    await asyncio.to_thread(unpack,archive,m['files'],dest)
                    await mgr.execute(f'CREATE DATABASE "{name}" TEMPLATE template0'); await asyncio.to_thread(tool,admin,'pg_restore','--single-transaction','--exit-on-error','--no-owner','--no-acl','--dbname',name,dump,name=name)
                async with connection(admin,name) as c:
                    rev=await c.fetchval('SELECT version_num FROM alembic_version'); require(rev==HEAD,'migration_mismatch'); records=await counts(c); require(records==m['records'],'record_count_mismatch')
                    inv,scan=await inspect(c,dest); require(scan['ok'] and not scan['issues'] and inv==m['files'],'restored_inventory_mismatch')
                    for p in await c.fetch('SELECT id,api_key_ciphertext FROM ai_providers WHERE api_key_ciphertext IS NOT NULL'):
                        unseal(p['id'],p['api_key_ciphertext'])  # Verify only. Never return decrypted credentials.
                    await c.execute('DELETE FROM admin_sessions')  # Do not replay source logins in a drill.
                result=dict(result='verified',backup=id,database=name,migration=rev,records_before_session_invalidation=records,media=scan)
                (dest/'recovery-report.json').write_text(json.dumps(result),encoding='ascii'); journal(root,'restore','verified',id=id,target=name); return result
            except BaseException as exc:
                code=exc.args[0] if isinstance(exc,Fault) else getattr(exc,'code','restore_failed'); code=code if re.fullmatch('[a-z0-9_]+',str(code)) else 'restore_failed'
                (dest/'recovery-report.json').write_text(json.dumps({'result':'failed','code':code}),encoding='ascii'); journal(root,'restore','failed',id=id,target=name,code=code); raise
