"""Actual isolated PostgreSQL and controlled HTTP, not public news acceptance."""
import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.db.session import Database
from app.models import BackgroundJob, NewsContent, NewsItem, NewsSource
from app.schemas.news_content import ContentOrder
from app.services.news_content_jobs import (
    LEASE_SECONDS, PURGE_BATCH_SIZE, NewsContentWorker, enqueue_content, get_content, now, revoke_content,
)
from app.services.news_extraction import ExtractedArticle
from app.services.news_feed_parser import canonical_item_url
from app.services.provider_keys import AIError
from test_news_extraction import ArticleFetcher, TEXT
from test_news import BASE, news_studio


@pytest.fixture
async def content_queue(migrated_url):
    db = Database(Settings(database_url=migrated_url))
    fetcher = ArticleFetcher()
    worker = NewsContentWorker(db.sessions, fetcher)
    worker.kick = lambda: None
    async with db.sessions.begin() as session:
        source = NewsSource(id=uuid4(), source_key=uuid4().hex, name='Controlled source', kind='rss',
            feed_url='https://publisher.example.org/rss', enabled=True, verification_status='verified',
            verification_type='rss_live', verified_at=now(), terms_reviewed_at=now(),
            terms_url='https://publisher.example.org/terms')
        session.add(source)
        await session.flush()
        url, digest = canonical_item_url('https://publisher.example.org/one')
        item = NewsItem(id=uuid4(), source_id=source.id, source_native_id='one', canonical_url=url,
            canonical_url_hash=digest, title='Controlled original news', source_name_snapshot=source.name,
            summary='Original summary must survive extraction failure.', favorite=True)
        session.add(item)
        source_id, item_id = source.id, item.id
    try:
        yield db, worker, source_id, item_id
    finally:
        await worker.close()
        await db.engine.dispose()


def order(**changes):
    return ContentOrder(**dict(request_id=uuid4(), rights_confirmed=True,
        rights_basis_url='https://publisher.example.org/licence',
        rights_note='Controlled test permission, not a production content grant.', **changes))


async def queue(db, worker, item_id, body=None, actor=None):
    async with db.sessions() as session:
        job = await enqueue_content(session, worker, item_id, body or order(), actor or uuid4())
        return job.id


async def test_content_idempotency_busy_and_parameter_conflict(content_queue):
    db, worker, _, item_id = content_queue
    body, actor = order(), uuid4()
    job_id = await queue(db, worker, item_id, body, actor)
    assert await queue(db, worker, item_id, body, actor) == job_id
    async with db.sessions() as session:
        with pytest.raises(AIError) as exc:
            await enqueue_content(session, worker, item_id, body.model_copy(update={'rights_note': 'different'}), actor)
        assert exc.value.code == 'request_conflict'
    with pytest.raises(AIError) as exc:
        await queue(db, worker, item_id)
    assert exc.value.code == 'news_content_busy'
    assert not worker.fetcher.calls


async def test_real_extractor_persist_reextract_and_preserve_original(content_queue):
    db, worker, _, item_id = content_queue
    for _ in range(2):
        job_id = await queue(db, worker, item_id)
        await worker.execute(await worker.claim())
        async with db.sessions() as session:
            job = await session.get(BackgroundJob, job_id)
            assert job.status == 'success', job.error_message
            row = await get_content(session, item_id)
            assert row['engine'] == 'trafilatura' and row['engine_version'] == '2.4.0'
            assert row['byte_count'] == len(row['body_text'].encode('utf-8'))
            assert row['char_count'] == len(row['body_text'])
            assert row['rights_status'] == 'confirmed_private'
            item = await session.get(NewsItem, item_id)
            assert item.favorite and item.summary == 'Original summary must survive extraction failure.'
            assert await session.scalar(select(func.count()).select_from(NewsContent)) == 1


