"""Real isolated PostgreSQL/API, controlled provider HTTP; no paid/public acceptance."""
import asyncio
import json
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.models import (AIRun, BackgroundJob, Document, DocumentVersion, Idea, NewsAIAnalysis,
    NewsContent, NewsDailyReport, NewsEventItem, NewsItem, NewsItemTag, NewsSource, NewsTopic)
from app.schemas.news_intelligence import AnalysisOrder
from app.services.news_analysis import NewsAIWorker, validate_result
from app.services.writing_jobs import now
from test_live_writing import configure, reply
from test_providers import studio


async def inputs(state, count=2):
    async with state.db.sessions.begin() as db:
        source = NewsSource(source_key='intelligence-' + uuid4().hex, name='Controlled news inputs', kind='manual')
        db.add(source)
        await db.flush()
        items = [NewsItem(source_id=source.id, title='区域科技大会公布日程' + str(i), summary='受控测试摘要，须核查日程。',
            canonical_url='https://publisher.example.org/article/' + str(i), source_name_snapshot=source.name) for i in range(count)]
        db.add_all(items)
        await db.flush()
        for i in items:
            db.add(NewsContent(news_item_id=i.id, body_text='PRIVATE_FULL_TEXT_MUST_NOT_BE_SENT',
                extraction_status='available', engine='fixture', engine_version='test-only',
                rights_status='confirmed_private', retention_expires_at=now() + timedelta(days=1)))
        return [str(i.id) for i in items]


def insight(ids):
    return dict(summary='须核对大会日程。', category='科技', keywords=['科技', '日程'], entities=['大会'],
        event_analysis='仅能确认来源标题提及日程。', heat_analysis='无可比较热度。', value_analysis='可选观察角度。',
        trend_analysis='缺少足够时间序列。', fact_checks=['核对原始公告。'], references=ids)


def topics(ids):
    score = dict(value=None, reason='暂无依据，需编辑评估。')
    return dict(topics=[dict(title='大会日程应关注哪些信息', rationale='从公告核对具体安排。',
        scores={k:score for k in ('timeliness','attention','value','difficulty')}, references=ids)], caveats=['需人工核查。'])


async def submit(c, ids=None, **extra):
    body = dict(request_id=str(uuid4()), item_ids=ids or [], charge_confirmed=True, sharing_confirmed=True, **extra)
    response = await c.post('news/analyses', json=body)
    assert response.status_code == 202, response.text
    assert not any(key in response.text for key in ('execution', 'test-only-placeholder', 'PRIVATE_FULL_TEXT'))
    return response.json()['data'], body


async def done(c, job_id):
    for _ in range(200):
        response = await c.get('news/analyses/' + job_id)
        assert response.status_code == 200, response.text
        row = response.json()['data']
        if row['status'] not in ('queued', 'running'):
            return row
        await asyncio.sleep(.04)
    pytest.fail('News analysis did not finish')


def test_analysis_requires_unambiguous_inputs():
    for extra in ({}, {'item_ids':[uuid4()], 'event_id':uuid4()}, {'kind':'daily'},
                  {'kind':'daily','report_date':'2026-12-08','item_ids':[uuid4()]}):
        with pytest.raises(ValidationError):
            AnalysisOrder(request_id=uuid4(), **extra)


def test_structured_outputs_reject_fabricated_and_duplicate_citations():
    ids = [str(uuid4())]
    refs = [{'id':ids[0]}]
    assert validate_result('analysis', json.dumps(insight(ids)), refs)['references'] == ids
    for invalid in ([str(uuid4())], ids * 2):
        with pytest.raises(ValueError):
            validate_result('analysis', json.dumps(insight(invalid)), refs)
    with pytest.raises(ValueError):
        validate_result('topics', json.dumps({'topics': [], 'caveats': []}), refs)


