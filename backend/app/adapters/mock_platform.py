"""Pure local editorial adapter. No HTTP client, provider credentials or model fallback."""
import re
from typing import Protocol

from app.schemas.platform import Rules

ARTICLE_IMAGE = re.compile(r'!\[[^\]\n]*\]\(/api/v1/images/assets/[a-fA-F0-9-]+/file\)')


class PlatformAdapter(Protocol):
    async def adapt_document(self, source_snapshot: dict, target_platform: dict, adaptation_options: dict) -> dict: ...


class MockPlatformAdapter:
    async def adapt_document(self, source_snapshot, target_platform, adaptation_options):
        s,p,o=source_snapshot,target_platform,adaptation_options
        r=Rules.model_validate({k:v for k,v in p['rules'].items() if k in Rules.model_fields})
        key=p['key']; text=ARTICLE_IMAGE.sub('',s['body']).strip()
        paragraphs=[part.strip() for part in re.split(r'\n\s*\n',text) if part.strip()] or [s['title']]
        summary=' '.join(paragraphs)[:r.summary]
        if o['length']=='short':
            paragraphs=[summary[:min(240,r.body)],paragraphs[-1][:80]] if len(paragraphs)>1 else [summary]
        elif o['length']=='expanded':
            paragraphs=[f'{a}\n\n延伸思考：围绕「{a[:36]}」，哪些细节还需要补充例证？' for a in paragraphs]
        if key in ('toutiao','linkedin','zhihu') and len(paragraphs)>1: paragraphs=[paragraphs[-1],*paragraphs[:-1]]
        def section(i,t):
            if key=='x': return f'{i+2}/ {t}'
            if key=='douyin': return f'画面 {i+1:02} ｜ {t}'
            if key=='xiaohongshu': return f'笔记 {i+1} · {t}'
            if key=='linkedin': return f'Insight {i+1}: {t}'
            if key=='weibo': return f'【{i+1}】{t}'
            if key=='facebook': return f'• {t}'
            return f'## {r.layout} {i+1}\n\n{t}'
        tags=list(dict.fromkeys([*s.get('tags',[]),r.voice,s['title'][:24]]))[:r.tags]
        intro=f'{r.opening}｜{s["title"]}' if o['tone']=='自然' else f'{r.opening}（{o["tone"]}）｜{s["title"]}'
        body='\n\n'.join([intro,*(section(i,t) for i,t in enumerate(paragraphs)),f'{r.closing}：{summary[:60]}'])
        return {'title':f'{r.voice}｜{s["title"]}'[:500], 'body':body[:200000], 'summary':summary,'tags':tags,
                'platform_options':{'mock':True,'hashtags':['#'+t.replace(' ','') for t in tags], 'seo':summary[:160],
                'layout':r.layout,'tone':o['tone'],'source_summary':summary,'cover_suggestion':r.cover,
                'image_suggestion':'封面在前，正文配图按段落顺序；请人工核对。'}}
