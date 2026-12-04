from datetime import datetime

from .diagnostics import events
from .recovery import journal
from .vault import CONTENTS,ID,Fault,exclusive,private,regular,require,verify


def catalog(root):
    rows=[]
    for p in root.iterdir():
        if not ID.fullmatch(p.name): continue
        try:
            m=verify(p,p.name); rows.append({'id':p.name,'time':m['time'],'valid':True})
        except (Fault,ValueError,KeyError,OSError): rows.append({'id':p.name,'valid':False})
    return rows


def policy(rows,limits,proven):
    valid=sorted((r for r in rows if r['valid']),key=lambda r:(r['time'],r['id']),reverse=True)
    keep={r['id'] for r in valid[:1]}; restored=next((r['id'] for r in valid if r['id'] in proven),None)
    if not restored: return []  # Never retire a bundle before proving a surviving replacement.
    keep.add(restored)
    for fmt,limit in zip(('%Y-%m-%d','%G-%V','%Y-%m'),limits,strict=True):
        require(0<=limit<=366,'invalid_retention'); buckets=set()
        for row in valid:
            period=datetime.fromisoformat(row['time']).strftime(fmt)
            if period not in buckets and len(buckets)<limit: buckets.add(period); keep.add(row['id'])
    return [r['id'] for r in valid if r['id'] not in keep]


def retention(root,limits,confirmed=None):
    root=private(root)
    with exclusive(root):
        rows=catalog(root); proven={e['id'] for e in events(root) if e.get('action')=='restore' and e.get('status')=='verified'}
        candidates=policy(rows,limits,proven)
        if confirmed:
            require(confirmed in candidates,'not_a_retention_candidate'); folder=private(root/confirmed)
            require(set(p.name for p in folder.iterdir())==CONTENTS,'unexpected_backup_contents'); journal(root,'prune','started',id=confirmed)
            for n in sorted(CONTENTS): regular(folder/n).unlink()
            folder.rmdir(); journal(root,'prune','deleted',id=confirmed)
        return {'preview':candidates,'deleted':confirmed}