async def test_rss_full_content_is_first_engine_without_article_request(content_queue):
    db, worker, _, item_id = content_queue
    worker.fetcher.feed = ('<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>'
        '<item><guid>one</guid><title>Title</title><content:encoded>&lt;p&gt;' + TEXT * 2 +
        '&lt;/p&gt;</content:encoded></item></channel></rss>').encode()
    await queue(db, worker, item_id)
    await worker.execute(await worker.claim())
    async with db.sessions() as session:
        row = await get_content(session, item_id)
        assert row['engine'] == 'rss_inline' and TEXT.strip() in row['body_text']
    assert worker.fetcher.calls == [('https://publisher.example.org/rss', True)]


async def test_restricted_failure_never_deletes_original_news(content_queue):
    db, worker, _, item_id = content_queue
    worker.fetcher.robots = b'User-agent: *\nDisallow: /\n'
    job_id = await queue(db, worker, item_id)
    await worker.execute(await worker.claim())
    async with db.sessions() as session:
        job = await session.get(BackgroundJob, job_id)
        assert job.status == 'failed' and job.error_message == 'news_robots_denied'
        row = await get_content(session, item_id)
        assert row['body_text'] is None and row['extraction_status'] == 'failed'
        item = await session.get(NewsItem, item_id)
        assert item.favorite and item.canonical_url and item.summary


@pytest.mark.parametrize('fails', [False, True])
async def test_configuration_change_during_extraction_fences_success_and_error(content_queue, fails):
    db, worker, source_id, item_id = content_queue
    entered, release = asyncio.Event(), asyncio.Event()
    async def blocked(body):
        entered.set()
        await release.wait()
        if fails:
            raise AIError('controlled_old_failure', 'Controlled failure', 502)
        return ExtractedArticle(TEXT, 'controlled_test_engine', 'fixture')
    worker.extractor = blocked
    job_id = await queue(db, worker, item_id)
    task = asyncio.create_task(worker.execute(await worker.claim()))
    await entered.wait()
    async with db.sessions.begin() as session:
        source = await session.get(NewsSource, source_id)
        source.enabled = False
        source.updated_at = now()
    release.set()
    await task
    async with db.sessions() as session:
        job = await session.get(BackgroundJob, job_id)
        assert job.status == 'cancelled' and job.error_message == 'source_changed_during_extraction'
        assert (await get_content(session, item_id))['body_text'] is None


async def test_lease_recovery_and_old_consumer_cannot_overwrite(content_queue):
    db, worker, _, item_id = content_queue
    job_id = await queue(db, worker, item_id)
    old_claim = await worker.claim()
    assert await worker.claim() is None  # global extraction concurrency is one
    async with db.sessions.begin() as session:
        job = await session.get(BackgroundJob, job_id)
        job.locked_at = now() - timedelta(seconds=LEASE_SECONDS + 1)
    claim = await worker.claim()
    assert claim and claim.attempt == 2
    await worker.fail(old_claim, 'stale_error')
    await worker.execute(old_claim)
    await worker.execute(claim)
    async with db.sessions() as session:
        job = await session.get(BackgroundJob, job_id)
        assert job.status == 'success' and job.error_message is None


async def test_revocation_stops_active_result_and_clears_text(content_queue):
    db, worker, _, item_id = content_queue
    job_id = await queue(db, worker, item_id)
    claim = await worker.claim()
    async with db.sessions() as session:
        await revoke_content(session, item_id)
    await worker.execute(claim)
    async with db.sessions() as session:
        assert (await session.get(BackgroundJob, job_id)).status == 'cancelled'
        row = await get_content(session, item_id)
        assert row['body_text'] is None and row['rights_status'] == 'unknown'


async def test_retention_hides_immediately_then_sweeps_stored_body(content_queue):
    db, worker, _, item_id = content_queue
    await queue(db, worker, item_id)
    await worker.execute(await worker.claim())
    async with db.sessions.begin() as session:
        row = await session.scalar(select(NewsContent).where(NewsContent.news_item_id == item_id))
        row.retention_expires_at = now() - timedelta(seconds=1)
    async with db.sessions() as session:
        result = await get_content(session, item_id)
        assert result['body_text'] is None and result['char_count'] == 0
        assert result['safe_error_code'] == 'news_retention_expired'
    assert await worker.claim() is None
    async with db.sessions() as session:
        row = await session.scalar(select(NewsContent).where(NewsContent.news_item_id == item_id))
        assert row.body_text is None and row.body_hash is None and row.char_count == 0


