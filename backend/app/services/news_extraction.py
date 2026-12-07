"""Bounded article retrieval; robots and access controls are fail-closed."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
from importlib.metadata import version
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from app.services.news_feed_parser import parse_feed
from app.services.news_sources import validate_feed_url
from app.services.provider_keys import AIError

MAX_TEXT_CHARS = 100000
PARSE_TIMEOUT = 20
USER_AGENT = 'BaoTuoMedia-NewsFetcher/1.0'
EXTRACTOR_ENGINES = ('trafilatura', 'newspaper4k')
PIPELINE_VERSION = 'baotuo.extract.v2'


def extractor_versions():
    return {name: version(name) for name in (*EXTRACTOR_ENGINES, 'jieba')}


@dataclass(frozen=True)
class ExtractionAttempt:
    engine: str
    version: str
    attempted_at: str
    status: str
    safe_error_code: str | None = None


@dataclass(frozen=True)
class ExtractedArticle:
    text: str
    engine: str
    version: str
    attempts: tuple[ExtractionAttempt, ...] = ()

    @property
    def digest(self):
        return hashlib.sha256(self.text.encode('utf-8')).hexdigest()


def validate_article(result: ExtractedArticle) -> ExtractedArticle:
    if (not isinstance(result.text, str) or not 80 <= len(result.text.strip()) <= MAX_TEXT_CHARS
            or len(result.text.encode('utf-8')) > 400000 or '\x00' in result.text):
        raise AIError('news_content_not_found', '没有提取到符合大小限制的正文。', 422)
    return result


class _AccessGate(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocked = False
        self.in_json = False
        self.json_parts = []
        self.nodes = 0

    def handle_starttag(self, tag, attrs):
        self.nodes += 1
        if self.nodes > 50000:
            raise ValueError('html_complexity')
        values = {k.lower(): (v or '') for k, v in attrs}
        if tag == 'input' and values.get('type', '').lower() == 'password':
            self.blocked = True
        marker = ' '.join(values.get(k, '').lower() for k in ('id', 'class', 'name'))
        if any(x in marker for x in ('captcha', 'cf-chl', 'paywall', 'subscription-wall', 'login-wall')):
            self.blocked = True
        if tag == 'script' and values.get('type', '').lower() == 'application/ld+json':
            self.in_json = True

    def handle_data(self, data):
        if self.in_json:
            self.json_parts.append(data)

    def handle_endtag(self, tag):
        if tag == 'script':
            self.in_json = False


def screen_html(body: bytes):
    if not isinstance(body, bytes) or not body or len(body) > 2 * 1024 * 1024:
        raise AIError('news_content_size_invalid', '网页内容为空或超过大小限制。', 413)
    # This is a conservative access-wall detector, not an authorisation grant.
    if body.startswith((b'\xff\xfe\x00\x00', b'\x00\x00\xfe\xff')):
        encoding = 'utf-32'
    elif body.startswith((b'\xff\xfe', b'\xfe\xff')):
        encoding = 'utf-16'
    elif body.startswith(b'<\x00\x00\x00'):
        encoding = 'utf-32-le'
    elif body.startswith(b'\x00\x00\x00<'):
        encoding = 'utf-32-be'
    elif body.startswith(b'<\x00'):
        encoding = 'utf-16-le'
    elif body.startswith(b'\x00<'):
        encoding = 'utf-16-be'
    else:
        encoding = 'utf-8'
    text = body.decode(encoding, errors='replace')
    if re.search(r'<!\s*(?:ENTITY|DOCTYPE[^>]*\b(?:SYSTEM|PUBLIC)\b)', text, re.I):
        raise AIError('news_html_unsafe', '网页包含不允许的外部声明。', 422)
    gate = _AccessGate()
    try:
        gate.feed(text)
        gate.close()
    except Exception:
        raise AIError('news_html_invalid', '网页内容无法安全检查。', 422) from None
    if gate.blocked or any(re.search(r'"isAccessibleForFree"\s*:\s*(?:false|"false")', part, re.I)
                           for part in gate.json_parts):
        raise AIError('news_access_restricted', '页面存在登录、验证码或付费访问限制，已停止提取。', 422)


async def _extract_engine(body: bytes, engine: str) -> ExtractedArticle:
    if engine not in EXTRACTOR_ENGINES:
        raise ValueError('engine_invalid')
    # Only OS bootstrap variables pass to the child. Provider keys, database
    # credentials, proxy settings and cookies cannot be inherited.
    environment = {key: value for key, value in os.environ.items()
                   if key.upper() in {'SYSTEMROOT', 'WINDIR', 'PATH', 'LANG', 'LC_ALL'}}
    process = await asyncio.create_subprocess_exec(
        sys.executable, '-B', '-m', 'app.services.news_extract_subprocess', engine,
        cwd=str(Path(__file__).resolve().parents[2]), env=environment,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(PARSE_TIMEOUT):
            output, _ = await process.communicate(body)
        if process.returncode == 4:
            raise AIError('news_extraction_network_rejected', '提取器尝试额外网络访问，已停止解析。', 422)
        if process.returncode == 2:
            raise AIError('news_content_not_found', '正文提取器未取得有效正文。', 422)
        if process.returncode:
            raise AIError('news_extraction_failed', '正文提取器未能完成解析。', 422)
        if len(output) > 700000:
            raise ValueError('invalid_output_size')
        parsed = json.loads(output)
        if parsed.get('engine') != engine or parsed.get('version') != version(engine):
            raise ValueError('invalid_extractor')
        return validate_article(ExtractedArticle(parsed['text'], parsed['engine'], parsed['version']))
    except TimeoutError:
        raise AIError('news_extraction_timeout', '正文解析超时，提取进程已终止。', 504) from None
    except (ValueError, KeyError, TypeError):
        raise AIError('news_extraction_protocol_invalid', '正文提取器返回格式无效。', 422) from None
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
        await process.wait()


async def extract_offline(body: bytes) -> ExtractedArticle:
    screen_html(body)
    attempts = []
    versions = extractor_versions()
    try:
        # One budget for the entire chain, including both child imports. A
        # timed-out, cancelled or network-denied engine never starts fallback.
        async with asyncio.timeout(PARSE_TIMEOUT):
            for engine in EXTRACTOR_ENGINES:
                started = datetime.now(timezone.utc).isoformat()
                try:
                    article = await _extract_engine(body, engine)
                except AIError as exc:
                    attempts.append(ExtractionAttempt(engine, versions[engine], started, 'failed', exc.code))
                    exc.extraction_attempts = tuple(attempts)
                    if (engine == EXTRACTOR_ENGINES[-1]
                            or exc.code not in {'news_content_not_found', 'news_extraction_failed'}):
                        raise
                else:
                    attempts.append(ExtractionAttempt(engine, versions[engine], started, 'success'))
                    return replace(article, attempts=tuple(attempts))
    except TimeoutError:
        exc = AIError('news_extraction_timeout', '正文解析超时，提取进程已终止。', 504)
        attempts.append(ExtractionAttempt(engine, versions[engine], started, 'failed', exc.code))
        exc.extraction_attempts = tuple(attempts)
        raise exc from None


async def check_robots(fetcher, url: str):
    validate_feed_url(url)
    parsed = urlsplit(url)
    robots_url = urlunsplit((parsed.scheme, parsed.netloc, '/robots.txt', '', ''))
    response = await fetcher.fetch(robots_url, follow_redirects=False)
    if response.status_code in {404, 410}:
        return
    if response.status_code != 200 or len(response.body) > 128 * 1024:
        raise AIError('news_robots_unavailable', '网站采集规则未能确认，已停止正文请求。', 422)
    parser = RobotFileParser()
    try:
        parser.parse(response.body.decode('utf-8-sig', errors='strict').splitlines())
    except (ValueError, UnicodeError):
        raise AIError('news_robots_invalid', '网站采集规则无法解析。', 422) from None
    if not parser.can_fetch(USER_AGENT, url):
        raise AIError('news_robots_denied', '网站规则不允许采集该正文地址。', 422)
    delay = parser.crawl_delay(USER_AGENT)
    rate = parser.request_rate(USER_AGENT)
    if (delay and delay > 5) or rate:
        # A per-job sleep cannot enforce a longer cross-replica host budget.
        raise AIError('news_robots_rate_unsupported', '网站要求的频率策略尚不支持，请保留原文链接。', 422)
    if delay:
        await asyncio.sleep(delay)


async def retrieve_article(fetcher, source, item, extractor=extract_offline) -> ExtractedArticle:
    if source.kind == 'rss' and source.feed_url:
        # Full text is read only in a separately authorised extraction job;
        # ordinary collection never persists feed full-content elements.
        response = await fetcher.fetch(source.feed_url)
        if response.status_code == 200:
            feed = parse_feed(response.body, base_url=response.final_url, include_full_content=True)
            for entry in feed.items:
                if (entry.native_id == item.source_native_id
                        or (entry.url_hash and entry.url_hash == item.canonical_url_hash)):
                    if entry.full_content:
                        return validate_article(ExtractedArticle(entry.full_content, 'rss_inline', 'baotuo.rss.v1'))
                    break
        elif response.status_code in {401, 403, 429}:
            raise AIError('news_access_restricted', '订阅源拒绝访问，已停止正文请求。', 422)
    if not item.canonical_url:
        raise AIError('news_article_url_missing', '该新闻没有可提取的原文地址。', 422)
    current = item.canonical_url
    for hop in range(4):
        await check_robots(fetcher, current)
        response = await fetcher.fetch(current, follow_redirects=False)
        if response.status_code in {301, 302, 303, 307, 308}:
            if hop == 3 or not response.headers.get('location'):
                raise AIError('news_redirect_rejected', '原文重定向超过限制或地址缺失。', 422)
            current = urljoin(current, response.headers['location'])
            continue
        if response.status_code != 200:
            status = 429 if response.status_code == 429 else 502 if response.status_code >= 500 else 422
            raise AIError('news_article_http_status', '原文未返回成功响应。', status)
        mime = response.headers.get('content-type', '').split(';')[0].strip().lower()
        if mime not in {'text/html', 'application/xhtml+xml'}:
            raise AIError('news_article_type_unsupported', '原文不是受支持的 HTML 网页。', 422)
        screen_html(response.body)
        return validate_article(await extractor(response.body))
    raise AIError('news_redirect_rejected', '原文重定向超过限制。', 422)
