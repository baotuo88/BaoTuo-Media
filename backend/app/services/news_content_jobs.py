"""Private, explicitly authorised extraction on the existing PG job queue.

One live extraction across replicas. No new source, scheduler, infrastructure,
or browser service. Content failures never mutate the original news record.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
from uuid import UUID, uuid4

from sqlalchemy import func, select, update

from app.models import BackgroundJob, NewsContent, NewsItem, NewsSource
from app.schemas.news_content import ContentOrder
from app.services.news_extraction import PIPELINE_VERSION, extractor_versions, retrieve_article
from app.services.news_hotlist_jobs import source_signature
from app.services.news_sources import get_item, validate_feed_url, validate_terms_url
from app.services.provider_keys import AIError

KIND = 'news.extract'
LOCK = 60006005
LEASE_SECONDS = 150
TOTAL_SECONDS = 90
PURGE_BATCH_SIZE = 100
logger = logging.getLogger(__name__)


def now():
    return datetime.now(timezone.utc)


def signature(source, item):
    # No request, response bodies or credentials are kept in the queue payload.
    data = [source_signature(source), item.source_native_id, item.canonical_url, item.canonical_url_hash]
    return hashlib.sha256(json.dumps(data, default=str, separators=(',', ':')).encode()).hexdigest()


def source_ready(source):
    return bool(source and source.deleted_at is None and source.enabled
                and source.verification_status == 'verified' and source.verified_at
                and source.terms_url and source.terms_reviewed_at)


def job_view(job):
    return dict(id=job.id, news_item_id=job.payload['item_id'], status=job.status,
        attempts=job.attempts, safe_error_code=job.error_message, created_at=job.created_at,
        updated_at=job.updated_at, run_after=job.run_after,
        rights_basis_url=job.payload['rights_basis_url'], rights_note=job.payload['rights_note'],
        rights_confirmed_at=job.payload['rights_confirmed_at'],
        retention_expires_at=job.payload['retention_expires_at'],
        last_attempt_at=job.payload.get('last_attempt_at'),
        trafilatura_version=job.payload['trafilatura_version'],
        newspaper4k_version=job.payload.get('extractor_versions', {}).get('newspaper4k'),
        pipeline_version=job.payload['pipeline_version'],
        extraction_attempts=job.payload.get('extraction_attempts', []))


async def get_content(db, item_id):
    await get_item(db, item_id)
    row = await db.scalar(select(NewsContent).where(NewsContent.news_item_id == item_id))
    if row is None:
        return dict(news_item_id=item_id, extraction_status='not_requested', body_text=None,
            body_hash=None, byte_count=0, char_count=0, engine=None, engine_version=None,
            extracted_at=None, safe_error_code=None, rights_status='unknown', retention_expires_at=None)
    result = {name: getattr(row, name) for name in (
        'news_item_id', 'extraction_status', 'body_text', 'body_hash', 'byte_count', 'char_count',
        'engine', 'engine_version', 'extracted_at', 'safe_error_code', 'rights_status', 'retention_expires_at')}
    # Expired/unlicensed text cannot leak while the sweeper is waiting or down.
    if row.body_text and (row.rights_status != 'confirmed_private'
                          or not row.retention_expires_at or row.retention_expires_at <= now()):
        result.update(body_text=None, body_hash=None, byte_count=0, char_count=0,
                      extraction_status='not_requested', safe_error_code='news_retention_expired')
    return result


async def enqueue_content(db, worker, item_id: UUID, order: ContentOrder, actor_id: UUID):
    basis = validate_terms_url(validate_feed_url(order.rights_basis_url.strip()))
    await db.execute(select(func.pg_advisory_xact_lock(LOCK)))
    key = f'{KIND}:{order.request_id}'
    old = await db.scalar(select(BackgroundJob).where(BackgroundJob.idempotency_key == key))
    inputs = dict(item_id=str(item_id), actor_id=str(actor_id), rights_basis_url=basis,
                  rights_note=order.rights_note, retention_days=order.retention_days)
    if old is not None:
        if any(old.payload.get(k) != v for k, v in inputs.items()):
            raise AIError('request_conflict', '请求编号已用于其他正文参数。', 409)
        return old
    item = await get_item(db, item_id)
    source = await db.get(NewsSource, item.source_id)
    if not source_ready(source):
        raise AIError('source_not_ready', '请先审核、验证并启用该新闻来源。', 409)
    active = BackgroundJob.status.in_(['queued', 'running'])
    if await db.scalar(select(BackgroundJob.id).where(
            BackgroundJob.job_type == KIND, active,
            BackgroundJob.payload['item_id'].astext == str(item_id))):
        raise AIError('news_content_busy', '该新闻已有待处理的正文任务。', 409)
    if int(await db.scalar(select(func.count()).select_from(BackgroundJob).where(
            BackgroundJob.job_type == KIND, active)) or 0) >= 16:
        raise AIError('news_content_queue_full', '正文队列已满，请稍后重试。', 409)
    current = now()
    expires = current + timedelta(days=order.retention_days)
    versions = extractor_versions()
    job = BackgroundJob(id=uuid4(), job_type=KIND, payload={**inputs,
        'source_id': str(source.id), 'configuration_hash': signature(source, item),
        'pipeline_version': PIPELINE_VERSION, 'trafilatura_version': versions['trafilatura'],
        'extractor_versions': versions, 'extraction_attempts': [],
        'rights_confirmed_at': current.isoformat(), 'retention_expires_at': expires.isoformat()},
        status='queued', attempts=0, max_attempts=3, run_after=current,
        created_at=current, updated_at=current, idempotency_key=key)
    content = await db.scalar(select(NewsContent).where(NewsContent.news_item_id == item_id))
    if content is None:
        content = NewsContent(news_item_id=item_id)
        db.add(content)
    content.extraction_status, content.safe_error_code, content.updated_at = 'pending', None, current
    db.add(job)
    await db.commit()
    await db.refresh(job)
    worker.kick()
    return job


def cleared_values(code):
    return dict(body_text=None, body_hash=None, byte_count=0, char_count=0,
        extraction_status='not_requested', safe_error_code=code, rights_status='unknown',
        engine=None, engine_version=None, extracted_at=None, retention_expires_at=None, updated_at=now())


def clear_text(row, code):
    for name, value in cleared_values(code).items():
        setattr(row, name, value)


async def revoke_content(db, item_id):
    await db.execute(select(func.pg_advisory_xact_lock(LOCK)))
    await get_item(db, item_id)
    jobs = await db.scalars(select(BackgroundJob).where(BackgroundJob.job_type == KIND,
        BackgroundJob.payload['item_id'].astext == str(item_id),
        BackgroundJob.status.in_(['queued', 'running'])).with_for_update())
    for job in jobs:
        job.status, job.error_message, job.locked_at, job.updated_at = 'cancelled', 'news_rights_revoked', None, now()
    content = await db.scalar(select(NewsContent).where(NewsContent.news_item_id == item_id).with_for_update())
    if content:
        clear_text(content, 'news_rights_revoked')
    await db.commit()


@dataclass(frozen=True)
class ContentClaim:
    job_id: UUID
    attempt: int
    locked_at: datetime

    def owns(self, job):
        return bool(job and job.id == self.job_id and job.status == 'running'
            and job.attempts == self.attempt and job.locked_at == self.locked_at
            and self.locked_at + timedelta(seconds=LEASE_SECONDS) > now())


async def preflight(db, job):
    if (job.payload.get('pipeline_version') != PIPELINE_VERSION
            or job.payload.get('extractor_versions') != extractor_versions()):
        raise AIError('news_extractor_changed', '正文提取器版本已变化，请重新创建任务。', 409)
    item = await db.get(NewsItem, UUID(job.payload['item_id']))
    source = await db.get(NewsSource, UUID(job.payload['source_id']))
    if (not item or not source_ready(source) or item.source_id != source.id
            or signature(source, item) != job.payload['configuration_hash']):
        raise AIError('source_changed_during_extraction', '来源或新闻地址已改变，旧正文任务已取消。', 409)
    if datetime.fromisoformat(job.payload['retention_expires_at']) <= now():
        raise AIError('news_retention_expired', '正文授权保留期限已结束。', 409)
    return source, item


def record_attempts(job, attempts):
    if attempts:
        history = list(job.payload.get('extraction_attempts', []))
        history += [{**asdict(attempt), 'job_attempt': job.attempts} for attempt in attempts]
        job.payload = {**job.payload, 'extraction_attempts': history[-6:]}


async def mark_failure(db, job, code, *, cancelled=False):
    job.status, job.error_message, job.locked_at, job.updated_at = ('cancelled' if cancelled else 'failed'), code, None, now()
    row = await db.scalar(select(NewsContent).where(
        NewsContent.news_item_id == UUID(job.payload['item_id'])).with_for_update())
    if row:
        row.extraction_status = 'available' if row.body_text else 'failed'
        row.safe_error_code, row.updated_at = code, now()


class NewsContentWorker:
    def __init__(self, sessions, fetcher, extractor=None):
        self.sessions, self.fetcher, self.extractor = sessions, fetcher, extractor
        self.loop = None
        self.wakeup = asyncio.Event()
        self.closed = False

    def kick(self):
        self.wakeup.set()
        if not self.closed and (self.loop is None or self.loop.done()):
            self.loop = asyncio.create_task(self.drain())

    async def close(self):
        self.closed = True
        if self.loop and not self.loop.done():
            self.loop.cancel()
            await asyncio.gather(self.loop, return_exceptions=True)

    async def drain(self):
        while not self.closed:
            self.wakeup.clear()
            try:
                claim = await self.claim()
                if claim:
                    await self.execute(claim)
                    continue
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning('News content worker unavailable; retrying.')
            try:
                await asyncio.wait_for(self.wakeup.wait(), timeout=30)
            except TimeoutError:
                pass

    async def claim(self):
        async with self.sessions.begin() as db:
            await db.execute(select(func.pg_advisory_xact_lock(LOCK)))
            current = now()
            # Purge only IDs in bounded batches inside PostgreSQL; never load
            # a large backlog of article bodies into the API process.
            expired_ids = select(NewsContent.id).where(
                NewsContent.body_text.is_not(None), NewsContent.retention_expires_at <= current
            ).order_by(NewsContent.retention_expires_at, NewsContent.id).limit(PURGE_BATCH_SIZE).with_for_update(skip_locked=True)
            await db.execute(update(NewsContent).where(NewsContent.id.in_(expired_ids))
                .values(**cleared_values('news_retention_expired')).execution_options(synchronize_session=False))
            running = list(await db.scalars(select(BackgroundJob).where(
                BackgroundJob.job_type == KIND, BackgroundJob.status == 'running').with_for_update()))
            live = False
            for job in running:
                if (job.locked_at or job.updated_at) + timedelta(seconds=LEASE_SECONDS) > current:
                    live = True
                elif job.attempts < job.max_attempts:
                    job.status, job.locked_at, job.run_after = 'queued', None, current
                    job.error_message, job.updated_at = 'worker_interrupted', current
                else:
                    await mark_failure(db, job, 'worker_interrupted')
            if live:
                return None
            job = await db.scalar(select(BackgroundJob).where(
                BackgroundJob.job_type == KIND, BackgroundJob.status == 'queued',
                BackgroundJob.run_after <= current).order_by(BackgroundJob.run_after, BackgroundJob.id)
                .limit(1).with_for_update(skip_locked=True))
            if not job:
                return None
            try:
                await preflight(db, job)
            except AIError as exc:
                await mark_failure(db, job, exc.code, cancelled=True)
                return None
            job.status, job.attempts, job.locked_at, job.updated_at = 'running', job.attempts + 1, current, current
            job.payload = {**job.payload, 'last_attempt_at': current.isoformat()}
            return ContentClaim(job.id, job.attempts, current)

    async def execute(self, claim):
        try:
            async with self.sessions() as db:
                job = await db.get(BackgroundJob, claim.job_id)
                if not claim.owns(job):
                    return
                source, item = await preflight(db, job)
                # Release the connection/transaction before outbound I/O.
                db.expunge(source)
                db.expunge(item)
            async with asyncio.timeout(TOTAL_SECONDS):
                result = await self.collect_current(claim, source, item)
            async with self.sessions.begin() as db:
                await db.execute(select(func.pg_advisory_xact_lock(LOCK)))
                job = await db.get(BackgroundJob, claim.job_id, with_for_update=True)
                if not claim.owns(job):
                    return
                # Match the collector's source->item lock order. A source edit
                # cannot commit between this check and saving extracted text.
                await db.get(NewsSource, UUID(job.payload['source_id']), with_for_update=True)
                await db.get(NewsItem, UUID(job.payload['item_id']), with_for_update=True)
                try:
                    await preflight(db, job)
                except AIError as exc:
                    await mark_failure(db, job, exc.code, cancelled=True)
                    return
                row = await db.scalar(select(NewsContent).where(
                    NewsContent.news_item_id == item.id).with_for_update())
                if row is None:
                    raise AIError('news_content_state_invalid', '正文任务记录不存在。', 409)
                row.body_text, row.body_hash = result.text, result.digest
                row.char_count, row.byte_count = len(result.text), len(result.text.encode('utf-8'))
                row.engine, row.engine_version = result.engine, result.version
                row.extraction_status, row.safe_error_code, row.rights_status = 'available', None, 'confirmed_private'
                row.extracted_at = row.updated_at = now()
                row.retention_expires_at = datetime.fromisoformat(job.payload['retention_expires_at'])
                record_attempts(job, result.attempts)
                job.status, job.error_message, job.locked_at, job.updated_at = 'success', None, None, now()
        except asyncio.CancelledError:
            await self.fail(claim, 'worker_interrupted', retryable=True)
            raise
        except AIError as exc:
            await self.fail(claim, exc.code, retryable=exc.status == 429 or exc.status >= 500,
                            attempts=getattr(exc, 'extraction_attempts', ()))
        except TimeoutError:
            await self.fail(claim, 'news_extraction_timeout', retryable=True)
        except Exception:
            await self.fail(claim, 'news_extraction_failed')

    async def collect_current(self, claim, source, item):
        operation = (retrieve_article(self.fetcher, source, item, self.extractor)
                     if self.extractor else retrieve_article(self.fetcher, source, item))
        task = asyncio.create_task(operation)
        try:
            while True:
                done, _ = await asyncio.wait({task}, timeout=1)
                if done:
                    return await task
                async with self.sessions() as db:
                    job = await db.get(BackgroundJob, claim.job_id)
                    if not claim.owns(job):
                        raise AIError('news_content_cancelled', '正文任务已取消或租约已失效。', 409)
                    await preflight(db, job)
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def fail(self, claim, code, *, retryable=False, attempts=()):
        async with self.sessions.begin() as db:
            await db.execute(select(func.pg_advisory_xact_lock(LOCK)))
            job = await db.get(BackgroundJob, claim.job_id, with_for_update=True)
            if not claim.owns(job):
                return
            try:
                await preflight(db, job)
            except AIError as exc:
                await mark_failure(db, job, exc.code, cancelled=True)
                return
            record_attempts(job, attempts)
            if retryable and job.attempts < job.max_attempts:
                job.status, job.error_message, job.locked_at, job.updated_at = 'queued', code, None, now()
                job.run_after = now() + timedelta(seconds=30 * 2 ** (job.attempts - 1))
            else:
                await mark_failure(db, job, code)
