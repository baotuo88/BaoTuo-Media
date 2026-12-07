import json
import os
import shutil
from pathlib import Path

from .audit import VERSION


def events(root):
    f=root/'audit.jsonl'
    if f.resolve()!=f or not f.is_file(): return
    with f.open('rb') as stream:
        for line in stream:
            try: yield json.loads(line)
            except (ValueError,UnicodeError): continue


def summary(store,root):
    latest={}
    for e in events(root):
        if isinstance(e,dict) and e.get('action') in ('backup','inspect','restore') and e.get('status') in ('started','failed','verified','issues'):
            latest[e['action']]={'status':e['status'],'time':str(e.get('time',''))[:32]}
    exists=store.root.is_dir(); return {'version':VERSION,'creative_executor':'provider_only','media_available':exists,
        'media_bytes':sum(store.inventory().values()),'quota_bytes':store.quota,'free_bytes':shutil.disk_usage(store.root).free if exists else None,
        'last_backup':latest.get('backup'),'last_inspection':latest.get('inspect'),'last_restore':latest.get('restore')}