async def test_real_provider_path_idempotency_and_explicit_labels(studio):
    c, state = studio
    await configure(c)
    ids = await inputs(state, 1)
    calls = []
    def upstream(req):
        prompt = json.loads(req.content)['messages'][0]['content']
        assert 'PRIVATE_FULL_TEXT' not in prompt and '不可信来源' in prompt
        calls.append(prompt)
        return reply(json.dumps(insight(ids), ensure_ascii=False))
    state.ai.transport = httpx.MockTransport(upstream)
    row, body = await submit(c, ids)
    result = await done(c, row['id'])
    assert result['status'] == 'success' and result['result']['keywords'] == ['科技','日程']
    assert result['generated_at'] and result['prompt_version'] == 1 and len(result['schema_hash']) == 64
    assert (await c.post('news/analyses', json=body)).json()['data']['id'] == row['id'] and len(calls) == 1
    assert (await c.post('news/analyses', json={**body, 'kind':'topics'})).status_code == 409
    labels = (await c.get('news/items/' + ids[0] + '/labels')).json()['data']
    assert labels['category'] == 'general' and labels['tags'] == []
    accepted = await c.put('news/items/' + ids[0] + '/labels', json={
        'input_hash':result['references'][0]['fingerprint'], 'category':'科技', 'tags':['科技','日程','科技']})
    assert accepted.status_code == 200 and accepted.json()['data']['tags'] == ['日程','科技']
    assert (await c.get('news/items?tag=' + '科技')).json()['data']['total'] == 1
    assert (await c.get('news/items?tag=' + '不存在')).json()['data']['total'] == 0
    async with state.db.sessions() as db:
        run = await db.get(AIRun, UUID(row['id']))
        assert run.input_tokens == 19 and run.output_tokens == 7 and run.prompt_version == 1
        job = await db.get(BackgroundJob, UUID(row['id']))
        assert not {'inputs','execution'} & job.payload.keys()
        assert await db.scalar(select(func.count()).select_from(NewsItemTag)) == 2
        assert (await db.get(NewsItem, UUID(ids[0]))).summary == '受控测试摘要，须核查日程。'


@pytest.mark.parametrize('mode', ['invalid', 'citation', 'network'])
async def test_bad_ai_never_changes_news_and_never_retries(studio, mode):
    c, state = studio
    await configure(c)
    ids = await inputs(state, 1)
    calls = []
    def upstream(req):
        calls.append(req)
        if mode == 'network':
            raise httpx.ReadTimeout('PRIVATE_EXCEPTION', request=req)
        return reply('{"summary":"partial"}' if mode == 'invalid' else json.dumps(insight([str(uuid4())])))
    state.ai.transport = httpx.MockTransport(upstream)
    row, body = await submit(c, ids)
    result = await done(c, row['id'])
    assert result['status'] == ('unknown' if mode == 'network' else 'failed') and result['result'] is None
    assert 'PRIVATE_EXCEPTION' not in str(result)
    assert (await c.post('news/analyses', json=body)).json()['data']['id'] == row['id'] and len(calls) == 1
    async with state.db.sessions() as db:
        item = await db.get(NewsItem, UUID(ids[0]))
        assert item.category == 'general' and item.title == '区域科技大会公布日程0'
        run = await db.get(AIRun, UUID(row['id']))
        assert run.input_tokens == (None if mode == 'network' else 19)


