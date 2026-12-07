"""Authenticated ASGI + disposable PostgreSQL; all story data is synthetic."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from app.services.news_hotlists import HotListEntry
from test_news import BASE, news_studio
from test_news_hot_history import fixture_run
from test_news_worker import add_source


async def test_history_endpoints_serialize_comparisons_and_share_item_identity(news_studio):
    client, csrf, db = news_studio
    # No collector or public endpoint is enabled by this database fixture.
    source_id = await add_source(db, kind='hotlist', feed_url=None,
                                 platform_key='weibo', enabled=False, category='technology')
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    url = 'https://publisher.example.org/story'
    await fixture_run(db, source_id, [HotListEntry('daily', 9, 'First title', url, 120, 'points')], start)
    await fixture_run(db, source_id, [HotListEntry('daily', 3, 'Updated title', url, 160, 'points')], start + timedelta(hours=1))

    response = await client.get(BASE + '/hot-snapshots', params={
        'platform_key': 'weibo', 'list_key': 'daily', 'q': 'Updated', 'page_size': 1,
        'captured_after': (start + timedelta(hours=1)).isoformat(),
        'captured_before': (start + timedelta(hours=2)).isoformat(),
    })
    assert response.status_code == 200, response.text
    data = response.json()['data']
    assert data['total'] == 1 and len(data['items']) == 1
    snapshot = data['items'][0]
    assert snapshot['previous_rank'] == 9 and snapshot['rank_change'] == 6
    assert Decimal(snapshot['heat_change']) == Decimal(40)
    assert snapshot['is_new'] is False
    assert datetime.fromisoformat(snapshot['comparison_captured_at']) == start
    item_id = UUID(snapshot['news_item_id'])

    response = await client.get(BASE + '/items', params={
        'category': 'technology', 'source_id': str(source_id), 'q': 'Updated',
        'seen_after': start.isoformat(), 'seen_before': (start + timedelta(hours=1)).isoformat(),
    })
    assert response.status_code == 200, response.text
    assert response.json()['data']['total'] == 1
    item = response.json()['data']['items'][0]
    assert UUID(item['id']) == item_id and item['title'] == 'Updated title'
    favorite = await client.patch(f'{BASE}/items/{item_id}', json={'favorite': True}, headers=csrf)
    assert favorite.status_code == 200 and favorite.json()['data']['favorite'] is True
    assert (await client.get(BASE + '/items', params={'favorite': True})).json()['data']['total'] == 1
    assert (await client.get(BASE + '/hot-snapshots', params={'platform_key': 'bilibili'})).json()['data']['total'] == 0


async def test_history_api_rejects_naive_dates_reversed_ranges_and_invalid_platform(news_studio):
    client, _, _ = news_studio
    for path, prefix in (('/items', 'seen'), ('/hot-snapshots', 'captured')):
        for params in (
            {prefix + '_after': '2026-12-01T00:00:00'},
            {prefix + '_before': '2026-12-01T00:00:00'},
            {prefix + '_after': '2026-12-02T00:00:00Z', prefix + '_before': '2026-12-01T00:00:00Z'},
            {prefix + '_after': '2026-12-01T00:00:00Z', prefix + '_before': '2026-12-01T00:00:00Z'},
        ):
            response = await client.get(BASE + path, params=params)
            assert response.status_code == 422, response.text
    # Syntactically valid unknown keys return an empty history for extensibility.
    unknown = await client.get(BASE + '/hot-snapshots', params={'platform_key': 'unknown-platform'})
    assert unknown.status_code == 200 and unknown.json()['data']['total'] == 0
    assert (await client.get(BASE + '/hot-snapshots', params={'platform_key': 'Invalid Platform!'})).status_code == 422
