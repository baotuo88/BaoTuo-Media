import socket
from pathlib import Path
from typing import Annotated

import httpx
import pytest
import yaml
from fastapi import Query
from openapi_spec_validator import validate

from app.core.config import Settings
from app.main import create_app
from app.schemas.common import Page, Pagination, Result


@pytest.fixture
async def client():
    # A reserved, non-listening port makes the unavailable case real and deterministic.
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
        app = create_app(Settings(database_url=f'postgresql+asyncpg://localhost:{port}/unavailable'))

        @app.get('/test-page')
        async def page(params: Annotated[Pagination, Query()]) -> Result[Page[str]]:
            return Result(data=Page(**params.model_dump(), items=[], total=0))

        @app.get('/test-error')
        async def unexpected():
            raise RuntimeError('PRIVATE')

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
                yield client


async def test_startup_and_documentation(client):
    assert (await client.get('/api/docs')).status_code == 200
    assert (await client.get('/api/openapi.json')).status_code == 200


async def test_database_down(client):
    r = await client.get('/api/v1/health')
    assert r.status_code == 503 and r.json()['error']['code'] == 'database_unavailable'
    assert r.headers['x-request-id']


@pytest.mark.parametrize(('path', 'status', 'code'), [('/api/v1/auth/setup', 404, 'http_404'),
                         ('/test-page?page_size=101', 422, 'validation_error'),
                         ('/test-page?page=0', 422, 'validation_error'),
                         ('/test-error', 500, 'internal_error')])
async def test_errors(client, path, status, code):
    r = await client.get(path)
    assert r.status_code == status and r.json()['error']['code'] == code
    assert 'PRIVATE' not in r.text


async def test_pagination(client):
    assert (await client.get('/test-page')).json()['data'] == {'items': [], 'total': 0, 'page': 1, 'page_size': 20}
    assert Pagination(page=3, page_size=5).offset == 10


def test_contracts():
    directory = Path(__file__).resolve().parents[2] / 'api'
    live, planned = [yaml.safe_load((directory / name).read_text('utf-8'))
                     for name in ('openapi.yaml', 'openapi.planned.yaml')]
    validate(live)
    validate(planned)
    assert live == create_app().openapi()
    assert {p for p in live['paths'] if not p.startswith(('/api/v1/writing/','/api/v1/images/','/api/v1/platform/','/api/v1/illustrations/','/api/v1/news/'))} == {'/api/v1/system/simulation-inventory','/api/v1/system/setup','/api/v1/system/preferences','/api/v1/maintenance/status','/api/v1/health', *('/api/v1/auth/' + p for p in ('login', 'logout', 'me', 'csrf')),
                                  *('/api/v1/' + p for p in ('providers', 'providers/{provider_id}', 'providers/{provider_id}/key',
                                    'providers/{provider_id}/test', 'providers/{provider_id}/models', 'models', 'models/{model_id}'))}
    assert {p for p in live['paths'] if p.startswith('/api/v1/illustrations/')} == {
        '/api/v1/illustrations/documents/{id}/plans', '/api/v1/illustrations/plans/{id}'}
    assert {p for p in live['paths'] if p.startswith('/api/v1/news/')} == {
        '/api/v1/news/dashboard',
        '/api/v1/news/sources', '/api/v1/news/sources/{source_id}',
        '/api/v1/news/sources/{source_id}/crawl', '/api/v1/news/sources/{source_id}/verify',
        '/api/v1/news/sources/{source_id}/logs',
        '/api/v1/news/items', '/api/v1/news/items/{item_id}',
        '/api/v1/news/items/{item_id}/content', '/api/v1/news/items/{item_id}/extract',
        '/api/v1/news/content-jobs', '/api/v1/news/content-jobs/{job_id}',
        '/api/v1/news/tasks', '/api/v1/news/tasks/{task_id}/logs', '/api/v1/news/tasks/{task_id}/retry',
        '/api/v1/news/tasks/{task_id}',
        '/api/v1/news/hot-snapshots', '/api/v1/news/hotlists/platforms',
        '/api/v1/news/analyses', '/api/v1/news/analyses/{analysis_id}',
        '/api/v1/news/analyses/{analysis_id}/topics', '/api/v1/news/analyses/{analysis_id}/events', '/api/v1/news/reports',
        '/api/v1/news/items/{item_id}/labels', '/api/v1/news/items/{item_id}/related',
        '/api/v1/news/events', '/api/v1/news/events/{event_id}',
        '/api/v1/news/events/{event_id}/changes', '/api/v1/news/events/{event_id}/items',
        '/api/v1/news/events/{event_id}/merge', '/api/v1/news/events/{event_id}/split',
        '/api/v1/news/topics', '/api/v1/news/topics/{topic_id}', '/api/v1/news/topics/{topic_id}/draft',
        '/api/v1/news/documents/{document_id}/references',
    }
    for name in ('me', 'csrf', 'logout'):
        op = next(iter(live['paths']['/api/v1/auth/' + name].values()))
        assert op['security'] == [{'adminSession': []}]
    for op in live['paths']['/api/v1/system/preferences'].values():
        assert op['security']==[{'adminSession': []}]
    assert len(planned['paths']) == 13 and planned['info']['x-status'] == 'planned'
    for p, ops in live['paths'].items():
        if p.startswith(('/api/v1/writing/','/api/v1/images/','/api/v1/platform/','/api/v1/illustrations/','/api/v1/news/')):
            assert all(op['security']==[{'adminSession': []}] for op in ops.values())
