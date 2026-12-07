"""Bounded outbound HTTP for news sources, with DNS-to-socket pinning.

This module deliberately does not follow redirects automatically, use ambient
proxy settings, accept caller-supplied headers, or decompress response bodies.
Every hop is independently resolved, screened, and connected to the exact IP
that was screened.
"""
from __future__ import annotations

import asyncio
import contextvars
import ipaddress
import socket
import ssl
import weakref
from dataclasses import dataclass
from typing import Awaitable, Callable, Sequence
from urllib.parse import SplitResult, quote, urljoin, urlsplit

import httpcore

from app.services.news_sources import validate_feed_url
from app.services.provider_keys import AIError

MAX_URL_LENGTH = 2048
MAX_HEADER_BYTES = 32 * 1024
MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_REDIRECTS = 3
TOTAL_TIMEOUT_SECONDS = 15.0
CONNECT_TIMEOUT_SECONDS = 5.0
READ_TIMEOUT_SECONDS = 5.0
_REDIRECTS = {301, 302, 303, 307, 308}
_LOCAL_SUFFIXES = ('.localhost', '.local', '.internal', '.lan', '.home.arpa', '.test', '.example', '.invalid')
_BLOCKED_HOSTS = {'localhost', 'metadata', 'metadata.google.internal', 'instance-data'}
_DNSResolver = Callable[[str, int], Awaitable[Sequence[str]]]


@dataclass(frozen=True, slots=True)
class _Target:
    host: str
    port: int
    address: ipaddress.IPv4Address | ipaddress.IPv6Address


@dataclass(frozen=True, slots=True)
class SafeFetchResponse:
    status_code: int
    headers: dict[str, str]
    body: bytes
    final_url: str
    redirects: int


async def _system_resolve(host: str, port: int) -> Sequence[str]:
    loop = asyncio.get_running_loop()
    try:
        rows = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, asyncio.TimeoutError):
        raise AIError('news_dns_failed', '新闻来源域名解析失败。', 502) from None
    return tuple(dict.fromkeys(row[4][0] for row in rows))


def _parse_public_url(value: str) -> tuple[SplitResult, str, int]:
    if (not isinstance(value, str) or not value or len(value) > MAX_URL_LENGTH
            or any(char.isspace() or ord(char) < 0x20 or ord(char) == 0x7f for char in value)):
        raise AIError('news_url_invalid', '新闻来源地址长度不合法。', 422)
    # Static source validation rejects credentials, IP literals, local-looking
    # names, unusual ports, and credential-bearing query parameters. It never
    # makes or authorizes a network request by itself.
    validate_feed_url(value)
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme.lower() == 'https' else 80)
    except ValueError:
        raise AIError('news_url_invalid', '新闻来源地址格式不合法。', 422) from None
    if not host:
        raise AIError('news_url_invalid', '新闻来源地址缺少主机名。', 422)
    try:
        ascii_host = host.rstrip('.').encode('idna').decode('ascii').lower()
    except UnicodeError:
        raise AIError('news_url_invalid', '新闻来源域名格式不合法。', 422) from None
    if (ascii_host in _BLOCKED_HOSTS or ascii_host.endswith(_LOCAL_SUFFIXES)
            or any(label in {'metadata', 'instance-data'} for label in ascii_host.split('.'))):
        raise AIError('news_url_private', '新闻来源地址不能指向本机或云服务元数据地址。', 422)
    if (parsed.scheme.lower() not in {'http', 'https'}
            or port not in ({80} if parsed.scheme.lower() == 'http' else {443})
            or parsed.username is not None or parsed.password is not None or parsed.fragment):
        raise AIError('news_url_invalid', '新闻来源只允许标准端口上的 HTTP(S) 地址。', 422)
    return parsed, ascii_host, port


def _public_ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    if not isinstance(value, str):
        raise AIError('news_dns_unsafe', '新闻来源解析到了不允许的网络地址。', 502)
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        raise AIError('news_dns_unsafe', '新闻来源解析到了不允许的网络地址。', 502) from None
    if (not address.is_global or address.is_private or address.is_loopback
            or address.is_link_local or address.is_multicast or address.is_reserved
            or address.is_unspecified
            or (isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None)):
        raise AIError('news_dns_unsafe', '新闻来源解析到了不允许的网络地址。', 502)
    return address