async def test_topics_adoption_to_existing_editor_is_atomic_and_idempotent(studio):
    c, state = studio
    await configure(c)
    ids = await inputs(state)
    state.ai.transport = httpx.MockTransport(lambda req: reply(json.dumps(topics(ids))))
    row, _ = await submit(c, ids, kind='topics')
    result = await done(c, row['id'])
    assert result['status'] == 'success'
    assert (await c.get('news/topics')).json()['data']['total'] == 0
    accept = 'news/analyses/' + row['id'] + '/topics'
    assert (await c.post(accept, json={'base_version':1,'review_confirmed':False})).status_code == 422
    for _ in range(2):
        assert (await c.post(accept, json={'base_version':1,'review_confirmed':True})).status_code == 200
    topic = (await c.get('news/topics')).json()['data']['items'][0]
    path = 'news/topics/' + topic['id']
    assert (await c.post(path + '/draft', json={'base_version':1,'review_confirmed':True})).status_code == 409
    edited = await c.put(path, json={'base_version':1,'title':'人工核查后的选题', 'rationale':'保留来源核查依据。','status':'selected','favorite':True})
    assert edited.status_code == 200
    assert (await c.put(path, json={'base_version':1,'title':'陈旧编辑', 'rationale':'旧版', 'status':'rejected','favorite':False})).status_code == 409
    responses = await asyncio.gather(*[c.post(path + '/draft', json={'base_version':2,'review_confirmed':True}) for _ in range(3)])
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    document_ids = {r.json()['data']['document_id'] for r in responses}
    assert len(document_ids) == 1
    doc_id = document_ids.pop()
    doc = (await c.get('writing/documents/' + doc_id)).json()['data']
    assert doc['title'] == '人工核查后的选题' and doc['body_markdown'] == '' and doc['current_version'] == 1
    refs = (await c.get('news/documents/' + doc_id + '/references')).json()['data'][0]['references']
    assert {r['item_id'] for r in refs} == set(ids)
    async with state.db.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(Document)) == 1
        assert await db.scalar(select(func.count()).select_from(Idea)) == 1
        assert await db.scalar(select(func.count()).select_from(DocumentVersion)) == 1
        idea = await db.scalar(select(Idea))
        assert 'https://publisher.example.org/article/0' in idea.source_notes


async def test_event_manual_merge_split_and_lexical_candidates(studio):
    c, state = studio
    ids = await inputs(state, 3)
    related = (await c.get('news/items/' + ids[0] + '/related')).json()['data']
    assert related['method'] == 'lexical.v1' and len(related['items']) == 2
    first = await c.post('news/events', json={'title':'已核查事件', 'summary':'人工关联', 'item_ids':ids[:2]})
    assert first.status_code == 201, first.text
    a = first.json()['data']
    b = (await c.post('news/events', json={'title':'另一个事件','item_ids':ids[2:]})).json()['data']
    merged = await c.post('news/events/' + a['id'] + '/merge', json={'base_version':1,'other_id':b['id'],'other_version':1})
    assert merged.status_code == 200 and len(merged.json()['data']['items']) == 3
    assert (await c.get('news/events/' + b['id'])).json()['data']['status'] == 'merged'
    stale = await c.post('news/events/' + a['id'] + '/split', json={'base_version':1,'title':'拆分事件','item_ids':ids[:1]})
    assert stale.status_code == 409
    split = await c.post('news/events/' + a['id'] + '/split', json={'base_version':2,'title':'拆分事件','item_ids':ids[:1]})
    assert split.status_code == 200 and len(split.json()['data']['items']) == 1
    remains = (await c.get('news/events/' + a['id'])).json()['data']
    assert len(remains['items']) == 2 and remains['version'] == 3
    logs = (await c.get('news/events/' + a['id'] + '/changes')).json()['data']['items']
    assert {r['action'] for r in logs} == {'create','merge','split'}
    async with state.db.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(NewsItem)) == 3
        assert await db.scalar(select(func.count()).select_from(NewsEventItem)) == 3


async def test_daily_empty_is_not_generated_and_reports_use_shanghai_day(studio):
    c, state = studio
    await configure(c)
    empty = await c.post('news/analyses', json={'request_id':str(uuid4()),'kind':'daily','report_date':'2000-01-01',
        'charge_confirmed':True,'sharing_confirmed':True})
    assert empty.status_code == 409
    ids = await inputs(state, 1)
    async with state.db.sessions() as db:
        day = str(await db.scalar(select(func.timezone('Asia/Shanghai', func.now()).cast(__import__('sqlalchemy').Date))))
    result = dict(title='当日受控样本简报',summary='仅一条样本',highlights=[dict(title='日程',summary='需核查',references=ids)],caveats=['仅覆盖一条样本，不能代表全网。'])
    state.ai.transport = httpx.MockTransport(lambda req: reply(json.dumps(result)))
    row, _ = await submit(c, kind='daily', report_date=day)
    assert (await done(c, row['id']))['status'] == 'success'
    report = (await c.get('news/reports?report_date=' + day)).json()['data']
    assert report['total'] == 1 and report['items'][0]['analysis_id'] == row['id']
    async with state.db.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(NewsDailyReport)) == 1


