import asyncio
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select

from app.models import AIRun, BackgroundJob
from app.services.writing_diff import compare_text
from test_providers import studio


@pytest.mark.parametrize('before,after', [
    ('', ''), ('', '新增\n'), ('删除\n', ''), ('原文', '原文'),
    ('甲\n\n乙\n尾段', '甲\n\n丙\n尾段\n'),
    ('空格  \r\n\t下一行\n', '空格\n\t下一行'),
    ('重复\n'*500, '重复\n'*499+'新末行\n'),
    ('相同\n'*600+'旧\n'+'结尾\n'*600, '相同\n'*600+'新\n'+'结尾\n'*600),
    ('长'*200000, '短'*200000),
    ('<script>alert(1)</script>\n😀\n', '<img src=x onerror=alert(1)>\n😀\n'),
])
def test_lossless_comparison(before, after):
    blocks = compare_text(before, after)['blocks']
    assert ''.join(b['before'] for b in blocks) == before
    assert ''.join(b['after'] for b in blocks) == after
    assert all(b['before'] == b['after'] for b in blocks if b['kind'] == 'equal')
    assert len({b['id'] for b in blocks}) == len(blocks)


def test_large_document_uses_exact_coarse_comparison():
    before, after = '段落\n'*2000+'旧结尾', '段落\n'*2000+'新结尾'
    data = compare_text(before, after)
    assert data['detailed'] is False
    assert len(data['blocks']) == 2
    assert data['blocks'][1]['before_line'] == 2001
    assert data['blocks'][1]['before'] == '旧结尾'


async def test_version_compare_and_concurrent_merge(studio):
    c, state = studio
    def forbidden(req):
        raise AssertionError('Comparing manually written documents must not call AI')
    state.ai.transport = httpx.MockTransport(forbidden)
    d = (await c.post('writing/documents', json={'title': '手写文章'})).json()['data']
    path = 'writing/documents/'+d['id']
    before = {'title': '原始标题', 'body_markdown': '开头\n旧段落\n分隔\n原结尾', 'summary': '原摘要', 'tags': ['原标签'], 'status': 'draft'}
    assert (await c.put(path, json={'base_version': 1, **before})).status_code == 200
    after = {**before, 'title': '新标题', 'body_markdown': '开头\n新段落\n分隔\n新结尾', 'summary': '新摘要', 'status': 'review'}
    assert (await c.put(path, json={'base_version': 2, **after})).status_code == 200
    result = await c.get(path+'/versions/2/compare?against=3')
    assert result.status_code == 200, result.text
    data = result.json()['data']
    assert data['before']['title'] == before['title'] and data['after']['status'] == 'review'
    assert len(data['blocks']) == 4
    merged = ''.join(b['before'] if b['id'] == 1 else b['after'] for b in data['blocks'])
    assert merged == '开头\n旧段落\n分隔\n新结尾'
    # Two tabs using the same compared version: only one may create a revision.
    requests = [{'base_version': 3, **after, 'body_markdown': merged}, {'base_version': 3, **after, 'body_markdown': '另一个页面的新正文'}]
    answers = await asyncio.gather(*(c.put(path, json=body) for body in requests))
    assert sorted(r.status_code for r in answers) == [200, 409]
    assert (await c.get(path+'/versions/2/compare?against=3')).json()['data'] == data
    assert (await c.get(path)).json()['data']['current_version'] == 4
    assert len((await c.get(path+'/versions')).json()['data']) == 4
    async with state.db.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(AIRun)) == 0
        assert await db.scalar(select(func.count()).select_from(BackgroundJob)) == 0
    # Read-only comparison needs no CSRF, but always needs an authenticated session.
    c.headers.pop('X-CSRF-Token')
    assert (await c.get(path+'/versions/2/compare?against=3')).status_code == 200
    assert (await c.put(path, json={'base_version': 4, **after})).status_code == 403
    c.cookies.clear()
    assert (await c.get(path+'/versions/2/compare?against=3')).status_code == 401


async def test_comparison_missing_versions_are_not_substituted(studio):
    c, _ = studio
    d = (await c.post('writing/documents', json={'title': '空文章'})).json()['data']
    path = 'writing/documents/'+d['id']+'/versions/'
    same = await c.get(path+'1/compare?against=1')
    assert same.status_code == 200 and same.json()['data']['blocks'] == []
    for suffix in ('999/compare?against=1', '1/compare?against=999'):
        assert (await c.get(path+suffix)).status_code == 404
    assert (await c.get(path+'1/compare?against=0')).status_code == 422
    assert (await c.get('writing/documents/'+str(uuid4())+'/versions/1/compare?against=1')).status_code == 404
