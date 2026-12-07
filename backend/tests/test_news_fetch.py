import httpcore
import pytest

from app.services.news_fetch import SafeNewsFetcher, _PinnedAnyIOBackend
from app.services.provider_keys import AIError


class ScriptedStream:
    def __init__(self, response: bytes, peer_host: str, peer_port: int):
        self.response = response
        self.peer = (peer_host, peer_port)
        self.request = bytearray()
        self.closed = False
        self.tls_names = []

    async def read(self, max_bytes, timeout=None):
        chunk, self.response = self.response[:max_bytes], self.response[max_bytes:]
        return chunk

    async def write(self, buffer, timeout=None):
        self.request.extend(buffer)

    async def aclose(self):
        self.closed = True

    async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        self.tls_names.append(server_hostname)
        return self

    def get_extra_info(self, info):
        return self.peer if info == 'server_addr' else None


class ScriptedBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, responses, *, peer_override=None):
        self.responses = list(responses)
        self.peer_override = peer_override
        self.connections = []
        self.streams = []

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.connections.append((host, port))
        if not self.responses:
            raise AssertionError('unexpected outbound connection')
        stream = ScriptedStream(self.responses.pop(0), self.peer_override or host, port)
        self.streams.append(stream)
        return stream

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise AssertionError('Unix sockets must remain disabled')

    async def sleep(self, seconds):
        return None


def http_response(status=200, headers=(), body=b''):
    phrases = {200: b'OK', 302: b'Found'}
    fields = [(b'Connection', b'close'), *headers]
    if body and not any(key.lower() == b'content-length' for key, _ in fields):
        fields.append((b'Content-Length', str(len(body)).encode()))
    return (b'HTTP/1.1 ' + str(status).encode() + b' ' + phrases.get(status, b'Error') + b'\r\n'
            + b''.join(key + b': ' + value + b'\r\n' for key, value in fields)
            + b'\r\n' + body)


def make_fetcher(responses, *, addresses=None, peer_override=None, max_body_bytes=1024):
    calls = []

    async def resolve(host, port):
        calls.append((host, port))
        if addresses is not None:
            return addresses(host, port) if callable(addresses) else addresses
        return ['93.184.216.34']

    lower_backend = ScriptedBackend(responses, peer_override=peer_override)
    pinned_backend = _PinnedAnyIOBackend(lower_backend)
    return SafeNewsFetcher(resolver=resolve, network_backend=pinned_backend,
                           max_body_bytes=max_body_bytes), calls, lower_backend


async def test_fetcher_pins_dns_result_and_reads_bounded_anonymous_response():
    body = b'<rss><channel><item><title>Live parser input</title></item></channel></rss>'
    fetcher, dns_calls, backend = make_fetcher([http_response(200, [(b'Content-Type', b'application/rss+xml')], body)])

    result = await fetcher.fetch('http://news.example.com/新闻?term=热度')

    assert result.status_code == 200 and result.body == body
    assert result.headers['content-type'] == 'application/rss+xml'
    assert dns_calls == [('news.example.com', 80)]
    assert backend.connections == [('93.184.216.34', 80)]
    assert b'accept-encoding: identity' in bytes(backend.streams[0].request).lower()
    assert b'authorization:' not in bytes(backend.streams[0].request).lower()
    assert b'%E6%96%B0%E9%97%BB?term=%E7%83%AD%E5%BA%A6' in bytes(backend.streams[0].request)


async def test_each_redirect_is_resolved_and_pinned_again_with_original_tls_hostname():
    first = http_response(302, [(b'Location', b'https://cdn.example.com/feed')])
    second = http_response(200, body=b'feed')
    fetcher, dns_calls, backend = make_fetcher(
        [first, second], addresses=lambda host, port: ['93.184.216.34' if host == 'news.example.com' else '1.1.1.1'],
    )

    result = await fetcher.fetch('http://news.example.com/start')

    assert result.final_url == 'https://cdn.example.com/feed'
    assert result.redirects == 1 and result.body == b'feed'
    assert dns_calls == [('news.example.com', 80), ('cdn.example.com', 443)]
    assert backend.connections == [('93.184.216.34', 80), ('1.1.1.1', 443)]
    assert backend.streams[1].tls_names == ['cdn.example.com']