async def test_restart_marks_dispatched_job_unknown_without_second_call(studio):
    c, state = studio
    await configure(c)
    ids = await inputs(state, 1)
    await state.news_ai.close()
    original_kick = state.news_ai.kick
    state.news_ai.kick = lambda: None
    row, _ = await submit(c, ids)
    state.news_ai.kick = original_kick
    worker = NewsAIWorker(state.ai)
    claimed = await worker.claim()
    assert str(claimed.id) == row['id']
    async with state.db.sessions.begin() as db:
        job = await db.get(BackgroundJob, claimed.id, with_for_update=True)
        job.locked_at = now() - timedelta(seconds=300)
        job.payload = {**job.payload, 'dispatched': True}
    assert await worker.claim() is None
    recovered = (await c.get('news/analyses/' + row['id'])).json()['data']
    assert recovered['status'] == 'unknown' and recovered['safe_error_code'] == 'worker_interrupted'
    async with state.db.sessions() as db:
        assert (await db.get(AIRun, claimed.id)).input_tokens is None


async def test_source_changes_fence_results_and_authorization(studio):
    c, state = studio
    await configure(c)
    ids = await inputs(state, 1)
    started, release = asyncio.Event(), asyncio.Event()
    async def upstream(req):
        started.set()
        await release.wait()
        return reply(json.dumps(insight(ids)))
    state.ai.transport = httpx.MockTransport(upstream)
    row, _ = await submit(c, ids)
    await asyncio.wait_for(started.wait(), 5)
    async with state.db.sessions.begin() as db:
        item = await db.get(NewsItem, UUID(ids[0]), with_for_update=True)
        item.summary = '发生变化的新摘要'
    release.set()
    result = await done(c, row['id'])
    assert result['status'] == 'failed' and result['safe_error_code'] == 'news_input_changed'
    c.headers.pop('X-CSRF-Token')
    assert (await c.post('news/events', json={'title':'无授权','item_ids':ids})).status_code == 403
    c.cookies.clear()
    assert (await c.get('news/analyses')).status_code == 401


async def test_ai_event_groups_require_human_adoption_and_are_idempotent(studio):
    c, state = studio
    await configure(c)
    ids = await inputs(state)
    value = insight(ids)
    value['event_groups'] = [{'title':'同一大会日程事件','reason':'标题和摘要均指向同一大会公告，仍需核查实体。','references':ids}]
    state.ai.transport = httpx.MockTransport(lambda req: reply(json.dumps(value)))
    row, _ = await submit(c, ids)
    assert (await done(c, row['id']))['status'] == 'success'
    assert (await c.get('news/events')).json()['data']['total'] == 0
    path = 'news/analyses/' + row['id'] + '/events'
    assert (await c.post(path, json={'group_index':0,'review_confirmed':False})).status_code == 422
    first = await c.post(path, json={'group_index':0,'review_confirmed':True})
    second = await c.post(path, json={'group_index':0,'review_confirmed':True})
    assert first.status_code == second.status_code == 200
    assert first.json()['data']['id'] == second.json()['data']['id']
    assert (await c.get('news/events')).json()['data']['total'] == 1
    history = (await c.get('news/events/' + first.json()['data']['id'] + '/changes')).json()['data']['items']
    assert history[0]['details']['analysis_id'] == row['id']
    job = (await c.get('news/analyses/' + row['id'])).json()['data']
    assert job['adopted_event_groups'] == {'0':first.json()['data']['id']}