async def test_inflight_permission_watch_cancels_parser_without_waiting_for_result(content_queue):
    db, worker, _, item_id = content_queue
    entered, cancelled = asyncio.Event(), asyncio.Event()
    async def wait_forever(body):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
    worker.extractor = wait_forever
    await queue(db, worker, item_id)
    task = asyncio.create_task(worker.execute(await worker.claim()))
    await entered.wait()
    async with db.sessions() as session:
        await revoke_content(session, item_id)
    await asyncio.wait_for(task, timeout=4)
    assert cancelled.is_set()


async def test_authenticated_content_api_authorisation_validation_and_csrf(news_studio):
    client, csrf, db = news_studio
    app = client._transport.app
    await app.state.news_hotlist_worker.close()
    await app.state.news_content_worker.close()
    async with db.sessions.begin() as session:
        source = NewsSource(id=uuid4(), source_key=uuid4().hex, name='API fixture', kind='rss',
            feed_url='https://publisher.example.org/rss', enabled=True, verification_status='verified',
            verification_type='rss_live', verified_at=now(), terms_reviewed_at=now(),
            terms_url='https://publisher.example.org/terms')
        session.add(source)
        await session.flush()
        item = NewsItem(id=uuid4(), source_id=source.id, title='API controlled story', source_name_snapshot=source.name,
            source_native_id='one', canonical_url='https://publisher.example.org/one')
        session.add(item)
        item_id = item.id
    endpoint = BASE + f'/items/{item_id}'
    result = await client.get(endpoint + '/content')
    assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
    assert result.json()['data']['extraction_status'] == 'not_requested'
    body = order().model_dump(mode='json')
    assert (await client.post(endpoint + '/extract', json=body)).status_code == 403
    assert (await client.post(endpoint + '/extract', headers=csrf, json={**body, 'rights_confirmed': False})).status_code == 422
    assert (await client.post(endpoint + '/extract', headers=csrf, json={**body, 'retention_days': 31})).status_code == 422
    assert (await client.post(endpoint + '/extract', headers=csrf, json={**body, 'rights_basis_url': 'https://localhost/private'})).status_code == 422
    queued = await client.post(endpoint + '/extract', headers=csrf, json=body)
    assert queued.status_code == 202, queued.text
    job = queued.json()['data']
    assert job['status'] == 'queued' and job['trafilatura_version'] == '2.4.0'
    assert job['newspaper4k_version'] == '0.9.6.1'
    assert job['pipeline_version'] == 'baotuo.extract.v2' and job['extraction_attempts'] == []
    assert (await client.get(BASE + '/content-jobs/' + job['id'])).json()['data']['id'] == job['id']
    assert (await client.get(BASE + '/content-jobs?item_id=' + str(item_id))).json()['data']['total'] == 1
    assert (await client.delete(endpoint + '/content')).status_code == 403
    assert (await client.delete(endpoint + '/content', headers=csrf)).status_code == 204
    assert (await client.get(BASE + '/content-jobs/' + job['id'])).json()['data']['status'] == 'cancelled'
    assert (await client.get(BASE + '/content-jobs/' + str(uuid4()))).status_code == 404
    assert (await client.get(BASE + '/content-jobs?page_size=101')).status_code == 422
    client.cookies.clear()
    assert (await client.get(endpoint + '/content')).status_code == 401


