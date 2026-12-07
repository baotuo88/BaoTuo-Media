import asyncio
import secrets
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.main import create_app
from app.schemas.news import NewsItemPatch, NewsSourceCreate, NewsSourcePatch
from app.services.auth import create_admin
from app.services.provider_keys import AIError
from app.services.news_hotlists import HotListEntry, validate_entries
from app.services.news_sources import validate_feed_url, validate_source_feed_url, validate_terms_url
from app.services.news_sources import list_hot_snapshots, list_task_logs, validate_snapshot_window

ORIGIN = 'https://studio.example.test'
BASE = '/api/v1/news'


@pytest.mark.parametrize('url', [
    'http://127.0.0.1/feed.xml',
    'http://[::1]/feed.xml',
    'http://localhost/feed.xml',
    'http://sub.localhost/feed.xml',
    'http://10.0.0.1/feed.xml',
    'https://feeds.example.org:9443/rss',
    'https://user:password@feeds.example.org/rss',
    'https://feeds.example.org/rss?access_token=private',
    'https://feeds.example.org/rss?client_secret=private',
    'https://feeds.example.org/rss?api-key=private',
    'https://feeds.example.org/rss?X-Amz-Signature=private',
    'https://feeds.example.org/rss?aws_access_key_id=private',
    'https://feeds.example.org/rss#fragment',
    'http://2130706433/rss',
])
def test_feed_url_configuration_validation_rejects_unsafe_forms(url):
    with pytest.raises(AIError):
        validate_feed_url(url)


@pytest.mark.parametrize('url', [
    'https://feeds.example.org/rss.xml',
    'http://feeds.example.org:80/rss.xml',
])
def test_feed_url_configuration_validation_accepts_public_hostname_forms(url):
    assert validate_feed_url(url) == url


def test_feed_url_rejects_credential_aliases_without_blocking_ordinary_parameters():
    assert validate_feed_url('https://feeds.example.org/rss?monkey=banana')
    for key in ('client_secret', 'api-key', 'X-Amz-Signature', 'aws_access_key_id'):
        with pytest.raises(AIError):
            validate_feed_url(f'https://feeds.example.org/rss?{key}=private')


def test_terms_address_requires_https_and_source_requires_feed():
    assert validate_terms_url('https://publisher.example.org/terms')
    with pytest.raises(AIError):
        validate_terms_url('http://publisher.example.org/terms')
    with pytest.raises(ValidationError):
        NewsSourceCreate(name='Missing feed', kind='rss')


def test_feed_address_must_match_source_kind():
    assert validate_source_feed_url('rss', 'https://feeds.example.org/rss.xml')
    assert validate_source_feed_url('hotlist', None) is None
    with pytest.raises(AIError):
        validate_source_feed_url('rss', None)
    with pytest.raises(AIError):
        validate_source_feed_url('hotlist', 'https://feeds.example.org/rss.xml')


@pytest.mark.parametrize(
    'field',
    ['name', 'poll_interval_seconds', 'category', 'keywords', 'terms_reviewed', 'enabled'],
)
def test_source_patch_rejects_null_for_non_nullable_fields(field):
    with pytest.raises(ValidationError):
        NewsSourcePatch.model_validate({field: None})


def test_source_patch_allows_omitted_fields_and_nullable_terms_url():
    assert NewsSourcePatch.model_validate({}).model_dump(exclude_unset=True) == {}
    assert NewsSourcePatch.model_validate({'terms_url': None}).model_dump(exclude_unset=True) == {'terms_url': None}


class QueryRecordingSession:
    def __init__(self, task=None):
        self.task = task
        self.statements = []

    async def scalar(self, statement):
        self.statements.append(statement)
        return 0

    async def scalars(self, statement):
        self.statements.append(statement)
        return []

    async def get(self, model, identifier):
        return self.task


