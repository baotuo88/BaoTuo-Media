from contextlib import asynccontextmanager
from uuid import uuid4

import asyncpg
import httpx
import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateIndex, CreateTable

from app.core.config import Settings
from app.db.session import Database
from app.main import create_app
from app.models import AppUser, Base, Document, DocumentVersion, Idea, PlatformDefinition, SocialAccount
from app.repositories.ideas import IdeaRepository
from conftest import BACKEND, migrate


@asynccontextmanager
async def connection(url):
    conn = await asyncpg.connect(url.replace('postgresql+asyncpg:', 'postgresql:', 1))
    try:
        yield conn
    finally:
        await conn.close()


async def catalog(conn):
    # Compare PG's normalized definitions, not just the column count or Python declarations.
    return {
        'columns': await conn.fetch("""
            SELECT table_name, ordinal_position, column_name, udt_name, is_nullable,
                   character_maximum_length, numeric_precision, numeric_scale, datetime_precision, column_default
            FROM information_schema.columns WHERE table_schema='public' AND table_name <> 'alembic_version'
            ORDER BY table_name, ordinal_position"""),
        'constraints': await conn.fetch("""
            SELECT conrelid::regclass::text AS tbl, conname, pg_get_constraintdef(oid) AS def
            FROM pg_constraint WHERE connamespace='public'::regnamespace AND conrelid <> 0
              AND conrelid::regclass::text <> 'alembic_version' ORDER BY tbl, conname"""),
        'indexes': await conn.fetch("""
            SELECT tablename, indexname, indexdef FROM pg_indexes
            WHERE schemaname='public' AND tablename <> 'alembic_version' ORDER BY indexname"""),
    }


async def test_baseline_orm_and_migration(new_database, migrated_url):
    with new_database() as reference, new_database() as orm:
        async with connection(reference) as sql, connection(orm) as model, connection(migrated_url) as target:
            await sql.execute((BACKEND.parent / 'database/schema.sql').read_text('utf-8'))
            await model.execute('CREATE EXTENSION pgcrypto')
            # Test-only independent catalog from ORM DDL. The application always uses Alembic.
            dialect = postgresql.dialect()
            for table in Base.metadata.sorted_tables:
                await model.execute(str(CreateTable(table).compile(dialect=dialect)))
                for index in table.indexes:
                    await model.execute(str(CreateIndex(index).compile(dialect=dialect)))
            expected = await catalog(sql)
            assert len({r['table_name'] for r in expected['columns']}) == 15
            assert sum(r['indexname'].startswith('idx_') for r in expected['indexes']) == 7
            full = await catalog(target)
            assert await catalog(model) == full
            # Verify that downgrading removes only the later catalog extensions.
            migrate(migrated_url,'downgrade','0003_ai_models')
            full = await catalog(target)
            for group, field in [('columns', 'table_name'), ('constraints', 'tbl'), ('indexes', 'tablename')]:
                original = [r for r in full[group] if r[field] not in {'admin_sessions', 'admin_login_window', 'ai_models'}
                            and r.get('indexname') != 'uq_app_users_single_admin']
                assert original == expected[group]
            assert await target.fetchval("SELECT EXISTS(SELECT FROM pg_extension WHERE extname='pgcrypto')")


async def test_migration_cycle(new_database):
    key = uuid4()
    for _ in range(2):
        with new_database(key) as url:  # The second iteration creates the same database from scratch.
            migrate(url, 'upgrade', 'head')
            migrate(url, 'upgrade', 'head')
            migrate(url, 'check')
            async with connection(url) as conn:
                assert await conn.fetchval('SELECT version_num FROM alembic_version') == '0007_operations'
            migrate(url, 'downgrade', '0002_admin_auth')
            async with connection(url) as conn:
                assert await conn.fetchval('SELECT version_num FROM alembic_version') == '0002_admin_auth'
            migrate(url, 'downgrade', '0001_initial')
            async with connection(url) as conn:
                assert await conn.fetchval('SELECT version_num FROM alembic_version') == '0001_initial'
            migrate(url, 'downgrade', 'base')
            async with connection(url) as conn:
                assert not (await catalog(conn))['columns']


async def test_health_with_postgres(migrated_url):
    app = create_app(Settings(database_url=migrated_url))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            response = await client.get('/api/v1/health')
            assert response.status_code == 200
            assert response.json() == {'data': {'status': 'ok', 'database': 'up'}}


@pytest.fixture
async def db(migrated_url):
    db = Database(Settings(database_url=migrated_url))
    try:
        yield db
    finally:
        await db.engine.dispose()


async def test_crud(db):
    async with db.sessions.begin() as session:
        idea = await IdeaRepository(session).add('initial')
        key = idea.id
        assert idea.status == 'inbox' and idea.keywords == []
    async with db.sessions.begin() as session:
        repo = IdeaRepository(session)
        await repo.rename(await repo.get(key), 'renamed')
    async with db.sessions.begin() as session:
        repo = IdeaRepository(session)
        idea = await repo.get(key)
        assert idea.title == 'renamed'
        await repo.delete(idea)
    async with db.sessions() as session:
        assert await IdeaRepository(session).get(key) is None


@pytest.mark.parametrize(('rows', 'state'), [
    (lambda: [AppUser(username='same', password_hash='not-a-credential') for _ in range(2)], '23505'),
    (lambda: [SocialAccount(platform_id=uuid4(), account_name='test')], '23503'),
    (lambda: [Idea(title='test', priority=6)], '23514'),
])
async def test_integrity(db, rows, state):
    with pytest.raises(IntegrityError) as exc:
        async with db.sessions.begin() as session:
            session.add_all(rows())
    assert exc.value.orig.sqlstate == state


async def test_delete_actions(db):
    async with db.sessions.begin() as session:
        idea = await IdeaRepository(session).add('source')
        doc = Document(title='draft', idea_id=idea.id)
        platform = PlatformDefinition(platform_key='test', display_name='test', region='cn')
        session.add_all([doc, platform])
        await session.flush()
        version = DocumentVersion(document_id=doc.id, version_no=1, title='v1', body_markdown='')
        session.add_all([version, SocialAccount(platform_id=platform.id, account_name='sample')])
        await session.flush()
        await session.delete(idea)
    async with db.sessions.begin() as session:
        current = await session.get(Document, doc.id)
        assert current.idea_id is None
        await session.delete(current)
    async with db.sessions() as session:
        assert await session.get(DocumentVersion, version.id) is None
    with pytest.raises(IntegrityError) as exc:
        async with db.sessions.begin() as session:
            await session.delete(await session.get(PlatformDefinition, platform.id))
    assert exc.value.orig.sqlstate == '23503'
