"""Deterministic editorial fixtures, never performs I/O or claims model quality."""
import asyncio
from hashlib import sha256

from app.adapters.openai_compatible import Output


class MockWriter:
    async def generate(self, task, prompt, brief, source, model):
        await asyncio.sleep(.1)
        topic = brief['theme'] or source[:50]
        marker = sha256((model+'\n'+prompt).encode()).hexdigest()[:8]
        if task in ('ideas','titles'):
            import json
            result = json.dumps([{'title':f'{topic[:200]}：角度 {i+1}',
                'summary':f'Mock 编辑建议 {i+1}，结合{brief["audience"] or "目标读者"}补充案例。'
                         + (' 模拟评分 3/5，仅供编辑判断。' if task=='titles' else '')}
                for i in range(brief['count'])], ensure_ascii=False)
        elif task in ('plan','outline'):
            result = f'## {topic}\n\n1. 受众与角度：{brief["audience"] or "一般读者"}\n2. 核心问题与素材\n3. 分段论述与结语'
        else:
            result = f'## {topic[:100]}\n\nMock · {task} · {marker}\n\n{source[:500] or topic}'
        return Output(result)