async def test_hot_snapshot_history_query_filters_and_bounds_results():
    from sqlalchemy.dialects import postgresql

    db = QueryRecordingSession()
    source_id = uuid4()
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 1, 2, tzinfo=timezone.utc)
    rows, total = await list_hot_snapshots(
        db, page=2, page_size=15, source_id=source_id, list_key='daily',
        query_text=r'100%_safe\\', captured_after=start, captured_before=end,
    )
    assert rows == [] and total == 0
    sql = str(db.statements[-1].compile(dialect=postgresql.dialect(), compile_kwargs={'literal_binds': True}))
    assert 'news_hot_snapshots.source_id =' in sql
    assert 'news_hot_snapshots.list_key =' in sql
    assert 'news_hot_snapshots.captured_at >=' in sql and 'news_hot_snapshots.captured_at <' in sql
    assert 'LIMIT 15 OFFSET 15' in sql
    assert 'ORDER BY news_hot_snapshots.captured_at DESC' in sql


def test_snapshot_window_requires_timezone_and_increasing_bounds():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 1, 2, tzinfo=timezone.utc)
    validate_snapshot_window(start, end)
    with pytest.raises(AIError):
        validate_snapshot_window(datetime(2026, 1, 1), end)
    with pytest.raises(AIError):
        validate_snapshot_window(end, start)


async def test_task_log_query_returns_404_for_missing_task():
    db = QueryRecordingSession()
    with pytest.raises(AIError) as error:
        await list_task_logs(db, uuid4(), page=1, page_size=50)
    assert error.value.status == 404


async def test_task_log_query_paginates_existing_task():
    from sqlalchemy.dialects import postgresql

    db = QueryRecordingSession(task=SimpleNamespace(id=uuid4()))
    rows, total = await list_task_logs(db, db.task.id, page=3, page_size=10)
    assert rows == [] and total == 0
    sql = str(db.statements[-1].compile(dialect=postgresql.dialect(), compile_kwargs={'literal_binds': True}))
    assert 'news_crawl_logs.task_id =' in sql
    assert 'LIMIT 10 OFFSET 20' in sql
    assert 'ORDER BY news_crawl_logs.occurred_at DESC' in sql


async def test_update_item_persists_favorite_without_database_fixture():
    from app.services.news_sources import update_item

    row = SimpleNamespace(favorite=False, updated_at=None)

    class Session:
        committed = False
        refreshed = False

        async def get(self, model, identifier):
            return row

        async def commit(self):
            self.committed = True

        async def refresh(self, instance):
            assert instance is row
            self.refreshed = True

    session = Session()
    updated = await update_item(session, uuid4(), NewsItemPatch(favorite=True))
    assert updated.favorite is True and updated.updated_at.tzinfo is not None
    assert session.committed and session.refreshed


async def test_verified_source_can_be_enabled_without_database_fixture():
    from app.models import NewsSource
    from app.services.news_sources import update_source

    row = NewsSource(
        source_key='verified-unit-source', name='Verified source', kind='rss',
        feed_url='https://feeds.example.org/rss.xml',
        terms_url='https://publisher.example.org/terms',
        verification_status='verified', verification_type='manual',
        verified_at=datetime.now(timezone.utc), terms_reviewed_at=datetime.now(timezone.utc),
        enabled=False, poll_interval_seconds=1800, category='general', keywords=[],
    )

    class Session:
        async def scalar(self, statement):
            return row

        async def commit(self):
            pass

        async def refresh(self, instance):
            assert instance is row

    updated = await update_source(Session(), uuid4(), NewsSourcePatch(enabled=True))
    assert updated.enabled is True


async def test_source_cannot_be_enabled_with_unverified_configuration_change():
    from app.models import NewsSource
    from app.services.news_sources import update_source

    row = NewsSource(
        source_key='verified-unit-source-2', name='Verified source', kind='rss',
        feed_url='https://feeds.example.org/rss.xml',
        terms_url='https://publisher.example.org/terms',
        verification_status='verified', verification_type='manual',
        verified_at=datetime.now(timezone.utc), terms_reviewed_at=datetime.now(timezone.utc),
        enabled=False, poll_interval_seconds=1800, category='general', keywords=[],
    )

    class Session:
        async def scalar(self, statement):
            return row

    with pytest.raises(AIError) as error:
        await update_source(
            Session(), uuid4(),
            NewsSourcePatch(enabled=True, feed_url='https://other.example.org/feed.xml'),
        )
    assert error.value.code == 'source_not_ready'
    assert row.feed_url == 'https://feeds.example.org/rss.xml' and row.enabled is False