async def test_mixed_public_and_private_dns_answer_is_rejected_before_connect():
    fetcher, _, backend = make_fetcher([http_response()], addresses=['93.184.216.34', '10.1.2.3'])

    with pytest.raises(AIError) as error:
        await fetcher.fetch('http://news.example.com/feed')

    assert error.value.code == 'news_dns_unsafe'
    assert backend.connections == []


@pytest.mark.parametrize('address', [
    '127.0.0.1', '10.0.0.1', '169.254.169.254', '100.100.100.200',
    '::1', 'fc00::1', 'fe80::1', 'ff02::1', '192.0.2.1', '2001:db8::1',
])
async def test_dns_screening_rejects_private_metadata_multicast_and_reserved_ips(address):
    fetcher, _, backend = make_fetcher([http_response()], addresses=[address])

    with pytest.raises(AIError) as error:
        await fetcher.fetch('http://news.example.com/feed')

    assert error.value.code == 'news_dns_unsafe'
    assert backend.connections == []


async def test_redirect_to_loopback_is_rejected_without_second_request():
    fetcher, _, backend = make_fetcher([http_response(302, [(b'Location', b'http://127.0.0.1/admin')])])

    with pytest.raises(AIError) as error:
        await fetcher.fetch('http://news.example.com/feed')

    assert error.value.code == 'invalid_source_url'
    assert len(backend.connections) == 1


async def test_nonfollowing_request_returns_redirect_without_resolving_target():
    fetcher, dns, backend = make_fetcher([http_response(302, [(b'Location', b'http://127.0.0.1/admin')])])
    result = await fetcher.fetch('https://news.example.com/story', follow_redirects=False)
    assert result.status_code == 302 and result.headers['location'] == 'http://127.0.0.1/admin'
    assert dns == [('news.example.com', 443)] and len(backend.connections) == 1


async def test_ambiguous_duplicate_redirect_locations_are_rejected():
    response = http_response(302, [(b'Location', b'/one'), (b'Location', b'/two')])
    fetcher, _, backend = make_fetcher([response])

    with pytest.raises(AIError) as error:
        await fetcher.fetch('http://news.example.com/feed')

    assert error.value.code == 'news_redirect_rejected'
    assert len(backend.connections) == 1


async def test_compressed_response_is_rejected_before_body_processing():
    fetcher, _, _ = make_fetcher([http_response(200, [(b'Content-Encoding', b'gzip')], b'not decompressed')])

    with pytest.raises(AIError) as error:
        await fetcher.fetch('http://news.example.com/feed')

    assert error.value.code == 'news_compression_rejected'


async def test_unsupported_transfer_coding_is_rejected():
    fetcher, _, _ = make_fetcher([http_response(200, [(b'Transfer-Encoding', b'gzip')])])

    with pytest.raises(AIError):
        await fetcher.fetch('http://news.example.com/feed')


async def test_content_length_limit_is_checked_before_consuming_response_body():
    fetcher, _, _ = make_fetcher(
        [http_response(200, [(b'Content-Length', b'5000')], b'')], max_body_bytes=1024,
    )

    with pytest.raises(AIError) as error:
        await fetcher.fetch('http://news.example.com/feed')

    assert error.value.code == 'news_body_too_large'


async def test_unannounced_large_body_is_rejected_during_streaming():
    fetcher, _, _ = make_fetcher([http_response(200, body=b'0123456789')], max_body_bytes=4)

    with pytest.raises(AIError) as error:
        await fetcher.fetch('http://news.example.com/feed')

    assert error.value.code == 'news_body_too_large'


async def test_connected_peer_must_equal_pinned_public_ip():
    fetcher, _, backend = make_fetcher([http_response()], peer_override='1.1.1.1')

    with pytest.raises(AIError) as error:
        await fetcher.fetch('http://news.example.com/feed')

    assert error.value.code == 'news_fetch_failed'
    assert backend.streams[0].closed is True


@pytest.mark.parametrize('url', [
    'http://localhost/feed',
    'http://169.254.169.254/latest/meta-data',
    'http://metadata.google.internal/feed',
    'https://news.example.com:8443/feed',
    'https://user:pass@news.example.com/feed',
    'https://news.example.com/feed?access_token=private',
])
async def test_fetcher_rejects_unsafe_url_before_dns(url):
    fetcher, dns_calls, backend = make_fetcher([http_response()])

    with pytest.raises(AIError):
        await fetcher.fetch(url)

    assert dns_calls == [] and backend.connections == []
