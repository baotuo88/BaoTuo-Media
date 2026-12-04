import asyncio
import hashlib
import html
import re
from collections import Counter
from html.parser import HTMLParser

from sqlalchemy import select

from app.models import PlatformDefinition, PlatformDraft, PlatformRevision, ReviewEvent
from app.services.drafts import required
from app.services.platform_drafts import editable, images
from app.services.platform_export import files, inspect
from app.services.provider_keys import AIError
from app.services.writing_jobs import now

APPROVED=('approved','exported','published')
TRANSITIONS={
    'submit':(('draft','adapted','failed','withdrawn'),'submitted'),
    'start':(('submitted',),'reviewing'),
    'approve':(('submitted','reviewing'),'approved'),
    'reject':(('submitted','reviewing'),'rejected'),
    'revise':(('submitted','reviewing'),'changes_requested'),
    'withdraw':(('submitted','reviewing'),'withdrawn'),
    'return':(('submitted','reviewing','approved','exported'),'draft'),
}


class MarkupCheck(HTMLParser):
    unsafe=False

    def handle_starttag(self,tag,attrs):
        if tag in {'script','style','iframe','object','embed','form','link','meta','svg','math','base'}: self.unsafe=True
        for key,value in attrs:
            if key.startswith('on') or key in {'srcdoc','style'} or re.match(r'(javascript|vbscript|data):',re.sub(r'\s+','',value or ''),re.I): self.unsafe=True


async def quality(db,d,store):
    p=await required(db,PlatformDefinition,d.platform_id); rows=await files(db,d); findings=[]
    def add(level,msg): findings.append({'level':level,'message':msg})
    for text in inspect(d,p,rows,store):
        level='error' if any(s in text for s in ('为空','文件缺失','有效哈希','未关联')) else 'warning'
        add(level,text)
    s=d.source_snapshot
    if not isinstance(s.get('body'),str) or not all(s.get(k) for k in ('title','document_id','version_id','version','captured_at')) or hashlib.sha256(s['body'].encode()).hexdigest()!=s.get('hash'):
        add('error','源文快照不完整或正文哈希不符')
    original=[{**x,'asset_id':str(x['asset_id']),'position':i} for i,x in enumerate(await images(db,d,1))]
    if original!=s.get('images'): add('error','源版本图片快照与初始修订不一致')
    if [i.position for i,_ in rows]!=list(range(len(rows))): add('error','当前图片排序不连续')
    for i,a in rows:
        if not i.sha256: continue
        try: await asyncio.to_thread(store.read,a.storage_path,i.sha256)
        except AIError: add('error',f'图片 {i.position+1} 无法通过文件校验')
    if not (d.summary or '').strip(): add('warning','摘要为空')
    if any(not re.fullmatch(r'#[\w\-]+',h) for h in d.platform_options.get('hashtags',[])): add('warning','话题标签格式异常')
    if d.body.count('```')%2: add('warning','Markdown 代码围栏未闭合')
    markup=MarkupCheck(); text='\n'.join([d.title or '',d.summary or '',d.body,*d.tags,*d.platform_options.get('hashtags',[]),*(i.caption for i,_ in rows)])
    try: markup.feed(text); markup.close()
    except (ValueError,AssertionError): markup.unsafe=True
    if markup.unsafe or re.search(r'\]\(\s*(?:javascript|data|vbscript):',html.unescape(text),re.I): add('error','含不安全的活动标记或链接')
    if await db.scalar(select(PlatformDraft.id).where(PlatformDraft.title==d.title,PlatformDraft.id!=d.id).limit(1)): add('warning','存在相同平台稿标题')
    segments=Counter(x.strip() for x in d.body.splitlines() if len(x.strip())>=12)
    if any(n>1 for n in segments.values()): add('warning','存在重复正文片段')
    add('info','本地规则检查，不代表平台官方审核。'); return findings


async def ensure_safe(db,d,store):
    problems=[r['message'] for r in await quality(db,d,store) if r['level']=='error']
    if problems: raise AIError('quality_blocked','；'.join(problems[:4]),409)


def material(content):
    return [content.get(k) for k in ('title','summary','body','tags')]+[content.get('platform_options',{}).get('hashtags',[])]


async def decide(db,d,b,action,user,store):
    editable(d,b.base_version); states,target=TRANSITIONS[action]
    if d.status not in states: raise AIError('invalid_transition','当前状态不支持此审核操作。',409)
    if action in ('reject','revise') and not b.note.strip(): raise AIError('reason_required','请填写驳回原因或修改意见。',422)
    if action=='submit':
        prev=await db.scalar(select(ReviewEvent).where(ReviewEvent.draft_id==d.id,ReviewEvent.action.in_(['reject','revise'])).order_by(ReviewEvent.created_at.desc()).limit(1))
        if prev:
            old=await required(db,PlatformRevision,(d.id,prev.version)); cur=await required(db,PlatformRevision,(d.id,d.adaptation_version))
            if material(old.content)==material(cur.content) and await images(db,d,prev.version)==await images(db,d):
                raise AIError('revision_unchanged','请先根据意见实质修改稿件。',409)
    if action=='approve': await ensure_safe(db,d,store)
    db.add(ReviewEvent(draft_id=d.id,version=d.adaptation_version,action=action,before=d.status,after=target,actor_id=user.id,actor_name=user.username,note=b.note.strip()))
    d.status=target; d.updated_at=now(); await db.commit()