async def test_hotlist_terms_review_can_rebind_current_registry_evidence():
    from app.models import NewsSource
    from app.services.news_hotlists import AdapterEvidence, HotListAdapterRegistry
    from app.services.news_sources import update_source

    timestamp = datetime.now(timezone.utc)

    class Adapter:
        evidence = AdapterEvidence(
            adapter_key='weibo.public.v1', platform_key='weibo', verified_at=timestamp,
            verification_type='public_endpoint', verification_note='Controlled live verification.',
            terms_url='https://weibo.example.test/terms', terms_reviewed_at=timestamp,
        )

        async def collect(self, fetcher):
            raise AssertionError('source editing must not make external requests')

    row = NewsSource(
        source_key='news-hotlist-review', name='Weibo', kind='hotlist', platform_key='weibo',
        terms_url='https://weibo.example.test/terms', terms_reviewed_at=None, enabled=False,
        verification_status='unverified', poll_interval_seconds=1800, category='general', keywords=[],
    )

    class Session:
        async def scalar(self, statement):
            return row

        async def commit(self):
            pass

        async def refresh(self, instance):
            assert instance is row

    registry = HotListAdapterRegistry()
    registry.register(Adapter())
    updated = await update_source(
        Session(), uuid4(), NewsSourcePatch(terms_reviewed=True), registry,
    )
    assert updated.verification_status == 'verified'
    assert updated.adapter_key == 'weibo.public.v1'


def test_item_patch_requires_boolean_favorite():
    with pytest.raises(ValidationError):
        NewsItemPatch.model_validate({})
    with pytest.raises(ValidationError):
        NewsItemPatch.model_validate({'favorite': None})
    with pytest.raises(ValidationError):
        NewsItemPatch.model_validate({'favorite': True, 'unexpected': 'field'})


@pytest.fixture
async def news_studio(migrated_url):
    app = create_app(Settings(database_url=migrated_url, public_origin=ORIGIN))
    password = secrets.token_urlsafe(24)
    async with app.router.lifespan_context(app):
        async with app.state.db.sessions() as session:
            await create_admin(session, 'news-admin', password)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
            response = await client.post('/api/v1/auth/login', json={'username': 'news-admin', 'password': password},
                                         headers={'X-BT-Login': '1', 'Origin': ORIGIN})
            assert response.status_code == 200
            csrf = (await client.get('/api/v1/auth/csrf')).json()['data']['token']
            yield client, {'X-CSRF-Token': csrf}, app.state.db


async def test_source_api_creates_disabled_unverified_records_without_fetching(news_studio):
    client, csrf, db = news_studio
    before = await client.get(BASE + '/sources')
    assert before.status_code == 200
    assert before.json()['data']['items'] == []

    created = await client.post(BASE + '/sources', headers=csrf, json={
        'name': 'Approved test feed',
        'kind': 'rss',
        'feed_url': 'https://feeds.example.org/rss.xml',
        'terms_url': 'https://publisher.example.org/terms',
        'terms_reviewed': True,
    })
    assert created.status_code == 201
    source = created.json()['data']
    assert source['enabled'] is False
    assert source['verification_status'] == 'unverified'
    assert source['verification_type'] is None and source['verified_at'] is None
    assert source['last_success_at'] is None
    assert source['next_crawl_at'] is None
    listing = await client.get(BASE + '/sources')
    assert listing.json()['data']['total'] == 1

    blocked = await client.patch(f"{BASE}/sources/{source['id']}", headers=csrf, json={'enabled': True})
    assert blocked.status_code == 409 and blocked.json()['error']['code'] == 'source_not_ready'

    archived = await client.delete(f"{BASE}/sources/{source['id']}", headers=csrf)
    assert archived.status_code == 204
    assert (await client.get(f"{BASE}/sources/{source['id']}")).status_code == 404
    async with db.sessions() as session:
        from sqlalchemy import func, select
        from app.models import NewsSource
        assert await session.scalar(select(func.count()).select_from(NewsSource)) == 1


