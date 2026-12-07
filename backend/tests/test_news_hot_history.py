"""Disposable PostgreSQL tests; platform output is synthetic and never fetched."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select

from app.models import NewsCrawlTask, NewsHotSnapshot, NewsItem, NewsSource
from app.services.news_hot_persistence import persist_hot_entries
from app.services.news_hotlists import AdapterEvidence, HotListEntry, validate_entries
from app.services.news_sources import list_hot_snapshots, list_items
from test_news_worker import add_source, enqueue, news_queue


async def fixture_run(db, source_id, entries, captured_at, *, status='succeeded'):
    async with db.sessions.begin() as session:
        task = NewsCrawlTask(source_id=source_id, trigger='system', status=status)
        session.add(task)
        await session.flush()
        source = await session.get(NewsSource, source_id)
        counts = await persist_hot_entries(session, source, task, validate_entries(entries), captured_at)
        task.items_seen, task.items_created = counts
        return task.id, counts


async def hot_source(db, **changes):
    return await add_source(db, kind='hotlist', platform_key='weibo', feed_url=None, **changes)


async def test_worker_links_repeated_observations_to_one_item(news_queue):
    db, worker = news_queue
    timestamp = datetime.now(timezone.utc)

    class FixtureAdapter:
        evidence = AdapterEvidence(
            'fixture.weibo.v1', 'weibo', timestamp, 'fixture', 'Mock output only.',
            'https://publisher.example.org/terms', timestamp,
        )
        rank, title, heat = 7, 'First test title', 100

        async def collect(self, fetcher):
            return [HotListEntry('daily', self.rank, self.title, 'https://publisher.example.org/story/1', self.heat, 'native-points')]

    adapter = FixtureAdapter()
    worker.registry.register(adapter)
    source_id = await hot_source(db, verified_at=timestamp, terms_reviewed_at=timestamp,
        verification_type='fixture', verification_note='Mock output only.', adapter_key='fixture.weibo.v1')
    first = await enqueue(db, worker, source_id)
    claim, _ = await worker.claim()
    await worker.execute(claim)
    async with db.sessions.begin() as session:
        item = await session.scalar(select(NewsItem).where(NewsItem.source_id == source_id))
        assert item is not None
        item.favorite = True
        item_id = item.id
    adapter.rank, adapter.title, adapter.heat = 2, 'Updated test title', 130
    second = await enqueue(db, worker, source_id)
    claim, _ = await worker.claim()
    await worker.execute(claim)

    async with db.sessions() as session:
        first_task = await session.get(NewsCrawlTask, first.id)
        second_task = await session.get(NewsCrawlTask, second.id)
        assert (first_task.status, first_task.items_created) == ('succeeded', 1)
        assert (second_task.status, second_task.items_created) == ('succeeded', 0)
        assert await session.scalar(select(func.count()).select_from(NewsItem)) == 1
        snapshots = list((await session.scalars(select(NewsHotSnapshot).order_by(NewsHotSnapshot.captured_at))).all())
        assert [s.news_item_id for s in snapshots] == [item_id, item_id]
        assert [s.title_snapshot for s in snapshots] == ['First test title', 'Updated test title']
        item = await session.get(NewsItem, item_id)
        assert item.favorite and item.title == 'Updated test title'
        rows, total = await list_hot_snapshots(session, page=1, page_size=20, source_id=source_id)
        assert total == 2
        assert rows[0]['previous_rank'] == 7 and rows[0]['rank_change'] == 5
        assert rows[0]['heat_change'] == Decimal(30) and rows[0]['is_new'] is False
        assert rows[1]['previous_rank'] is None and rows[1]['is_new'] is None
    assert worker.fetcher.calls == []


async def test_history_uses_immediately_previous_complete_list_even_with_filters(news_queue):
    db, _ = news_queue
    source_id = await hot_source(db)
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    a = 'https://publisher.example.org/a'
    b = 'https://publisher.example.org/b'
    await fixture_run(db, source_id, [HotListEntry('daily', 10, 'Alpha', a, 100, 'points')], start)
    await fixture_run(db, source_id, [HotListEntry('daily', 1, 'Beta', b, 200, 'points')], start + timedelta(hours=1))
    await fixture_run(db, source_id, [HotListEntry('daily', 3, 'Alpha returned', a, 150, 'points')], start + timedelta(hours=2))
    async with db.sessions() as session:
        rows, total = await list_hot_snapshots(session, page=1, page_size=1,
            source_id=source_id, platform_key='weibo', query_text='Alpha returned',
            captured_after=start + timedelta(hours=2), captured_before=start + timedelta(hours=3))
        assert total == 1
        assert rows[0]['is_new'] is True and rows[0]['previous_rank'] is None
        assert rows[0]['rank_change'] is None and rows[0]['heat_change'] is None
        assert rows[0]['comparison_captured_at'] == start + timedelta(hours=1)
        assert (await list_hot_snapshots(session, page=1, page_size=1, platform_key='bilibili'))[1] == 0


async def test_failed_runs_other_lists_and_heat_units_are_not_mixed(news_queue):
    db, _ = news_queue
    source_id = await hot_source(db)
    other_id = await hot_source(db)
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    url = 'https://publisher.example.org/story'
    await fixture_run(db, source_id, [HotListEntry('daily', 8, 'Story', url, 100, 'points')], start)
    await fixture_run(db, source_id, [HotListEntry('daily', 1, 'Story', url, 500, 'points')], start + timedelta(minutes=1), status='failed')
    await fixture_run(db, source_id, [HotListEntry('hourly', 2, 'Story', url, 600, 'points')], start + timedelta(minutes=2))
    await fixture_run(db, other_id, [HotListEntry('daily', 2, 'Story', url, 600, 'points')], start + timedelta(minutes=2))
    await fixture_run(db, source_id, [HotListEntry('daily', 5, 'Story', url, 30, 'views')], start + timedelta(minutes=3))
    async with db.sessions() as session:
        rows, _ = await list_hot_snapshots(session, page=1, page_size=20,
            source_id=source_id, list_key='daily', captured_after=start + timedelta(minutes=3))
        assert rows[0]['previous_rank'] == 8 and rows[0]['rank_change'] == 3
        assert rows[0]['heat_change'] is None
        assert await session.scalar(select(func.count()).select_from(NewsItem)) == 2


async def test_multiple_lists_and_url_spellings_share_item_but_keep_all_snapshots(news_queue):
    db, _ = news_queue
    source_id = await hot_source(db)
    _, counts = await fixture_run(db, source_id, [
        HotListEntry('daily', 2, 'Title A', 'https://PUBLISHER.example.org:443/'),
        HotListEntry('hourly', 5, 'Title B', 'https://publisher.example.org/'),
        HotListEntry('daily', 3, 'No URL'),
    ], datetime.now(timezone.utc))
    assert counts == (3, 2)
    async with db.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(NewsHotSnapshot)) == 3
        assert await session.scalar(select(func.count()).select_from(NewsItem)) == 2


async def test_item_history_category_search_and_half_open_time_window(news_queue):
    db, _ = news_queue
    source_id = await hot_source(db, category='technology')
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    await fixture_run(db, source_id, [HotListEntry('daily', 1, 'Literal 100%_safe', 'https://publisher.example.org/a')], start)
    await fixture_run(db, source_id, [HotListEntry('daily', 2, 'Other', 'https://publisher.example.org/b')], start + timedelta(days=1))
    async with db.sessions() as session:
        rows, total = await list_items(session, page=1, page_size=20, category='technology',
            query_text='100%_safe', seen_after=start, seen_before=start + timedelta(days=1))
        assert total == 1 and rows[0].title == 'Literal 100%_safe'
        assert (await list_items(session, page=1, page_size=20, category='finance'))[1] == 0