async def test_large_expired_backlog_clears_in_batches_and_never_displays_waiting_text(content_queue):
    db, worker, source_id, _ = content_queue
    ids = []
    async with db.sessions.begin() as session:
        for _ in range(PURGE_BATCH_SIZE + 1):
            item_id = uuid4()
            ids.append(item_id)
            session.add(NewsItem(id=item_id, source_id=source_id, title='Controlled expired backlog',
                                 source_name_snapshot='Controlled source'))
        await session.flush()
        for item_id in ids:
            session.add(NewsContent(news_item_id=item_id, body_text=TEXT, body_hash='0' * 64,
                char_count=len(TEXT), byte_count=len(TEXT.encode()), extraction_status='available',
                rights_status='confirmed_private', retention_expires_at=now() - timedelta(seconds=1)))
    assert await worker.claim() is None
    async with db.sessions() as session:
        remaining = list(await session.scalars(select(NewsContent).where(NewsContent.body_text.is_not(None))))
        assert len(remaining) == 1
        assert (await get_content(session, remaining[0].news_item_id))['body_text'] is None
        assert await session.scalar(select(func.count()).select_from(NewsItem)) == PURGE_BATCH_SIZE + 2
    assert await worker.claim() is None
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(NewsContent).where(NewsContent.body_text.is_not(None))) == 0


async def test_fallback_real_text_and_engine_audit_persist_together(content_queue, monkeypatch):
    from app.services import news_extraction
    db, worker, _, item_id = content_queue
    original = news_extraction._extract_engine

    async def primary_empty(body, engine):
        if engine == 'trafilatura':
            raise AIError('news_content_not_found', 'Controlled primary failure.', 422)
        return await original(body, engine)

    monkeypatch.setattr(news_extraction, '_extract_engine', primary_empty)
    job_id = await queue(db, worker, item_id)
    await worker.execute(await worker.claim())
    async with db.sessions() as session:
        job = await session.get(BackgroundJob, job_id)
        assert job.status == 'success', job.error_message
        row = await get_content(session, item_id)
        assert row['engine'] == 'newspaper4k' and row['engine_version'] == '0.9.6.1'
        assert 'controlled article paragraph' in row['body_text']
        attempts = job.payload['extraction_attempts']
        assert [(a['engine'], a['status']) for a in attempts] == [
            ('trafilatura', 'failed'), ('newspaper4k', 'success')]
        assert all(a['job_attempt'] == 1 for a in attempts)


@pytest.mark.parametrize('change', ['legacy_pipeline', 'fallback_version', 'tokenizer_version'])
async def test_pipeline_or_fallback_change_cancels_before_network(content_queue, change):
    db, worker, _, item_id = content_queue
    job_id = await queue(db, worker, item_id)
    async with db.sessions.begin() as session:
        job = await session.get(BackgroundJob, job_id)
        payload = dict(job.payload)
        if change == 'legacy_pipeline':
            payload['pipeline_version'] = 'baotuo.extract.v1'
            payload.pop('extractor_versions')
        else:
            versions = dict(payload['extractor_versions'])
            versions['newspaper4k' if change == 'fallback_version' else 'jieba'] = '0.0.0'
            payload['extractor_versions'] = versions
        job.payload = payload
    assert await worker.claim() is None
    async with db.sessions() as session:
        job = await session.get(BackgroundJob, job_id)
        assert job.status == 'cancelled' and job.error_message == 'news_extractor_changed'
        assert (await get_content(session, item_id))['body_text'] is None
    assert not worker.fetcher.calls


async def test_both_engines_failure_audit_preserves_original_and_previous_text(content_queue):
    db, worker, _, item_id = content_queue
    await queue(db, worker, item_id)
    await worker.execute(await worker.claim())
    async with db.sessions() as session:
        original = await get_content(session, item_id)
    worker.fetcher.body = b'<html><body><p>Short.</p></body></html>'
    job_id = await queue(db, worker, item_id)
    await worker.execute(await worker.claim())
    async with db.sessions() as session:
        job = await session.get(BackgroundJob, job_id)
        assert job.status == 'failed'
        attempts = job.payload['extraction_attempts']
        assert [a['engine'] for a in attempts] == ['trafilatura', 'newspaper4k']
        assert all(a['status'] == 'failed' and a['safe_error_code'] for a in attempts)
        current = await get_content(session, item_id)
        assert current['body_text'] == original['body_text'] and current['extraction_status'] == 'available'
        assert (await session.get(NewsItem, item_id)).favorite
