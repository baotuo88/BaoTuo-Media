from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.models import NewsSource
from app.services.news_feed_parser import parse_feed
from app.services.news_feeds import matches_keywords, verify_rss_source
from app.services.news_hotlist_jobs import source_crawl_error
from app.services.provider_keys import AIError


FEED = b"<rss><channel><title>Publisher</title></channel></rss>"


class StubFetcher:
    def __init__(self, response=None):
        self.response = response or SimpleNamespace(status_code=200, body=FEED)
        self.calls = []

    async def fetch(self, url):
        self.calls.append(url)
        return self.response


def rss_source(**overrides):
    values = dict(
        id=uuid4(), source_key="rss-source-test", name="RSS Test", kind="rss",
        feed_url="https://feeds.example.org/feed.xml", terms_url="https://publisher.example.org/terms",
        terms_reviewed_at=datetime(2026, 12, 1, tzinfo=timezone.utc), enabled=False,
        verification_status="unverified", verification_type=None, verified_at=None,
        verification_note=None, deleted_at=None, safe_error_code=None,
    )
    values.update(overrides)
    return NewsSource(**values)


class FakeSession:
    def __init__(self, source, *, mutate_on_refresh=None):
        self.source = source
        self.mutate_on_refresh = mutate_on_refresh
        self.committed = False
        self.refreshed = False

    async def scalar(self, statement):
        return self.source

    async def commit(self):
        self.committed = True

    async def refresh(self, instance, **kwargs):
        assert instance is self.source and kwargs in ({}, {"with_for_update": True})
        if kwargs:
            self.refreshed = True
        if kwargs and self.mutate_on_refresh:
            self.mutate_on_refresh(self.source)


async def test_feed_verification_requires_admin_terms_review_before_fetch():
    source = rss_source(terms_url=None, terms_reviewed_at=None)
    fetcher = StubFetcher()
    db = FakeSession(source)

    with pytest.raises(AIError) as error:
        await verify_rss_source(db, source.id, fetcher)

    assert error.value.code == "terms_required"
    assert fetcher.calls == [] and not db.committed


async def test_feed_verification_records_live_format_evidence_but_keeps_source_disabled():
    source = rss_source()
    fetcher = StubFetcher()
    db = FakeSession(source)

    verified = await verify_rss_source(db, source.id, fetcher)

    assert verified is source
    assert source.verification_status == "verified"
    assert source.verification_type == "rss_live"
    assert source.verified_at is not None and source.verified_at.tzinfo is not None
    assert source.enabled is False
    assert db.committed and db.refreshed
    assert fetcher.calls == [source.feed_url]


async def test_feed_verification_does_not_bind_evidence_to_a_changed_url():
    source = rss_source()
    db = FakeSession(source, mutate_on_refresh=lambda row: setattr(row, "feed_url", "https://other.example.org/feed"))

    with pytest.raises(AIError) as error:
        await verify_rss_source(db, source.id, StubFetcher())

    assert error.value.code == "source_changed_during_verification"
    assert source.verification_status == "unverified"
    assert not db.committed


def test_rss_worker_gate_requires_verified_enabled_source_and_terms():
    ready = rss_source(
        enabled=True, verification_status="verified", verification_type="rss_live",
        verified_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )
    worker = SimpleNamespace(registry=SimpleNamespace(get=lambda _: None))

    assert source_crawl_error(ready, worker) is None
    assert source_crawl_error(rss_source(verification_status="verified", verification_type="rss_live"), worker).code == "source_not_ready"


def test_keywords_match_any_literal_title_or_summary_with_unicode_normalization():
    item = parse_feed('<rss><channel><item><title>ＡＩ 新闻</title><description>科技趋势</description></item></channel></rss>'.encode()).items[0]
    assert matches_keywords(item, [])
    assert matches_keywords(item, ['unknown', 'ai'])
    assert matches_keywords(item, ['科技'])
    assert not matches_keywords(item, ['.*'])
    assert not matches_keywords(item, ['财经'])
