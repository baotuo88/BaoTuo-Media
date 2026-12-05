"""Only create and destroy databases inside a cluster provisioned by this test run."""
import os
import secrets
import shutil
import socket
import subprocess
import sys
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
    subprocess.run([binary, 'start', '-D', data, '-w', '-l', root / 'server.log'], check=True)
    try:
        yield bin_dir, port, password
    finally:
        subprocess.run([binary, 'stop', '-D', data, '-m', 'fast', '-w'], check=True)


@pytest.fixture
def new_database(cluster):
    bin_dir, port, password = cluster
    env = {k: v for k, v in os.environ.items() if not k.startswith('PG')}
    env.update(PGHOST='127.0.0.1', PGPORT=str(port), PGUSER='bt_test', PGPASSWORD=password)

    @contextmanager
    def database(key=None) -> Iterator[str]:
        name = 'bt_test_' + (key or uuid4()).hex
        subprocess.run([bin_dir / 'createdb', '--maintenance-db=postgres', name], env=env, check=True)
        try:
            yield f'postgresql+asyncpg://bt_test:{password}@127.0.0.1:{port}/{name}'
        finally:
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