class _PinnedAnyIOBackend(httpcore.AsyncNetworkBackend):
    """Connect to screened IP literals while HTTPCore retains the host for TLS SNI."""

    def __init__(self, delegate=None) -> None:
        self._delegate = delegate or httpcore.AnyIOBackend()
        self._target: contextvars.ContextVar[_Target | None] = contextvars.ContextVar(
            'news_pinned_target', default=None
        )

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        target = self._target.get()
        if target is None or host.casefold() != target.host or port != target.port:
            raise httpcore.ConnectError('Unpinned outbound connection blocked')
        # Passing an IP literal to the network backend avoids a second DNS lookup.
        stream = await self._delegate.connect_tcp(
            str(target.address), port, timeout=timeout, local_address=local_address,
            socket_options=socket_options,
        )
        peer = stream.get_extra_info('server_addr')
        try:
            peer_ip = ipaddress.ip_address(peer[0]) if isinstance(peer, tuple) and peer else None
            peer_port = peer[1] if isinstance(peer, tuple) and len(peer) > 1 else None
        except (TypeError, ValueError):
            peer_ip, peer_port = None, None
        if peer_ip != target.address or peer_port != target.port:
            await stream.aclose()
            raise httpcore.ConnectError('Connected peer did not match screened IP')
        return stream

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise httpcore.ConnectError('Unix sockets are disabled for news fetching')

    async def sleep(self, seconds):
        await self._delegate.sleep(seconds)


def _header_values(headers, name: bytes) -> list[bytes]:
    return [value for key, value in headers if key.lower() == name]


def _bounded_headers(headers: list[tuple[bytes, bytes]]) -> dict[str, str]:
    if sum(len(key) + len(value) + 4 for key, value in headers) > MAX_HEADER_BYTES:
        raise AIError('news_headers_too_large', '新闻来源响应头超过限制。', 502)
    result: dict[str, str] = {}
    for key, value in headers:
        name = key.decode('ascii', 'ignore').lower()
        if name in {'content-type', 'content-length', 'content-encoding', 'etag', 'last-modified'}:
            decoded = value.decode('latin-1', 'replace').strip()
            if name in result and result[name] != decoded:
                raise AIError('news_headers_invalid', '新闻来源响应头存在冲突。', 502)
            result[name] = decoded
    return result