async def test_rss_verify_and_manual_collection_are_mocked_and_idempotent(news_studio):
    """Mock HTTP worker integration; this is not a public-feed acceptance test."""
    from types import SimpleNamespace
    from sqlalchemy import select
    from app.models import BackgroundJob, NewsCrawlTask, NewsItem, NewsSource

    client, csrf, db = news_studio
    payload = b"""<rss version='2.0'><channel><title>Test</title><item>
      <guid>stable-1</guid><title>One actual test record</title>
      <link>https://publisher.example.org/story/1</link>
      <pubDate>Tue, 01 Dec 2026 10:30:00 +0800</pubDate>
      <description>Short summary</description>
      <content:encoded xmlns:content='urn:content'>full article is not retained</content:encoded>
    </item></channel></rss>"""

    class StubFetcher:
        calls = 0

        async def fetch(self, url):
            assert url == 'https://feeds.example.org/rss.xml'
            self.calls += 1
            return SimpleNamespace(status_code=200, body=payload, final_url=url)

    stub = StubFetcher()
    # Both the explicit verification route and background consumer use the same mock.
    app = client._transport.app
    # Keep the public API flow deterministic: a periodic poller must not race
    # the manual refresh immediately after activation.
    worker = app.state.news_hotlist_worker
    await worker.close()
    app.state.news_fetcher = stub
    worker.fetcher = stub
    created = await client.post(BASE + '/sources', headers=csrf, json={
        'name': 'Test RSS', 'kind': 'rss',
        'feed_url': 'https://feeds.example.org/rss.xml',
        'terms_url': 'https://publisher.example.org/terms', 'terms_reviewed': True,
    })
    assert created.status_code == 201
    source_id = created.json()['data']['id']

    verified = await client.post(f'{BASE}/sources/{source_id}/verify', headers=csrf)
    assert verified.status_code == 200
    assert verified.json()['data']['verification_status'] == 'verified'
    enabled = await client.patch(f'{BASE}/sources/{source_id}', headers=csrf, json={'enabled': True})
    assert enabled.status_code == 200 and enabled.json()['data']['enabled'] is True

    request_id = str(uuid4())
    queued = await client.post(f'{BASE}/sources/{source_id}/crawl', headers=csrf,
                               json={'request_id': request_id})
    assert queued.status_code == 202
    task_id = queued.json()['data']['id']
    claim, _ = await worker.claim()
    assert claim is not None
    await worker.execute(claim)

    for _ in range(100):
        async with db.sessions() as session:
            task = await session.get(NewsCrawlTask, UUID(task_id))
            if task and task.status in {'succeeded', 'failed', 'cancelled'}:
                break
        await asyncio.sleep(0.05)
    assert task is not None and task.status == 'succeeded'
    assert task.items_seen == 1 and task.items_created == 1

    duplicate_request = await client.post(f'{BASE}/sources/{source_id}/crawl', headers=csrf,
                                          json={'request_id': request_id})
    assert duplicate_request.status_code == 202
    assert duplicate_request.json()['data']['id'] == task_id
    async with db.sessions() as session:
        rows = list((await session.scalars(select(NewsItem).where(NewsItem.source_id == UUID(source_id)))).all())
        job = await session.scalar(select(BackgroundJob).where(BackgroundJob.id == task.background_job_id))
        assert len(rows) == 1
        assert rows[0].summary == 'Short summary'
        assert rows[0].source_native_id == 'stable-1'
        assert job.job_type == 'news.rss' and job.status == 'success'
    assert stub.calls == 2  # one verification HTTP mock + one collection HTTP mock


async def test_source_writes_require_csrf(news_studio):
    client, _, _ = news_studio
    response = await client.post(BASE + '/sources', json={
        'name': 'Blocked feed', 'kind': 'rss', 'feed_url': 'https://feeds.example.org/rss.xml',
    })
    assert response.status_code == 403


