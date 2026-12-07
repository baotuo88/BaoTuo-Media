"""Real offline extractor + controlled HTTP; no public-site acceptance."""
import asyncio
from types import SimpleNamespace

import pytest

from app.services.news_extraction import extract_offline, retrieve_article, screen_html
from app.services.news_feed_parser import parse_feed
from app.services.provider_keys import AIError

TEXT = ('This is an original controlled article paragraph for offline extractor verification. '
        'It contains enough complete sentences to exercise real text extraction. ')
HTML = ('<!doctype html><html><head><title>Controlled article</title></head><body>'
        '<article><h1>Controlled article</h1><p>' + TEXT * 4 + '</p><p>' + TEXT * 3 + '</p></article>'
        '<script>window.SECRET_SCRIPT = true;</script></body></html>').encode()
FEED = b'<rss><channel><item><guid>one</guid><title>Controlled story</title><link>https://publisher.example.org/one</link></item></channel></rss>'


class ArticleFetcher:
    def __init__(self, *, robots=b'User-agent: *\nAllow: /\n', body=HTML, feed=FEED, article_status=200):
        self.calls = []
        self.robots, self.body, self.feed, self.article_status = robots, body, feed, article_status

    async def fetch(self, url, *, follow_redirects=True):
        self.calls.append((url, follow_redirects))
        if url.endswith('/robots.txt'):
            return SimpleNamespace(status_code=200, headers={'content-type': 'text/plain'}, body=self.robots, final_url=url)
        if url.endswith('/rss'):
            return SimpleNamespace(status_code=200, headers={}, body=self.feed, final_url=url)
        return SimpleNamespace(status_code=self.article_status, headers={'content-type': 'text/html'}, body=self.body, final_url=url)


async def test_real_offline_trafilatura_no_subresource_requests():
    body = HTML.replace(b'</article>', b'<img src="http://169.254.169.254/latest/meta-data"></article>')
    result = await extract_offline(body)
    assert result.engine == 'trafilatura' and result.version == '2.4.0'
    assert 'controlled article paragraph' in result.text and 'SECRET_SCRIPT' not in result.text
    assert '169.254' not in result.text and len(result.digest) == 64


@pytest.mark.parametrize('body', [
    b'<form><input type="password"></form>', b'<div class="paywall">text</div>',
    b'<div id="captcha">text</div>',
    '<html><input type="password"></html>'.encode('utf-16'),
    '<html><div class="paywall">limited</div></html>'.encode('utf-32'),
    b'<script type="application/ld+json">{"isAccessibleForFree":false}</script>',
    b'<!DOCTYPE html SYSTEM "http://169.254.169.254/external">',
    b'', b'x' * (2 * 1024 * 1024 + 1),
])
def test_access_or_unsafe_html_is_rejected_before_parse(body):
    with pytest.raises(AIError):
        screen_html(body)


def test_full_feed_content_is_opt_in_and_atom_src_is_never_fetched():
    feed = ('<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>one</id><title>Title</title>'
            '<content type="html">&lt;p&gt;' + TEXT + '&lt;/p&gt;</content></entry></feed>').encode()
    assert parse_feed(feed).items[0].full_content is None
    assert TEXT.strip() in parse_feed(feed, include_full_content=True).items[0].full_content
    external = feed.replace(b'<content type="html">', b'<content type="html" src="http://localhost/private">')
    assert parse_feed(external, include_full_content=True).items[0].full_content is None


async def test_robots_denial_prevents_article_request():
    fetcher = ArticleFetcher(robots=b'User-agent: *\nDisallow: /one\n')
    source = SimpleNamespace(kind='manual', feed_url=None)
    item = SimpleNamespace(canonical_url='https://publisher.example.org/one')
    with pytest.raises(AIError) as exc:
        await retrieve_article(fetcher, source, item)
    assert exc.value.code == 'news_robots_denied'
    assert fetcher.calls == [('https://publisher.example.org/robots.txt', False)]


async def test_redirect_checks_new_origin_robots_before_following():
    class Redirect(ArticleFetcher):
        async def fetch(self, url, *, follow_redirects=True):
            if url == 'https://publisher.example.org/one':
                self.calls.append((url, follow_redirects))
                return SimpleNamespace(status_code=302, body=b'', headers={'location': 'https://other.example.org/private'}, final_url=url)
            if url.startswith('https://other.example.org/'):
                self.calls.append((url, follow_redirects))
                return SimpleNamespace(status_code=200, body=b'User-agent: *\nDisallow: /\n', headers={}, final_url=url)
            return await super().fetch(url, follow_redirects=follow_redirects)
    fetcher = Redirect()
    with pytest.raises(AIError) as exc:
        await retrieve_article(fetcher, SimpleNamespace(kind='manual'),
                               SimpleNamespace(canonical_url='https://publisher.example.org/one'))
    assert exc.value.code == 'news_robots_denied'
    assert fetcher.calls[-1] == ('https://other.example.org/robots.txt', False)
    assert not any(url.endswith('/private') for url, _ in fetcher.calls)


async def test_timeout_kills_real_parser_process(monkeypatch):
    # Force a timeout after starting a child that cannot finish. The real
    # subprocess is terminated, rather than leaving a timed-out parser thread.
    original = asyncio.create_subprocess_exec
    children = []
    async def start(*args, **kwargs):
        import sys
        process = await original(sys.executable, '-c', 'import time; time.sleep(10)', **kwargs)
        children.append(process)
        return process
    monkeypatch.setattr('app.services.news_extraction.asyncio.create_subprocess_exec', start)
    monkeypatch.setattr('app.services.news_extraction.PARSE_TIMEOUT', .2)
    with pytest.raises(AIError) as exc:
        await extract_offline(HTML)
    assert exc.value.code == 'news_extraction_timeout'
    assert children and children[0].returncode is not None
