import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from app.services.image_store import LocalImages
from app.services.provider_keys import AIError
from .audit import inspect
from .diagnostics import summary
from .recovery import backup,connection,journal,restore,snapshot
from .retention import catalog,retention
from .vault import Fault,ID,exclusive,private,require,verify


async def run(args):
    root=Path(os.environ.get('BACKUP_ROOT','data/backups')).absolute(); media=LocalImages().root; cmd=args.command
    if cmd=='backup': return await backup(os.environ['DATABASE_URL'],media,root,args.id)
    if cmd in ('verify','manifest'):
        require(ID.fullmatch(args.id),'invalid_backup_id'); root=private(root)
        with exclusive(root): m=verify(root/args.id,args.id)
        return m if cmd=='manifest' else {'id':args.id,'status':'verified','files':m['file_count']}
    if cmd=='list':
        root=private(root)
        with exclusive(root): return catalog(root)
    if cmd=='restore':
        print(json.dumps({'target_database':args.database,'target_media':str(args.media.absolute()),'create_only':True,'confirmed':args.confirm}),file=sys.stderr)
        return await restore(os.environ['BT_RESTORE_ADMIN_URL'],args.database,args.media,root,args.id,os.environ['BT_RESTORE_ROOT'],args.confirm)
    if cmd=='retention':
        from app.core.config import Settings
        from app.db.session import Database
        from app.services.system_settings import preferences
        database = Database(Settings.from_env())
        try:
            async with database.sessions() as db:
                policy = await preferences(db)
        finally:
            await database.engine.dispose()
        return retention(root,[policy.keep_daily,policy.keep_weekly,policy.keep_monthly],args.delete)
    if cmd=='inspect':
        root=private(root,True)
        async with snapshot(os.environ['DATABASE_URL']) as c: _,report=await inspect(c,media)
        journal(root,'inspect','verified' if report['ok'] and not report['issues'] else 'issues'); return report
    async with connection(os.environ['DATABASE_URL']) as c:
        return {**summary(LocalImages(),root),'postgres':'up','migration':await c.fetchval('SELECT version_num FROM alembic_version'),
                'jobs':[dict(x) for x in await c.fetch("SELECT status,count(*) FROM background_jobs GROUP BY status")]}


def main():
    os.umask(0o077); parser=argparse.ArgumentParser(); cmds=parser.add_subparsers(dest='command',required=True)
    for name in ('list','inspect','diagnose'): cmds.add_parser(name)
    cmds.add_parser('backup').add_argument('--id')
    for name in ('verify','manifest'): cmds.add_parser(name).add_argument('id')
    r=cmds.add_parser('restore'); r.add_argument('id'); r.add_argument('--database',required=True); r.add_argument('--media',type=Path,required=True); r.add_argument('--confirm',action='store_true')
    cmds.add_parser('retention').add_argument('--delete',metavar='EXACT_PREVIEWED_ID')
    try:
        result=asyncio.run(run(parser.parse_args())); print(json.dumps(result,ensure_ascii=True)); return 2 if isinstance(result,dict) and result.get('ok') is False else 0
    except Exception as e:
        error=e.code if isinstance(e,AIError) else str(e) if isinstance(e,Fault) else type(e).__name__
        print(json.dumps({'status':'failed','code':error}),file=sys.stderr); return 1


if __name__=='__main__': sys.exit(main())