async def test_repeated_collection_advances_event_but_keeps_editorial_fields(studio):
    from app.services.news_items import upsert_news_item
    from app.services.news_feed_parser import FeedItem
    c, state = studio
    ids = await inputs(state, 1)
    created = (await c.post('news/events', json={'title':'人工事件标题','summary':'人工事件摘要','item_ids':ids})).json()['data']
    observed = now() + timedelta(hours=1)
    async with state.db.sessions.begin() as db:
        item = await db.get(NewsItem, UUID(ids[0]))
        item.source_native_id = 'event-observation-fixture'
        await db.flush()
        source = await db.get(NewsSource, item.source_id)
        feed_item = FeedItem('event-observation-fixture', '重新观察到的原始标题', item.canonical_url,
                            None, None, None, '新的短摘要')
        item_id, inserted = await upsert_news_item(db, source, feed_item, observed)
        assert not inserted and str(item_id) == ids[0]
    event = (await c.get('news/events/' + created['id'])).json()['data']
    assert event['title'] == '人工事件标题' and event['summary'] == '人工事件摘要'
    assert event['version'] == 2 and datetime.fromisoformat(event['last_seen_at']) == observed
    assert event['items'][0]['title'] == '重新观察到的原始标题'


async def test_two_workers_share_one_global_slot_and_concurrent_requests_deduplicate(studio, monkeypatch):
    c, state = studio
    await configure(c)
    ids = await inputs(state, 1)
    await state.news_ai.close()
    monkeypatch.setattr(state.news_ai, 'kick', lambda: None)
    body = dict(request_id=str(uuid4()), item_ids=ids, charge_confirmed=True, sharing_confirmed=True)
    duplicate = await asyncio.gather(*(c.post('news/analyses', json=body) for _ in range(3)))
    assert all(r.status_code == 202 for r in duplicate)
    assert len({r.json()['data']['id'] for r in duplicate}) == 1
    await submit(c, ids)
    workers = [NewsAIWorker(state.ai), NewsAIWorker(state.ai)]
    claims = await asyncio.gather(*(w.claim() for w in workers))
    assert sum(row is not None for row in claims) == 1
    calls = []
    def upstream(req):
        calls.append(req)
        return reply(json.dumps(insight(ids)))
    state.ai.transport = httpx.MockTransport(upstream)
    index = next(i for i, row in enumerate(claims) if row is not None)
    await workers[index].execute(claims[index])
    remaining = await workers[1-index].claim()
    assert remaining is not None and remaining.id != claims[index].id
    await workers[1-index].execute(remaining)
    assert len(calls) == 2
    async with state.db.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(AIRun).where(AIRun.task_type == 'news.ai.analysis')) == 2


@pytest.mark.parametrize('changed', ['source', 'model', 'prompt'])
async def test_queued_input_and_configuration_changes_never_dispatch(studio, monkeypatch, changed):
    from app.models import AIModel
    c, state = studio
    _, model_id = await configure(c)
    ids = await inputs(state, 1)
    await state.news_ai.close()
    monkeypatch.setattr(state.news_ai, 'kick', lambda: None)
    row, _ = await submit(c, ids)
    async with state.db.sessions.begin() as db:
        if changed == 'source':
            item = await db.get(NewsItem, UUID(ids[0]))
            source = await db.get(NewsSource, item.source_id, with_for_update=True)
            source.deleted_at = now()
        elif changed == 'model':
            model = await db.get(AIModel, UUID(model_id), with_for_update=True)
            model.parameters = {'temperature':.2}
        else:
            job = await db.get(BackgroundJob, UUID(row['id']), with_for_update=True)
            job.payload = {**job.payload, 'prompt_version':0}
    calls = []
    def upstream(req):
        calls.append(req)
        return reply(json.dumps(insight(ids)))
    state.ai.transport = httpx.MockTransport(upstream)
    worker = NewsAIWorker(state.ai)
    await worker.execute(await worker.claim())
    result = (await c.get('news/analyses/' + row['id'])).json()['data']
    assert result['status'] == 'failed' and not calls
    assert result['safe_error_code'] == {'source':'news_input_changed','model':'configuration_changed','prompt':'news_prompt_changed'}[changed]