class SafeNewsFetcher:
    """Small, no-proxy HTTP(S) client for anonymous, bounded feed/API GETs."""

    def __init__(self, *, resolver: _DNSResolver | None = None, network_backend=None,
                 max_body_bytes: int = MAX_BODY_BYTES, max_redirects: int = MAX_REDIRECTS,
                 total_timeout: float = TOTAL_TIMEOUT_SECONDS, max_concurrency: int = 4,
                 per_host_concurrency: int = 1) -> None:
        if not 1 <= max_body_bytes <= MAX_BODY_BYTES or not 0 <= max_redirects <= MAX_REDIRECTS:
            raise ValueError('unsafe news fetch limits')
        if not 1 <= max_concurrency <= 16 or not 1 <= per_host_concurrency <= max_concurrency:
            raise ValueError('unsafe news fetch concurrency')
        self._resolver = resolver or _system_resolve
        self._backend = network_backend or _PinnedAnyIOBackend()
        if not isinstance(self._backend, _PinnedAnyIOBackend):
            raise ValueError('news requests require the DNS-pinned transport')
        self.max_body_bytes = max_body_bytes
        self.max_redirects = max_redirects
        self.total_timeout = total_timeout
        self._global_slots = asyncio.Semaphore(max_concurrency)
        self._per_host_limit = per_host_concurrency
        self._host_slots: weakref.WeakValueDictionary[str, asyncio.Semaphore] = weakref.WeakValueDictionary()
        self._host_slots_lock = asyncio.Lock()

    async def _host_slot(self, host: str) -> asyncio.Semaphore:
        async with self._host_slots_lock:
            return self._host_slots.setdefault(host, asyncio.Semaphore(self._per_host_limit))

    async def _resolve(self, host: str, port: int) -> _Target:
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT_SECONDS):
                addresses = await self._resolver(host, port)
        except TimeoutError:
            raise AIError('news_dns_timeout', '新闻来源域名解析超时。', 504) from None
        except AIError:
            raise
        except Exception:
            raise AIError('news_dns_failed', '新闻来源域名解析失败。', 502) from None
        if not addresses or len(addresses) > 32:
            raise AIError('news_dns_unsafe', '新闻来源域名解析结果不合法。', 502)
        checked = [_public_ip(address) for address in addresses]
        return _Target(host, port, checked[0])

    async def fetch(self, url: str, *, follow_redirects: bool = True) -> SafeFetchResponse:
        current = url
        redirects = 0
        try:
            async with asyncio.timeout(self.total_timeout):
                async with self._global_slots:
                    while True:
                        parsed, host, port = _parse_public_url(current)
                        target = await self._resolve(host, port)
                        host_slot = await self._host_slot(host)
                        async with host_slot:
                            response = await self._request_once(current, parsed, host, port, target)
                        location = _header_values(response[1], b'location')
                        if response[0] in _REDIRECTS and len(location) != 1:
                            raise AIError('news_redirect_rejected', '新闻来源重定向缺少地址或存在歧义。', 502)
                        if response[0] in _REDIRECTS and follow_redirects:
                            if len(location) != 1 or redirects >= self.max_redirects:
                                raise AIError('news_redirect_rejected', '新闻来源重定向缺少地址或超过限制。', 502)
                            next_url = location[0].decode('latin-1').strip()
                            current = urljoin(current, next_url)
                            redirects += 1
                            continue
                        status, raw_headers, body = response
                        headers = _bounded_headers(raw_headers)
                        if status in _REDIRECTS and not follow_redirects:
                            headers['location'] = location[0].decode('latin-1').strip()
                        return SafeFetchResponse(status, headers, body, current, redirects)
        except TimeoutError:
            raise AIError('news_fetch_timeout', '新闻来源请求超时。', 504) from None

    async def _request_once(self, url: str, parsed: SplitResult, host: str, port: int, target: _Target):
        backend = self._backend
        pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl.create_default_context(), max_connections=1,
            max_keepalive_connections=0, keepalive_expiry=0, http1=True, http2=False,
            retries=0, network_backend=backend,
        )
        pin_token = backend._target.set(target)
        core_response = None
        try:
            path = quote(parsed.path or '/', safe="/%:@!$&'()*+,;=-._~")
            if parsed.query:
                path += '?' + quote(parsed.query, safe="/%?:@!$&'()*+,;=-._~")
            normalized_url = f'{parsed.scheme.lower()}://{host}{path}'
            core_request = httpcore.Request(
                'GET', normalized_url,
                headers=[
                    (b'host', host.encode('ascii')),
                    (b'user-agent', b'BaoTuoMedia-NewsFetcher/1.0'),
                    (b'accept', b'application/json, application/atom+xml, application/rss+xml, application/xml, text/xml, */*;q=0.1'),
                    (b'accept-encoding', b'identity'),
                    (b'connection', b'close'),
                ],
                extensions={'timeout': {'connect': CONNECT_TIMEOUT_SECONDS, 'read': READ_TIMEOUT_SECONDS,
                                        'write': CONNECT_TIMEOUT_SECONDS, 'pool': CONNECT_TIMEOUT_SECONDS}},
            )
            core_response = await pool.handle_async_request(core_request)
            headers = list(core_response.headers)
            _bounded_headers(headers)
            if core_response.status in _REDIRECTS:
                return core_response.status, headers, b''
            encodings = _header_values(headers, b'content-encoding')
            if any(value.strip().lower() not in (b'', b'identity') for value in encodings):
                raise AIError('news_compression_rejected', '新闻来源压缩响应暂不接受。', 502)
            lengths = _header_values(headers, b'content-length')
            transfer_encodings = _header_values(headers, b'transfer-encoding')
            if transfer_encodings and (len(transfer_encodings) != 1
                    or transfer_encodings[0].strip().lower() != b'chunked' or lengths):
                raise AIError('news_headers_invalid', '新闻来源传输编码不受支持。', 502)
            if lengths:
                if len(set(lengths)) != 1 or not lengths[0].isdigit():
                    raise AIError('news_headers_invalid', '新闻来源响应长度不合法。', 502)
                if int(lengths[0]) > self.max_body_bytes:
                    raise AIError('news_body_too_large', '新闻来源响应超过大小限制。', 413)
            body = bytearray()
            async for chunk in core_response.stream:
                if len(body) + len(chunk) > self.max_body_bytes:
                    raise AIError('news_body_too_large', '新闻来源响应超过大小限制。', 413)
                body.extend(chunk)
            if lengths and len(body) != int(lengths[0]):
                raise AIError('news_body_incomplete', '新闻来源响应长度不完整。', 502)
            return core_response.status, headers, bytes(body)
        except AIError:
            raise
        except httpcore.TimeoutException:
            raise AIError('news_fetch_timeout', '新闻来源请求超时。', 504) from None
        except (httpcore.NetworkError, httpcore.ProtocolError):
            raise AIError('news_fetch_failed', '新闻来源连接或响应读取失败。', 502) from None
        except Exception:
            raise AIError('news_fetch_failed', '新闻来源请求失败。', 502) from None
        finally:
            try:
                if core_response is not None:
                    try:
                        await core_response.aclose()
                    except Exception:
                        pass
            finally:
                try:
                    try:
                        await pool.aclose()
                    except Exception:
                        pass
                finally:
                    backend._target.reset(pin_token)
