"""Real disposable PostgreSQL integration with explicitly mocked HTTP only."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.db.session import Database
from app.models import BackgroundJob, NewsCrawlLog, NewsCrawlTask, NewsItem, NewsSource
from app.schemas.news import NewsSourcePatch
from app.services.news_feed_parser import parse_feed
from app.services.news_feeds import persist_feed_items, verify_rss_source
from app.services.news_hotlist_jobs import (
    LEASE_SECONDS, NewsHotlistWorker, enqueue_source_crawl,
)
from app.services.news_hotlists import HotListAdapterRegistry
from app.services.news_sources import update_source
from app.services.provider_keys import AIError

FEED = b'''<rss><channel><item><guid>story-1</guid><title>Technology update</title>
  <link>https://publisher.example.org/story/1</link><author>Reporter</author>
  <pubDate>Tue, 01 Dec 2026 10:30:00 +0800</pubDate>
  <description>Research summary</description></item></channel></rss>'''


class MockFetcher:
    def __init__(self, *, status=200, body=FEED):
        self.calls = []
        self.status = status
        self.body = body

    async def fetch(self, url):
        self.calls.append(url)
        return SimpleNamespace(status_code=self.status, body=self.body, final_url=url)


class BlockingMockFetcher(MockFetcher):
    def __init__(self, *, fail=False):
        super().__init__()
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.fail = fail

    async def fetch(self, url):
        self.entered.set()
        await self.release.wait()
        if self.fail:
            raise AIError('news_fetch_failed', 'Mock network failure', 502)
        return await super().fetch(url)


@pytest.fixture
async def news_queue(migrated_url):
    db = Database(Settings(database_url=migrated_url))
    worker = NewsHotlistWorker(db.sessions, HotListAdapterRegistry(), MockFetcher())
    # Tests drive claim/execute explicitly, without an uncontrolled poller.
    worker.closed = True
    try:
        yield db, worker
    finally:
        await worker.close()
        await db.engine.dispose()


async def add_source(db, **values):
    current = datetime.now(timezone.utc)
    fields = dict(
        source_key='test-' + uuid4().hex, name='Mock HTTP test source', kind='rss',
        feed_url='https://feeds.example.org/rss.xml', enabled=True,
        verification_status='verified', verification_type='rss_live', verified_at=current,
        terms_url='https://publisher.example.org/terms', terms_reviewed_at=current,
        next_crawl_at=current + timedelta(days=1),
    )
    fields.update(values)
    async with db.sessions.begin() as session:
        source = NewsSource(**fields)
        session.add(source)
        await session.flush()
        return source.id


async def enqueue(db, worker, source_id, request_id=None):
    async with db.sessions() as session:
        return await enqueue_source_crawl(session, worker, source_id, request_id or uuid4())


async def count_items(db):
    async with db.sessions() as session:
        return await session.scalar(select(func.count()).select_from(NewsItem))


async def test_repeated_tasks_and_requests_do_not_duplicate_news(news_queue):
    db, worker = news_queue
    source_id = await add_source(db)
    request_id = uuid4()
    first = await enqueue(db, worker, source_id, request_id)
    replay = await enqueue(db, worker, source_id, request_id)
    assert first.id == replay.id
    with pytest.raises(AIError) as busy:
        await enqueue(db, worker, source_id)
    assert busy.value.code == 'source_busy'

    claim, _ = await worker.claim()
    assert claim.job_id == first.background_job_id
    await worker.execute(claim)
    second = await enqueue(db, worker, source_id)
    claim, _ = await worker.claim()
    await worker.execute(claim)

    async with db.sessions() as session:
        first = await session.get(NewsCrawlTask, first.id)
        second = await session.get(NewsCrawlTask, second.id)
        assert (first.status, first.items_seen, first.items_created) == ('succeeded', 1, 1)
        assert (second.status, second.items_seen, second.items_created) == ('succeeded', 1, 0)
    assert await count_items(db) == 1
    assert len(worker.fetcher.calls) == 2


async def test_url_dedup_preserves_missing_metadata_favorites_and_source_isolation(news_queue):
    db, _ = news_queue
    source_id = await add_source(db)
    other_id = await add_source(db)
    captured = datetime.now(timezone.utc)
    async with db.sessions.begin() as session:
        source = await session.get(NewsSource, source_id)
        assert await persist_feed_items(session, source, parse_feed(FEED), captured) == (1, 1)
        item = await session.scalar(select(NewsItem).where(NewsItem.source_id == source_id))
        item.favorite = True
    shorter = b'''<rss><channel><item><guid>replacement-id</guid><title>Updated title</title>
      <link>https://publisher.example.org/story/1#top</link></item></channel></rss>'''
    async with db.sessions.begin() as session:
        source = await session.get(NewsSource, source_id)
        assert await persist_feed_items(session, source, parse_feed(shorter), captured + timedelta(seconds=10)) == (1, 0)
        other = await session.get(NewsSource, other_id)
        assert await persist_feed_items(session, other, parse_feed(FEED), captured) == (1, 1)
    async with db.sessions() as session:
        item = await session.scalar(select(NewsItem).where(NewsItem.source_id == source_id))
        assert item.title == 'Updated title' and item.favorite
        assert item.author == 'Reporter' and item.summary == 'Research summary'
        assert item.published_at is not None and item.first_seen_at == captured
        assert item.last_seen_at == captured + timedelta(seconds=10)
    assert await count_items(db) == 2


async def test_keywords_filter_persistence_without_discarding_seen_count(news_queue):
    db, worker = news_queue
    source_id = await add_source(db, keywords=['unrelated'])
    task = await enqueue(db, worker, source_id)
    claim, _ = await worker.claim()
    await worker.execute(claim)
    async with db.sessions() as session:
        task = await session.get(NewsCrawlTask, task.id)
        assert (task.status, task.items_seen, task.items_created) == ('succeeded', 1, 0)
    assert await count_items(db) == 0


async def test_disabling_before_claim_prevents_fetch_and_future_scheduling(news_queue):
    db, worker = news_queue
    source_id = await add_source(db, next_crawl_at=None)
    task = await enqueue(db, worker, source_id)
    async with db.sessions() as session:
        await update_source(session, source_id, NewsSourcePatch(enabled=False))
    assert (await worker.claim())[0] is None
    assert (await worker.claim())[0] is None
    async with db.sessions() as session:
        task = await session.get(NewsCrawlTask, task.id)
        assert task.status == 'cancelled' and task.safe_error_code == 'source_not_ready'
    assert worker.fetcher.calls == []


@pytest.mark.parametrize('change', ['disable', 'disable_enable', 'replace_feed', 'keywords'])
async def test_configuration_change_during_fetch_prevents_old_result_save(news_queue, change):
    db, worker = news_queue
    source_id = await add_source(db)
    task = await enqueue(db, worker, source_id)
    claim, _ = await worker.claim()
    blocking = BlockingMockFetcher()
    worker.fetcher = blocking
    execution = asyncio.create_task(worker.execute(claim))
    try:
        await asyncio.wait_for(blocking.entered.wait(), 5)
        async with db.sessions() as session:
            if change in {'disable', 'disable_enable'}:
                await update_source(session, source_id, NewsSourcePatch(enabled=False))
                if change == 'disable_enable':
                    await update_source(session, source_id, NewsSourcePatch(enabled=True))
            elif change == 'keywords':
                await update_source(session, source_id, NewsSourcePatch(keywords=['changed']))
            else:
                await update_source(session, source_id, NewsSourcePatch(feed_url='https://other.example.org/feed.xml'))
                await update_source(session, source_id, NewsSourcePatch(terms_reviewed=True))
                await verify_rss_source(session, source_id, MockFetcher())
                await update_source(session, source_id, NewsSourcePatch(enabled=True))
    finally:
        blocking.release.set()
        await asyncio.wait_for(execution, 5)
    async with db.sessions() as session:
        task = await session.get(NewsCrawlTask, task.id)
        assert task.status == 'cancelled'
        assert task.safe_error_code == ('source_not_ready' if change == 'disable' else 'source_changed_during_collection')
    assert await count_items(db) == 0


@pytest.mark.parametrize('late_failure', [False, True])
async def test_recovered_lease_fences_old_success_and_failure(news_queue, late_failure):
    db, worker = news_queue
    source_id = await add_source(db)
    task = await enqueue(db, worker, source_id)
    old_claim, _ = await worker.claim()
    blocking = BlockingMockFetcher(fail=late_failure)
    worker.fetcher = blocking
    execution = asyncio.create_task(worker.execute(old_claim))
    try:
        await asyncio.wait_for(blocking.entered.wait(), 5)
        async with db.sessions.begin() as session:
            job = await session.get(BackgroundJob, task.background_job_id, with_for_update=True)
            job.locked_at -= timedelta(seconds=LEASE_SECONDS + 1)
        replacement = NewsHotlistWorker(db.sessions, HotListAdapterRegistry(), MockFetcher())
        replacement.closed = True
        new_claim, _ = await replacement.claim()
        assert new_claim.job_id == old_claim.job_id and new_claim.attempt == old_claim.attempt + 1
        # Old results arrive while the replacement still owns a running job.
        blocking.release.set()
        await asyncio.wait_for(execution, 5)
        assert await count_items(db) == 0
        async with db.sessions() as session:
            job = await session.get(BackgroundJob, task.background_job_id)
            assert job.status == 'running' and job.attempts == 2 and job.error_message is None
        await replacement.execute(new_claim)
    finally:
        blocking.release.set()
        await asyncio.wait_for(execution, 5)
    assert await count_items(db) == 1
    async with db.sessions() as session:
        task = await session.get(NewsCrawlTask, task.id)
        assert task.status == 'succeeded' and task.attempt == 2
        assert await session.scalar(select(func.count()).select_from(NewsCrawlLog).where(
            NewsCrawlLog.task_id == task.id, NewsCrawlLog.phase == 'recovery')) == 1


async def test_retryable_failure_does_not_block_other_source(news_queue):
    db, worker = news_queue
    bad_id, good_id = await add_source(db), await add_source(db)
    bad = await enqueue(db, worker, bad_id)
    good = await enqueue(db, worker, good_id)
    first, _ = await worker.claim()
    assert first.job_id == bad.background_job_id
    worker.fetcher = MockFetcher(status=503)
    await worker.execute(first)
    second, _ = await worker.claim()
    assert second.job_id == good.background_job_id
    worker.fetcher = MockFetcher()
    await worker.execute(second)
    async with db.sessions.begin() as session:
        bad_task = await session.get(NewsCrawlTask, bad.id)
        job = await session.get(BackgroundJob, bad.background_job_id)
        assert bad_task.status == 'queued' and bad_task.next_retry_at > datetime.now(timezone.utc)
        assert job.status == 'queued' and job.attempts == 1
        job.run_after = datetime.now(timezone.utc)
    retry, _ = await worker.claim()
    assert retry.job_id == bad.background_job_id and retry.attempt == 2
    await worker.execute(retry)
    assert await count_items(db) == 2


async def test_two_replicas_cannot_claim_same_job(news_queue):
    db, worker = news_queue
    source_id = await add_source(db)
    await enqueue(db, worker, source_id)
    other = NewsHotlistWorker(db.sessions, HotListAdapterRegistry(), MockFetcher())
    claims = await asyncio.gather(worker.claim(), other.claim())
    assert sum(claim is not None for claim, _ in claims) == 1


async def test_exhausted_interrupted_task_is_visible_for_manual_recovery(news_queue):
    db, worker = news_queue
    source_id = await add_source(db)
    task = await enqueue(db, worker, source_id)
    await worker.claim()
    async with db.sessions.begin() as session:
        job = await session.get(BackgroundJob, task.background_job_id)
        job.attempts = job.max_attempts
        job.locked_at -= timedelta(seconds=LEASE_SECONDS + 1)
    assert (await worker.claim())[0] is None
    async with db.sessions() as session:
        task = await session.get(NewsCrawlTask, task.id)
        assert task.status == 'unknown' and task.safe_error_code == 'worker_interrupted'
    assert worker.fetcher.calls == []


async def test_drain_survives_database_error_while_recording_failure(monkeypatch):
    worker = NewsHotlistWorker(None, HotListAdapterRegistry(), MockFetcher())
    finished = asyncio.Event()
    calls = 0

    async def claim():
        nonlocal calls
        calls += 1
        if calls == 1:
            return object(), None
        worker.closed = True
        finished.set()
        return None, None

    async def execute(_):
        # A commit/fail error must not permanently kill periodic scheduling.
        worker.wakeup.set()
        raise OSError('Mock database interruption')

    monkeypatch.setattr(worker, 'claim', claim)
    monkeypatch.setattr(worker, 'execute', execute)
    worker.kick()
    try:
        await asyncio.wait_for(finished.wait(), 2)
        assert calls == 2
    finally:
        await worker.close()
