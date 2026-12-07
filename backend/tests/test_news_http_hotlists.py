"""Own normalized protocol: unit + real PostgreSQL, explicitly mocked HTTP.

No test in this file establishes public platform availability or authorization.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from app.models import NewsCrawlLog, NewsCrawlTask, NewsHotSnapshot, NewsItem, NewsSource
from app.schemas.news import NewsSourceCreate, NewsSourcePatch
from app.services.news_hotlist_jobs import LEASE_SECONDS, retry_hotlist_task
from app.services.news_hotlists import HotListAdapterRegistry
from app.services.news_http_hotlists import (
    CONTRACT, HTTPHotlistAdapter, decode_hotlist, endpoint_adapter_key, platform_catalog,
)
from app.services.news_sources import create_source, update_source, validate_hotlist_api_url
from app.services.news_verification import verify_source_with_log
from app.services.provider_keys import AIError
from test_news import BASE, news_studio
from test_news_worker import MockFetcher, enqueue, news_queue

ENDPOINT = 'https://hotlists.example.org/weibo'


def payload(**changes):
    data = dict(schema_version=CONTRACT, platform_key='weibo', items=[dict(
        list_key='daily', rank=1, title='Controlled protocol test',
        url='https://publisher.example.org/story/1', heat_value='123.456', heat_unit='views',
    )])
    data.update(changes)
    return data


def encoded(**changes):
    return json.dumps(payload(**changes)).encode()


async def configured_source(db, **changes):
    fields = dict(name='Mock HTTP contract source', kind='hotlist', platform_key='weibo',
        hotlist_api_url=ENDPOINT, terms_url='https://publisher.example.org/terms', terms_reviewed=True)
    fields.update(changes)
    async with db.sessions() as session:
        return (await create_source(session, NewsSourceCreate(**fields), HotListAdapterRegistry())).id


def test_decode_keeps_decimal_precision_and_endpoint_identity():
    item, = decode_hotlist(encoded(), 'weibo')
    assert item.heat_value == Decimal('123.456')
    assert item.rank == 1 and item.list_key == 'daily'
    assert endpoint_adapter_key(ENDPOINT) != endpoint_adapter_key(ENDPOINT + '?v=2')
    assert len(endpoint_adapter_key(ENDPOINT)) <= 100


@pytest.mark.parametrize('body', [
    b'', b'not-json', b'[]', b'{}', b'\xff', b'x' * (2 * 1024 * 1024 + 1),
    encoded(schema_version='daily-hot-api'), encoded(platform_key='douyin'), encoded(items=[]),
    encoded().replace(b'"rank": 1', b'"rank": 1, "rank": 2'),
    encoded(items=payload()['items'] * 2),
    *(encoded(items=[{**payload()['items'][0], **change}]) for change in (
        {'rank': True}, {'rank': '1'}, {'rank': 0}, {'rank': 100001},
        {'title': ' '}, {'url': 'http://127.0.0.1/admin'},
        {'url': 'javascript:alert(1)'}, {'url': None},
        {'heat_value': '-1'}, {'heat_value': 'NaN'}, {'heat_value': 'Infinity'},
        {'heat_value': '0.0000001'}, {'heat_value': '1000000000000000000'},
        {'heat_value': True}, {'extra': 'not permitted'},
    )),
])
def test_decode_rejects_malformed_or_ambiguous_contract(body):
    with pytest.raises(AIError) as error:
        decode_hotlist(body, 'weibo')
    assert error.value.code == 'hotlist_payload_invalid'
    assert 'not permitted' not in error.value.message


@pytest.mark.parametrize('url', [
    'http://hotlists.example.org/weibo', 'https://localhost/a',
    'https://169.254.169.254/latest/meta-data', 'https://hotlists.example.org:8443/a',
    'https://user:password@hotlists.example.org/a', 'https://hotlists.example.org/a?api_key=x',
])
def test_http_config_rejects_unsafe_urls(url):
    with pytest.raises(AIError):
        validate_hotlist_api_url('hotlist', url)


async def test_redirect_is_not_silently_accepted_as_verification():
    class Redirected:
        async def fetch(self, url):
            return SimpleNamespace(status_code=200, body=encoded(), final_url=url + '/moved')
    with pytest.raises(AIError) as error:
        await HTTPHotlistAdapter(ENDPOINT, 'weibo').collect(Redirected())
    assert error.value.code == 'hotlist_endpoint_redirected'


async def test_http_verification_enable_collect_and_restart_evidence(news_queue):
    db, worker = news_queue
    worker.fetcher = MockFetcher(body=encoded())
    source_id = await configured_source(db)
    assert not worker.fetcher.calls
    async with db.sessions() as session:
        source = await verify_source_with_log(session, source_id, worker.fetcher)
        assert source.verification_status == 'verified' and not source.enabled
        assert source.adapter_key == endpoint_adapter_key(ENDPOINT)
        assert await session.scalar(select(func.count()).select_from(NewsItem)) == 0
        assert await session.scalar(select(func.count()).select_from(NewsHotSnapshot)) == 0
        task = await session.scalar(select(NewsCrawlTask))
        assert task.status == 'succeeded' and task.trigger == 'system' and task.items_seen == 0
        # A fresh runtime registry uses persisted evidence, without another fetch.
        catalog = await platform_catalog(session, HotListAdapterRegistry())
        row = next(row for row in catalog if row['platform_key'] == 'weibo')
        assert row['integration_status'] == 'integrated' and not row['available']
        await update_source(session, source_id, NewsSourcePatch(enabled=True))
    for _ in range(2):
        await enqueue(db, worker, source_id)
        claim, _ = await worker.claim()
        assert claim is not None
        await worker.execute(claim)
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(NewsItem)) == 1
        snapshots = list(await session.scalars(select(NewsHotSnapshot)))
        assert len(snapshots) == 2 and snapshots[0].news_item_id == snapshots[1].news_item_id
        row = next(row for row in await platform_catalog(session, HotListAdapterRegistry())
                   if row['platform_key'] == 'weibo')
        assert row['available'] is True
        await update_source(session, source_id, NewsSourcePatch(hotlist_api_url=ENDPOINT + '?v=2'))
        source = await session.get(NewsSource, source_id)
        assert not source.enabled and source.verification_status == 'unverified'
        assert source.terms_reviewed_at is None and source.adapter_key is None
        row = next(row for row in await platform_catalog(session, HotListAdapterRegistry())
                   if row['platform_key'] == 'weibo')
        assert row['integration_status'] == 'not_integrated'
    assert len(worker.fetcher.calls) == 3


async def test_failure_logs_safe_reason_and_revokes_old_evidence(news_queue):
    db, worker = news_queue
    source_id = await configured_source(db)
    worker.fetcher = MockFetcher(body=encoded())
    async with db.sessions() as session:
        await verify_source_with_log(session, source_id, worker.fetcher)
        await update_source(session, source_id, NewsSourcePatch(enabled=True))
    worker.fetcher = MockFetcher(status=503, body=b'SECRET_UPSTREAM_BODY')
    async with db.sessions() as session:
        with pytest.raises(AIError) as error:
            await verify_source_with_log(session, source_id, worker.fetcher)
        assert error.value.code == 'news_hotlist_http_status'
    async with db.sessions() as session:
        source = await session.get(NewsSource, source_id)
        assert not source.enabled and source.verification_status == 'unverified'
        assert source.safe_error_code == 'news_hotlist_http_status'
        logs = list(await session.scalars(select(NewsCrawlLog)))
        assert any(log.level == 'error' and log.phase == 'verification' for log in logs)
        assert all('SECRET' not in (log.safe_message or '') for log in logs)
        assert await session.scalar(select(func.count()).select_from(NewsItem)) == 0


async def test_changed_configuration_cannot_receive_old_verification(news_queue):
    db, worker = news_queue
    source_id = await configured_source(db)
    entered, release = asyncio.Event(), asyncio.Event()

    class Blocking(MockFetcher):
        async def fetch(self, url):
            entered.set()
            await release.wait()
            return await super().fetch(url)

    async def verify():
        async with db.sessions() as session:
            return await verify_source_with_log(session, source_id, Blocking(body=encoded()))

    pending = asyncio.create_task(verify())
    try:
        await asyncio.wait_for(entered.wait(), 5)
        async with db.sessions() as session:
            with pytest.raises(AIError) as busy:
                await verify_source_with_log(session, source_id, MockFetcher(body=encoded()))
            assert busy.value.code == 'source_busy'
        async with db.sessions() as session:
            await update_source(session, source_id, NewsSourcePatch(hotlist_api_url=ENDPOINT + '?new=1'))
        release.set()
        with pytest.raises(AIError) as changed:
            await pending
        assert changed.value.code == 'source_changed_during_verification'
        async with db.sessions() as session:
            source = await session.get(NewsSource, source_id)
            assert source.verification_status == 'unverified' and source.safe_error_code is None
    finally:
        release.set()
        if not pending.done():
            pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)


async def test_orphan_verification_recovered_without_automatic_ingestion(news_queue):
    db, worker = news_queue
    source_id = await configured_source(db)
    started = datetime.now(timezone.utc) - timedelta(seconds=LEASE_SECONDS + 1)
    async with db.sessions.begin() as session:
        task = NewsCrawlTask(source_id=source_id, trigger='system', status='running',
                             started_at=started, attempt=1)
        session.add(task)
        await session.flush()
        task_id = task.id
    claim, _ = await worker.claim()
    assert claim is None and not worker.fetcher.calls
    async with db.sessions() as session:
        task = await session.get(NewsCrawlTask, task_id)
        assert task.status == 'unknown' and task.safe_error_code == 'worker_interrupted'
        with pytest.raises(AIError) as error:
            await retry_hotlist_task(session, worker, task_id, uuid4())
        assert error.value.code == 'verification_retry_required'
    async with db.sessions() as session:
        source = await verify_source_with_log(session, source_id, MockFetcher(body=encoded()))
        assert source.verification_status == 'verified' and not source.enabled


async def test_late_verifier_cannot_overwrite_recovered_task(news_queue):
    db, worker = news_queue
    source_id = await configured_source(db)

    class Expired(MockFetcher):
        async def fetch(self, url):
            async with db.sessions.begin() as session:
                task = await session.scalar(select(NewsCrawlTask).where(NewsCrawlTask.source_id == source_id))
                task.started_at = datetime.now(timezone.utc) - timedelta(seconds=LEASE_SECONDS + 1)
            await worker.claim()  # Another process recovers the expired request.
            return await super().fetch(url)

    async with db.sessions() as session:
        with pytest.raises(AIError) as error:
            await verify_source_with_log(session, source_id, Expired(body=encoded()))
        assert error.value.code == 'verification_lease_expired'
    async with db.sessions() as session:
        source = await session.get(NewsSource, source_id)
        task = await session.scalar(select(NewsCrawlTask))
        assert source.verification_status == 'unverified' and task.status == 'unknown'


async def test_source_logs_task_detail_and_http_api_access_controls(news_studio):
    client, csrf, db = news_studio
    app = client._transport.app
    await app.state.news_hotlist_worker.close()
    app.state.news_fetcher = MockFetcher(body=b'INVALID_PRIVATE_BODY')
    created = await client.post(BASE + '/sources', headers=csrf, json=dict(
        name='Contract endpoint test', kind='hotlist', platform_key='weibo',
        hotlist_api_url=ENDPOINT, terms_url='https://publisher.example.org/terms', terms_reviewed=True))
    assert created.status_code == 201
    source_id = created.json()['data']['id']
    assert (await client.post(f'{BASE}/sources/{source_id}/verify')).status_code == 403
    failed = await client.post(f'{BASE}/sources/{source_id}/verify', headers=csrf)
    assert failed.status_code == 502 and 'INVALID_PRIVATE_BODY' not in failed.text
    logs = (await client.get(f'{BASE}/sources/{source_id}/logs', params={'level': 'error'})).json()['data']
    assert logs['total'] == 1 and logs['items'][0]['safe_error_code'] == 'hotlist_payload_invalid'
    assert 'INVALID_PRIVATE_BODY' not in str(logs)
    task_id = logs['items'][0]['task_id']
    detail = await client.get(f'{BASE}/tasks/{task_id}')
    assert detail.status_code == 200 and detail.json()['data']['status'] == 'failed'
    page = (await client.get(f'{BASE}/sources/{source_id}/logs', params={'page_size': 1})).json()['data']
    assert page['total'] == 2 and len(page['items']) == 1
    assert (await client.get(f'{BASE}/sources/{uuid4()}/logs')).status_code == 404
    assert (await client.get(f'{BASE}/tasks/{uuid4()}')).status_code == 404
    async with db.sessions() as session:
        another_id = await configured_source(db)
    assert (await client.get(f'{BASE}/sources/{another_id}/logs')).json()['data']['total'] == 0


@pytest.mark.parametrize('late_failure', [False, True])
async def test_replaced_http_endpoint_fences_old_collection_and_failure(news_queue, late_failure):
    db, worker = news_queue
    source_id = await configured_source(db)
    async with db.sessions() as session:
        await verify_source_with_log(session, source_id, MockFetcher(body=encoded()))
        await update_source(session, source_id, NewsSourcePatch(enabled=True))
    entered, release = asyncio.Event(), asyncio.Event()
    class Blocking(MockFetcher):
        async def fetch(self, url):
            entered.set()
            await release.wait()
            if late_failure:
                raise AIError('news_fetch_failed', 'Controlled late HTTP failure', 502)
            return await super().fetch(url)
    worker.fetcher = Blocking(body=encoded())
    task = await enqueue(db, worker, source_id)
    claim, _ = await worker.claim()
    pending = asyncio.create_task(worker.execute(claim))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        async with db.sessions() as session:
            await update_source(session, source_id, NewsSourcePatch(hotlist_api_url=ENDPOINT + '?replacement=1'))
        release.set()
        await pending
        async with db.sessions() as session:
            source = await session.get(NewsSource, source_id)
            task = await session.get(NewsCrawlTask, task.id)
            assert not source.enabled and source.safe_error_code is None
            assert task.status == 'cancelled' and task.next_retry_at is None
            assert await session.scalar(select(func.count()).select_from(NewsItem)) == 0
            assert await session.scalar(select(func.count()).select_from(NewsHotSnapshot)) == 0
    finally:
        release.set()
        if not pending.done():
            pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)


async def test_cancelled_verification_finishes_audit_and_can_be_repeated(news_queue):
    db, _ = news_queue
    source_id = await configured_source(db)
    entered = asyncio.Event()
    class Blocking:
        async def fetch(self, url):
            entered.set()
            await asyncio.Event().wait()
    async def verify():
        async with db.sessions() as session:
            await verify_source_with_log(session, source_id, Blocking())
    pending = asyncio.create_task(verify())
    try:
        await asyncio.wait_for(entered.wait(), 5)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        async with db.sessions() as session:
            task = await session.scalar(select(NewsCrawlTask))
            source = await session.get(NewsSource, source_id)
            assert task.status == 'cancelled' and task.finished_at is not None
            assert source.verification_status == 'unverified' and not source.enabled
            assert source.safe_error_code == 'worker_interrupted'
            await verify_source_with_log(session, source_id, MockFetcher(body=encoded()))
    finally:
        if not pending.done():
            pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
