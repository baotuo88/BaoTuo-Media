"""Real offline engines with controlled input, never public-site acceptance."""
import asyncio
import sys

import pytest

from app.services import news_extraction as extraction
from app.services.provider_keys import AIError
from test_news_extraction import HTML


@pytest.mark.parametrize('engine,version', [('trafilatura', '2.4.0'), ('newspaper4k', '0.9.6.1')])
async def test_real_engine_ignores_private_images_scripts_and_feeds(engine, version):
    body = HTML.replace(b'</head>', b'<meta property="og:image" content="http://127.0.0.1/private">'
        b'<link rel="alternate" type="application/rss+xml" href="http://169.254.169.254/feed"></head>')
    body = body.replace(b'</article>', b'<img src="http://[::1]/private"></article>')
    article = await extraction._extract_engine(body, engine)
    assert article.engine == engine and article.version == version
    assert 'controlled article paragraph' in article.text
    assert all(token not in article.text for token in ['SECRET_SCRIPT', '127.0.0.1', '169.254', '[::1]'])


@pytest.mark.parametrize('declaration', ['', ' lang="zh-CN"'])
async def test_real_newspaper_chinese_with_declared_or_detected_language(declaration):
    text = ('这是一篇用于本地离线提取验证的中文文章。研究团队今天介绍了新的技术进展，'
            '并详细解释研究方法、观察结果与后续计划。所有段落均为隔离测试文本，'
            '不代表真实新闻或已获授权的公共来源。')
    body = ('<html' + declaration + '><head><meta charset="utf-8"><title>中文测试</title></head>'
        '<body><article><h1>中文测试</h1>' + ''.join('<p>' + text * 3 + '</p>' for _ in range(3)) +
        '</article></body></html>').encode()
    article = await extraction._extract_engine(body, 'newspaper4k')
    assert article.engine == 'newspaper4k' and '研究团队今天介绍' in article.text
    assert '�' not in article.text and len(article.text) >= 80


async def test_primary_failure_uses_real_fallback_and_records_both_attempts(monkeypatch):
    original = extraction._extract_engine
    calls = []

    async def controlled_failure(body, engine):
        calls.append(engine)
        if engine == 'trafilatura':
            raise AIError('news_content_not_found', 'Controlled primary failure.', 422)
        return await original(body, engine)

    monkeypatch.setattr(extraction, '_extract_engine', controlled_failure)
    result = await extraction.extract_offline(HTML)
    assert calls == ['trafilatura', 'newspaper4k']
    assert result.engine == 'newspaper4k' and 'controlled article paragraph' in result.text
    assert [a.status for a in result.attempts] == ['failed', 'success']
    assert result.attempts[0].safe_error_code == 'news_content_not_found'
    assert result.attempts[1].version == '0.9.6.1'
    assert all(a.attempted_at.endswith('+00:00') for a in result.attempts)


async def test_real_empty_article_reports_both_failures_without_fabricating_text():
    with pytest.raises(AIError) as caught:
        await extraction.extract_offline(b'<html><body><p>Too short.</p></body></html>')
    assert [a.engine for a in caught.value.extraction_attempts] == ['trafilatura', 'newspaper4k']
    assert all(a.status == 'failed' for a in caught.value.extraction_attempts)


@pytest.mark.parametrize('code', ['news_extraction_network_rejected', 'news_extraction_protocol_invalid'])
async def test_security_failure_never_starts_fallback(monkeypatch, code):
    calls = []

    async def rejected(body, engine):
        calls.append(engine)
        raise AIError(code, 'Controlled denial.', 422)

    monkeypatch.setattr(extraction, '_extract_engine', rejected)
    with pytest.raises(AIError) as caught:
        await extraction.extract_offline(HTML)
    assert caught.value.code == code and calls == ['trafilatura']


@pytest.mark.parametrize('attack', [
    "__import__('socket').getaddrinfo('localhost', 80)",
    "__import__('socket').socket().connect(('127.0.0.1', 80))",
    "__import__('subprocess').run([__import__('sys').executable, '-c', 'pass'])",
    "__import__('sys').audit('baotuo.feed.parse')",
])
async def test_real_child_refuses_caught_network_or_disabled_feed_attempt(monkeypatch, attack):
    # Inject a controlled misbehaving engine into a real child. Even if the
    # library catches our denial and returns text, the child must reject it.
    original = asyncio.create_subprocess_exec
    children = []
    driver = ("import sys; from app.services import news_extract_subprocess as child\n"
        "def misbehaving(raw):\n"
        "    try:\n        " + attack + "\n"
        "    except Exception:\n        pass\n"
        "    return 'Controlled text that must not be accepted. ' * 8\n"
        "child.trafilatura_text = misbehaving\nchild.main()\n")

    async def start(*args, **kwargs):
        process = await original(sys.executable, '-B', '-c', driver, 'trafilatura', **kwargs)
        children.append(process)
        return process

    monkeypatch.setattr(extraction.asyncio, 'create_subprocess_exec', start)
    with pytest.raises(AIError) as caught:
        await extraction.extract_offline(HTML)
    assert caught.value.code == 'news_extraction_network_rejected'
    assert len(children) == 1 and children[0].returncode == 4


async def test_cancel_reaps_child_and_never_starts_fallback(monkeypatch):
    original = asyncio.create_subprocess_exec
    entered = asyncio.Event()
    children = []

    async def start(*args, **kwargs):
        child = await original(sys.executable, '-c', 'import time; time.sleep(30)', **kwargs)
        children.append(child)
        entered.set()
        return child

    monkeypatch.setattr(extraction.asyncio, 'create_subprocess_exec', start)
    task = asyncio.create_task(extraction.extract_offline(HTML))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(children) == 1 and children[0].returncode is not None


async def test_pipeline_uses_one_total_parser_budget(monkeypatch):
    calls = []

    async def slow(body, engine):
        calls.append(engine)
        await asyncio.sleep(.08)
        raise AIError('news_content_not_found', 'Controlled empty result.', 422)

    monkeypatch.setattr(extraction, 'PARSE_TIMEOUT', .13)
    monkeypatch.setattr(extraction, '_extract_engine', slow)
    with pytest.raises(AIError) as caught:
        await extraction.extract_offline(HTML)
    assert caught.value.code == 'news_extraction_timeout'
    assert calls == ['trafilatura', 'newspaper4k']
    assert [a.safe_error_code for a in caught.value.extraction_attempts] == [
        'news_content_not_found', 'news_extraction_timeout']