async def test_item_favorite_can_be_changed_and_read_back(news_studio):
    client, csrf, db = news_studio
    from app.models import NewsItem, NewsSource

    async with db.sessions() as session:
        source = NewsSource(source_key='news-favorite-test', name='Favorite test', kind='manual')
        session.add(source)
        await session.flush()
        article = NewsItem(source_id=source.id, title='An actual persisted test fixture',
                           source_name_snapshot=source.name)
        session.add(article)
        await session.commit()
        item_id = article.id

    changed = await client.patch(f'{BASE}/items/{item_id}', headers=csrf, json={'favorite': True})
    assert changed.status_code == 200
    assert changed.json()['data']['favorite'] is True
    assert (await client.get(BASE + '/items', params={'favorite': 'true'})).json()['data']['total'] == 1

    restored = await client.patch(f'{BASE}/items/{item_id}', headers=csrf, json={'favorite': False})
    assert restored.status_code == 200
    assert restored.json()['data']['favorite'] is False


async def test_item_favorite_patch_rejects_null_and_missing_item(news_studio):
    client, csrf, _ = news_studio
    assert (await client.patch(f'{BASE}/items/{uuid4()}', headers=csrf, json={'favorite': None})).status_code == 422
    assert (await client.patch(f'{BASE}/items/{uuid4()}', headers=csrf, json={'favorite': True})).status_code == 404


async def test_hotlist_catalog_does_not_claim_unverified_platforms_are_connected(news_studio):
    client, _, _ = news_studio
    response = await client.get(BASE + '/hotlists/platforms')
    assert response.status_code == 200
    platforms = response.json()['data']
    assert {row['platform_key'] for row in platforms} == {
        'weibo', 'douyin', 'zhihu', 'baidu', 'bilibili', 'toutiao',
        'xiaohongshu', 'kuaishou', 'tieba',
    }
    assert all(row['integration_status'] == 'not_integrated' for row in platforms)
    assert all(row['available'] is False and row['adapter_key'] is None for row in platforms)


async def test_manual_hotlist_task_refuses_unintegrated_platform(news_studio):
    client, csrf, _ = news_studio
    created = await client.post(BASE + '/sources', headers=csrf, json={
        'name': 'Unintegrated platform', 'kind': 'hotlist', 'platform_key': 'weibo',
        'terms_url': 'https://weibo.example.test/terms', 'terms_reviewed': True,
    })
    assert created.status_code == 201
    source_id = created.json()['data']['id']
    response = await client.post(
        f'{BASE}/sources/{source_id}/crawl', headers=csrf,
        json={'request_id': str(uuid4())},
    )
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'hotlist_not_integrated'


def test_hotlist_registry_requires_real_verification_and_terms_evidence():
    from app.services.news_hotlists import AdapterEvidence, HotListAdapterRegistry

    class Adapter:
        evidence = AdapterEvidence(
            adapter_key='weibo.public.v1', platform_key='weibo', verified_at=None,
            verification_type=None, verification_note=None, terms_url=None, terms_reviewed_at=None,
        )

        async def collect(self):
            raise AssertionError('registration tests must not make network calls')

    with pytest.raises(AIError) as error:
        HotListAdapterRegistry().register(Adapter())
    assert error.value.code == 'hotlist_adapter_unverified'


def test_empty_hotlist_registry_reports_all_candidates_as_not_integrated():
    from app.services.news_hotlists import HotListAdapterRegistry

    rows = HotListAdapterRegistry().catalog()
    assert len(rows) == 9
    assert all(row['integration_status'] == 'not_integrated' for row in rows)
    assert all(row['available'] is False for row in rows)


def test_hotlist_source_must_be_bound_to_the_exact_verified_adapter_and_terms():
    from app.models import NewsSource
    from app.services.news_hotlist_jobs import source_adapter_error
    from app.services.news_hotlists import AdapterEvidence

    timestamp = datetime.now(timezone.utc)
    evidence = AdapterEvidence(
        adapter_key='weibo.public.v1', platform_key='weibo', verified_at=timestamp,
        verification_type='public_endpoint', verification_note='Verified in controlled live test.',
        terms_url='https://weibo.example.test/terms', terms_reviewed_at=timestamp,
    )
    adapter = SimpleNamespace(evidence=evidence)
    source = NewsSource(
        kind='hotlist', platform_key='weibo', adapter_key=evidence.adapter_key, enabled=True,
        deleted_at=None, verification_status='verified', verification_type=evidence.verification_type,
        verified_at=timestamp, verification_note=evidence.verification_note, terms_url=evidence.terms_url,
        terms_reviewed_at=timestamp,
    )
    assert source_adapter_error(source, adapter) is None

    source.enabled = False
    assert source_adapter_error(source, adapter).code == 'source_not_ready'
    source.enabled = True
    source.terms_url = 'https://different.example.test/terms'
    assert source_adapter_error(source, adapter).code == 'source_not_ready'


