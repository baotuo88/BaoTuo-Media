"""Real PostgreSQL/API overview, with synthetic records and no upstream HTTP."""
from datetime import datetime, timezone
from uuid import uuid4

from app.models import NewsCrawlTask, NewsHotSnapshot, NewsItem, NewsSource
from test_news import BASE, news_studio


async def test_empty_dashboard_returns_truthful_zero_counts(news_studio):
    client, _, _ = news_studio
    response = await client.get(BASE + '/dashboard', params={'local_date': '2026-12-07'})
    assert response.status_code == 200
    data = response.json()['data']
    assert data['timezone'] == 'Asia/Shanghai' and data['local_date'] == '2026-12-07'
    assert data['today_news_count'] == data['today_hot_snapshot_count'] == 0
    assert data['source_count'] == data['enabled_source_count'] == 0
    assert data['latest_items'] == data['latest_tasks'] == data['source_counts'] == []
    assert len(data['activity_series']) == 7
    assert all(row['news_count'] == row['snapshot_count'] == 0 for row in data['activity_series'])


async def test_dashboard_counts_complete_dataset_with_shanghai_day_boundaries(news_studio):
    client, _, db = news_studio
    before = datetime(2026, 12, 6, 15, 59, 59, tzinfo=timezone.utc)
    start = datetime(2026, 12, 6, 16, tzinfo=timezone.utc)
    end = datetime(2026, 12, 7, 16, tzinfo=timezone.utc)
    async with db.sessions.begin() as session:
        active = NewsSource(source_key='dashboard-' + uuid4().hex, name='Controlled overview records', kind='hotlist', platform_key='weibo')
        archived = NewsSource(source_key='archived-' + uuid4().hex, name='Archived overview records', kind='manual', deleted_at=end)
        session.add_all([active, archived])
        await session.flush()
        task = NewsCrawlTask(source_id=active.id, trigger='manual', status='succeeded', created_at=start)
        session.add(task)
        session.add(NewsCrawlTask(source_id=active.id, trigger='system', status='failed', created_at=end))
        await session.flush()
        for index in range(25):
            session.add(NewsItem(source_id=active.id, title='Overview fixture ' + str(index),
                source_name_snapshot=active.name, first_seen_at=start))
        for seen in (before, end):
            session.add(NewsItem(source_id=active.id, title='Boundary fixture', source_name_snapshot=active.name, first_seen_at=seen))
        session.add(NewsItem(source_id=archived.id, title='Historical source fixture', source_name_snapshot=archived.name, first_seen_at=start))
        for rank, captured in enumerate((before, start, end), 1):
            session.add(NewsHotSnapshot(source_id=active.id, crawl_task_id=task.id,
                list_key='overview', rank=rank, title_snapshot='Snapshot fixture', captured_at=captured))
        source_id = str(active.id)
    data = (await client.get(BASE + '/dashboard', params={'local_date': '2026-12-07'})).json()['data']
    assert data['today_news_count'] == 26 and data['today_hot_snapshot_count'] == 1
    assert data['source_count'] == 1 and data['enabled_source_count'] == 0
    assert data['task_counts'] == {'succeeded': 1, 'failed': 1}
    assert len(data['latest_items']) == 8 and len(data['latest_tasks']) == 2
    assert data['activity_series'][-1] == {'local_date': '2026-12-07', 'news_count': 26, 'snapshot_count': 1}
    assert data['activity_series'][-2]['news_count'] == data['activity_series'][-2]['snapshot_count'] == 1
    assert sum(row['news_count'] for row in data['activity_series']) == 27
    assert any(row['archived'] for row in data['source_counts'])
    listed = await client.get(BASE + '/sources', params={'platform_key': 'weibo'})
    assert [row['id'] for row in listed.json()['data']['items']] == [source_id]


async def test_dashboard_rejects_invalid_date(news_studio):
    client, _, _ = news_studio
    assert (await client.get(BASE + '/dashboard?local_date=not-a-date')).status_code == 422
    assert (await client.get(BASE + '/dashboard?local_date=0001-01-01')).status_code == 422
