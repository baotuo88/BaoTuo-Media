"""Only create and destroy databases inside a cluster provisioned by this test run."""
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest

BACKEND = Path(__file__).resolve().parents[1]


def pytest_addoption(parser):
    parser.addoption('--require-postgres', action='store_true', help='Fail instead of skipping if PG16 binaries are absent')


def migrate(url: str, *args: str) -> None:
    subprocess.run([sys.executable, '-m', 'alembic', *args], cwd=BACKEND,
                   env={**os.environ, 'DATABASE_URL': url}, check=True)


@pytest.fixture(scope='session')
def cluster(tmp_path_factory, pytestconfig):
    binary = shutil.which('pg_ctl', path=os.getenv('PG16_BIN') or os.getenv('PATH'))
    if not binary or ' 16.' not in subprocess.check_output([binary, '--version'], text=True):
        reason = 'PostgreSQL 16 binaries unavailable; set PG16_BIN for isolated integration tests'
        if pytestconfig.getoption('--require-postgres'):
            pytest.fail(reason)
        pytest.skip(reason)
    bin_dir = Path(binary).parent
    root = tmp_path_factory.mktemp('baotuo_pg16')
    data = root / 'cluster'
    password = secrets.token_hex(24)
    pwfile = root / 'init.pw'
    pwfile.write_text(password + '\n', encoding='ascii')
    pwfile.chmod(0o600)
    try:
        subprocess.run([bin_dir / 'initdb', '-D', data, '-U', 'bt_test', '--encoding=UTF8',
                        '--locale=C', '--auth=scram-sha-256', f'--pwfile={pwfile}'], check=True)
    finally:
        pwfile.unlink()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    with (data / 'postgresql.conf').open('a', encoding='ascii') as conf:
        conf.write(f"\nlisten_addresses = '127.0.0.1'\nport = {port}\nunix_socket_directories = ''\n")
    server = None
    if sys.platform == 'win32':
        # The sandboxed Windows runner may reject pg_ctl's restricted-token
        # child launch (ERROR_PRIVILEGE_NOT_HELD). Start postgres directly as
        # a hidden child instead; the cluster is still isolated to this fixture.
        log = (root / 'server.log').open('w', encoding='utf-8')
        try:
            server = subprocess.Popen(
                [bin_dir / 'postgres.exe', '-D', data],
                cwd=bin_dir, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        finally:
            log.close()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if server.poll() is not None:
                break
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            server.terminate()
            server.wait(timeout=10)
            pytest.fail(f'Isolated PostgreSQL did not become ready; log: {root / "server.log"}')
        if server.poll() is not None:
            pytest.fail(f'Isolated PostgreSQL exited during startup; log: {root / "server.log"}')
    else:
        subprocess.run([binary, 'start', '-D', data, '-w', '-l', root / 'server.log'], check=True)
    try:
        yield bin_dir, port, password
    finally:
        if server is not None:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=10)
        else:
            subprocess.run([binary, 'stop', '-D', data, '-m', 'fast', '-w'], check=True)


@pytest.fixture
def new_database(cluster):
    bin_dir, port, password = cluster
    env = {k: v for k, v in os.environ.items() if not k.startswith('PG')}
    env.update(PGHOST='127.0.0.1', PGPORT=str(port), PGUSER='bt_test', PGPASSWORD=password)
    keep_databases = os.getenv('BT_TEST_KEEP_DATABASES') == '1'

    @contextmanager
    def database(key=None) -> Iterator[str]:
        suffix = (key or uuid4()).hex
        if keep_databases:
            # Some restricted Windows runners cannot signal PostgreSQL's
            # checkpoint process during DROP DATABASE. Keep uniquely named DBs
            # only inside this disposable fixture cluster; the whole cluster is
            # discarded at session end.
            suffix += '_' + uuid4().hex[:8]
        name = 'bt_test_' + suffix
        subprocess.run([bin_dir / 'createdb', '--maintenance-db=postgres', name], env=env, check=True)
        try:
            yield f'postgresql+asyncpg://bt_test:{password}@127.0.0.1:{port}/{name}'
        finally:
            if not keep_databases:
                subprocess.run([bin_dir / 'dropdb', '--maintenance-db=postgres', name], env=env, check=True)

    return database


@pytest.fixture
def migrated_url(new_database):
    with new_database() as url:
        migrate(url, 'upgrade', 'head')
        yield url


@pytest.fixture
def legacy_simulation(monkeypatch):
    """Historical data regression only; production has no simulation enable switch."""
    monkeypatch.setattr('app.services.generation_policy.reject_simulation', lambda: None)