async def test_hotlist_source_creation_copies_only_matching_registry_evidence():
    from app.services.news_hotlists import AdapterEvidence, HotListAdapterRegistry
    from app.services.news_sources import create_source

    verified = datetime.now(timezone.utc)

    class Adapter:
        evidence = AdapterEvidence(
            adapter_key='weibo.public.v1', platform_key='weibo', verified_at=verified,
            verification_type='public_endpoint', verification_note='Controlled live verification.',
            terms_url='https://weibo.example.test/terms', terms_reviewed_at=verified,
        )

        async def collect(self, fetcher):
            raise AssertionError('source creation must not call external services')

    class Session:
        def add(self, row):
            self.row = row

        async def commit(self):
            pass

        async def refresh(self, row):
            assert row is self.row

    registry = HotListAdapterRegistry()
    registry.register(Adapter())
    matching = await create_source(Session(), NewsSourceCreate(
        name='Verified test platform', kind='hotlist', platform_key='weibo',
        terms_url='https://weibo.example.test/terms', terms_reviewed=True,
    ), registry)
    assert matching.verification_status == 'verified'
    assert matching.adapter_key == 'weibo.public.v1'
    assert matching.enabled is False

    mismatched = await create_source(Session(), NewsSourceCreate(
        name='Unmatched terms source', kind='hotlist', platform_key='weibo',
        terms_url='https://elsewhere.example.test/terms', terms_reviewed=True,
    ), registry)
    assert mismatched.verification_status == 'unverified'
    assert mismatched.adapter_key is None and mismatched.enabled is False


async def test_hotlist_catalog_endpoint_reads_runtime_registry_without_external_data():
    from app.api.news import hotlist_platforms
    from app.services.news_hotlists import HotListAdapterRegistry

    request = SimpleNamespace(app=SimpleNamespace(
        state=SimpleNamespace(news_hotlists=HotListAdapterRegistry()),
    ))
    class EmptySession:
        async def scalars(self, statement):
            return []

    result = await hotlist_platforms(request, EmptySession())

    assert len(result['data']) == 9
    assert all(platform['integration_status'] == 'not_integrated' for platform in result['data'])


def test_hotlist_registry_exposes_only_adapter_with_reviewed_evidence():
    from app.services.news_hotlists import AdapterEvidence, HotListAdapterRegistry

    verified = datetime.now(timezone.utc)

    class Adapter:
        evidence = AdapterEvidence(
            adapter_key='weibo.public.v1', platform_key='weibo', verified_at=verified,
            verification_type='public_endpoint',
            verification_note='Unit-test-only evidence fixture; not a production integration.',
            terms_url='https://weibo.example.test/terms', terms_reviewed_at=verified,
        )

        async def collect(self):
            raise AssertionError('catalog access must not make network calls')

    registry = HotListAdapterRegistry()
    registry.register(Adapter())
    rows = {row['platform_key']: row for row in registry.catalog()}
    assert rows['weibo']['integration_status'] == 'integrated'
    assert rows['weibo']['available'] is True
    assert rows['weibo']['adapter_key'] == 'weibo.public.v1'
    assert rows['douyin']['integration_status'] == 'not_integrated'
    assert rows['douyin']['available'] is False


@pytest.mark.parametrize('entries', [
    [],
    [HotListEntry('daily', 0, 'title')],
    [
        HotListEntry('daily', 1, 'first'),
        HotListEntry('daily', 1, 'duplicate rank'),
    ],
    [HotListEntry('daily', 1, 'bad link', 'http://user:secret@example.org/a')],
    [HotListEntry('daily', 1, 'local link', 'http://127.0.0.1/admin')],
    [HotListEntry('daily', 1, 'bad heat', heat_value='NaN')],
])
def test_hotlist_adapter_payload_is_validated_before_persistence(entries):
    with pytest.raises(AIError) as error:
        validate_entries(entries)
    assert error.value.code == 'hotlist_payload_invalid'
