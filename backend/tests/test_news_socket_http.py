"""Real loopback TCP/TLS fixtures, not public news/platform acceptance.

The transport is given a loopback fixture target directly. Production URL/DNS
screening is not changed. Public endpoints and DNS rebinding need separate tests.
"""
import asyncio
import ipaddress
import ssl
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import httpcore
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from app.services.news_feed_parser import parse_feed
from app.services.news_fetch import SafeNewsFetcher, _PinnedAnyIOBackend, _Target
from app.services.provider_keys import AIError

HOST = 'wire.example.org'
CRLF = bytes((13, 10))
BODY = b'<rss><channel><item><title>Controlled socket fixture</title></item></channel></rss>'


@pytest.fixture
def tls_contexts(tmp_path):
    current = datetime.now(timezone.utc)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Temporary test CA')])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
        .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(current - timedelta(days=1)).not_valid_after(current + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(ca_key, hashes.SHA256()))
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf = (x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, HOST)]))
        .issuer_name(ca_name).public_key(leaf_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(current - timedelta(days=1)).not_valid_after(current + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(ca_key, hashes.SHA256()))
    ca_path, cert_path, key_path = (tmp_path / n for n in ('ca.pem', 'server.pem', 'server.key'))
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    cert_path.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    key_path.chmod(0o600)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert_path, key_path)
    names = []
    server.set_servername_callback(lambda _socket, name, _context: names.append(name))
    client = ssl.create_default_context(cafile=str(ca_path))
    assert client.check_hostname and client.verify_mode == ssl.CERT_REQUIRED
    return server, client, names


@asynccontextmanager
async def socket_server(*, tls=None):
    requests, peers, handlers = [], [], set()

    async def handle(reader, writer):
        task = asyncio.current_task()
        handlers.add(task)
        try:
            request = await reader.readuntil(CRLF + CRLF)
            requests.append(request)
            peers.append(writer.get_extra_info('peername'))
            if request.startswith(b'GET /stall '):
                await asyncio.Event().wait()
            writer.write(CRLF.join((b'HTTP/1.1 200 OK', b'Connection: close',
                b'Content-Type: application/rss+xml', b'Content-Length: ' + str(len(BODY)).encode(), b'', b'')) + BODY)
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), 1)
            except (ConnectionError, ssl.SSLError, TimeoutError):
                pass
            handlers.discard(task)

    server = await asyncio.start_server(handle, '127.0.0.1', 0, ssl=tls)
    port = server.sockets[0].getsockname()[1]
    try:
        yield port, requests, peers
    finally:
        server.close()
        pending = list(handlers)
        for task in pending:
            task.cancel()
        await asyncio.wait_for(asyncio.gather(*pending, return_exceptions=True), 2)
        # Python 3.12+ waits for active transports here. Close handlers first,
        # including the deliberately stalled request, before waiting on server.
        await asyncio.wait_for(server.wait_closed(), 2)


@asynccontextmanager
async def pinned_pool(port, *, host=HOST, context=None):
    backend = _PinnedAnyIOBackend()
    target = _Target(host, port, ipaddress.ip_address('127.0.0.1'))
    token = backend._target.set(target)
    try:
        async with httpcore.AsyncConnectionPool(network_backend=backend,
                ssl_context=context, retries=0, max_keepalive_connections=0) as pool:
            yield pool
    finally:
        backend._target.reset(token)


async def test_real_http_socket_peer_and_rss_bytes():
    async with socket_server() as (port, requests, peers):
        async with pinned_pool(port) as pool:
            response = await pool.request('GET', f'http://{HOST}:{port}/feed',
                headers=[(b'Host', HOST.encode()), (b'Accept-Encoding', b'identity')])
        assert response.status == 200 and response.content == BODY
        assert parse_feed(response.content).items[0].title == 'Controlled socket fixture'
        assert peers and peers[0][0] == '127.0.0.1'
        assert b'Host: ' + HOST.encode() in requests[0]
        assert b'Authorization:' not in requests[0] and b'Cookie:' not in requests[0]


async def test_real_tls_keeps_hostname_sni_and_certificate_validation(tls_contexts):
    server_context, client_context, names = tls_contexts
    async with socket_server(tls=server_context) as (port, requests, _):
        async with pinned_pool(port, context=client_context) as pool:
            response = await pool.request('GET', f'https://{HOST}:{port}/feed', headers=[(b'Host', HOST.encode())])
        assert response.status == 200 and response.content == BODY
        assert names == [HOST] and len(requests) == 1


async def test_real_tls_rejects_wrong_hostname(tls_contexts):
    server_context, client_context, names = tls_contexts
    bad_host = 'wrong.example.org'
    async with socket_server(tls=server_context) as (port, requests, _):
        async with pinned_pool(port, host=bad_host, context=client_context) as pool:
            with pytest.raises(httpcore.ConnectError):
                await pool.request('GET', f'https://{bad_host}:{port}/feed', headers=[(b'Host', bad_host.encode())])
        assert names == [bad_host] and requests == []


async def test_real_tls_rejects_untrusted_certificate(tls_contexts):
    server_context, _, _ = tls_contexts
    async with socket_server(tls=server_context) as (port, requests, _):
        async with pinned_pool(port, context=ssl.create_default_context()) as pool:
            with pytest.raises(httpcore.ConnectError):
                await pool.request('GET', f'https://{HOST}:{port}/feed', headers=[(b'Host', HOST.encode())])
        assert requests == []


async def test_real_socket_read_timeout_does_not_break_next_request():
    async with socket_server() as (port, requests, _):
        async with pinned_pool(port) as pool:
            with pytest.raises(httpcore.ReadTimeout):
                await asyncio.wait_for(pool.request('GET', f'http://{HOST}:{port}/stall', headers=[(b'Host', HOST.encode())],
                    extensions={'timeout': {'read': 0.1}}), 3)
            response = await asyncio.wait_for(pool.request('GET', f'http://{HOST}:{port}/feed', headers=[(b'Host', HOST.encode())]), 3)
        assert response.content == BODY and len(requests) == 2


async def test_production_fetcher_still_rejects_localhost_before_opening_socket():
    async with socket_server() as (port, requests, _):
        fetcher = SafeNewsFetcher()
        for url in (f'http://127.0.0.1:{port}/feed', f'http://localhost:{port}/feed', 'http://169.254.169.254/latest/meta-data'):
            with pytest.raises(AIError):
                await fetcher.fetch(url)
        assert requests == []
