"""Transactional news task queue backed by the existing background_jobs table.

No sample records are registered here. RSS requires explicit endpoint verification;
hot lists require evidence matching a registered adapter. All sources require
reviewed terms and activation; outbound calls use the shared SafeNewsFetcher.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from time import monotonic
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BackgroundJob, NewsCrawlLog, NewsCrawlTask, NewsSource
from app.services.news_feed_parser import parse_feed
from app.services.news_feeds import persist_feed_items
from app.services.news_hot_persistence import persist_hot_entries
from app.services.news_hotlists import HotListAdapterRegistry, validate_entries
from app.services.provider_keys import AIError

JOB_KIND = 'news.hotlist'
RSS_JOB_KIND = 'news.rss'
NEWS_JOB_KINDS = (JOB_KIND, RSS_JOB_KIND)
QUEUE_LOCK = 60006004
QUEUE_LIMIT = 32
MAX_ATTEMPTS = 3
LEASE_SECONDS = 150
COLLECT_TIMEOUT_SECONDS = 90
logger = logging.getLogger(__name__)


def source_signature(source: NewsSource) -> tuple:
    # updated_at also detects disable/re-enable and edit/revert cycles. Runtime
    # polling timestamps do not change this administrator configuration revision.
    return tuple(getattr(source, field) for field in (
        'kind', 'feed_url', 'hotlist_api_url', 'platform_key', 'adapter_key', 'enabled', 'deleted_at',
        'verification_status', 'verification_type', 'verified_at', 'verification_note',
        'terms_url', 'terms_reviewed_at', 'updated_at', 'name', 'category',
        'poll_interval_seconds',
    )) + (tuple(source.keywords or ()),)


@dataclass(frozen=True, slots=True)
class NewsClaim:
    job_id: UUID
    attempt: int
    locked_at: datetime
    source_signature: tuple

    def owns(self, job: BackgroundJob | None) -> bool:
        return bool(job is not None and job.id == self.job_id
                    and job.status == 'running' and job.attempts == self.attempt
                    and job.locked_at == self.locked_at
                    and self.locked_at + timedelta(seconds=LEASE_SECONDS) > now())


def now() -> datetime:
    return datetime.now(timezone.utc)


def source_adapter_error(source: NewsSource, adapter) -> AIError | None:
    """Require current persisted consent/configuration to match adapter evidence."""
    evidence = getattr(adapter, 'evidence', None)
    if source.kind != 'hotlist' or not source.platform_key:
        return AIError('source_kind_unsupported', '该来源不是可采集的热榜来源。', 409)
    if adapter is None or evidence is None or not evidence.ready:
        return AIError('hotlist_not_integrated', '该平台尚无经过真实验证的可用适配器。', 409)
    if (not source.enabled or source.deleted_at is not None
            or source.verification_status != 'verified'
            or source.platform_key != evidence.platform_key
            or source.adapter_key != evidence.adapter_key
            or source.verification_type != evidence.verification_type
            or source.verified_at != evidence.verified_at
            or source.verification_note != evidence.verification_note
            or source.terms_url != evidence.terms_url
            or source.terms_reviewed_at is None):
        return AIError('source_not_ready', '来源已停用或其验证/条款证据与适配器不匹配。', 409)
    return None


def source_crawl_error(source: NewsSource, worker: 'NewsHotlistWorker') -> AIError | None:
    if source.kind == 'hotlist':
        if source.hotlist_api_url:
            from app.services.news_http_hotlists import http_source_error
            return http_source_error(source)
        return source_adapter_error(source, worker.registry.get(source.platform_key or ''))
    if source.kind == 'rss':
        if (not source.enabled or source.deleted_at is not None
                or source.verification_status != 'verified'
                or source.verification_type != 'rss_live'
                or source.verified_at is None or source.terms_url is None
                or source.terms_reviewed_at is None or not source.feed_url):
            return AIError('source_not_ready', 'RSS 来源未启用或缺少实时验证/条款审核证据。', 409)
        return None
    return AIError('source_kind_unsupported', '该来源类型暂不支持采集。', 409)


def job_source_error(job: BackgroundJob, source: NewsSource, worker: 'NewsHotlistWorker') -> AIError | None:
    expected_kind = RSS_JOB_KIND if source.kind == 'rss' else JOB_KIND if source.kind == 'hotlist' else None
    if expected_kind is None or job.job_type != expected_kind:
        return AIError('task_state_invalid', '采集任务与来源类型不匹配。', 409)
    return source_crawl_error(source, worker)


async def recover_verifications(db: AsyncSession, current: datetime) -> None:
    # Caller holds QUEUE_LOCK. Verification has a 90-second deadline and no
    # background job; a crashed request must not block its source indefinitely.
    tasks = await db.scalars(select(NewsCrawlTask).where(
        NewsCrawlTask.trigger == 'system', NewsCrawlTask.background_job_id.is_(None),
        NewsCrawlTask.status == 'running',
        func.coalesce(NewsCrawlTask.started_at, NewsCrawlTask.created_at)
            <= current - timedelta(seconds=LEASE_SECONDS),
    ).with_for_update())
    for task in tasks:
        task.status = 'unknown'
        task.safe_error_code = 'worker_interrupted'
        task.finished_at = current
        _log(db, task, 'warning', 'recovery', 'worker_interrupted',
             '来源验证进程已中断，请重新验证来源；未自动采集新闻。')


async def enqueue_source_crawl(
    db: AsyncSession, worker: 'NewsHotlistWorker', source_id: UUID, request_id: UUID,
    *, trigger: str = 'manual', retry_of: UUID | None = None,
) -> NewsCrawlTask:
    if trigger not in {'manual', 'retry'}:
        raise ValueError('unsupported news trigger')
    await db.execute(select(func.pg_advisory_xact_lock(QUEUE_LOCK)))
    await recover_verifications(db, now())
    source = await db.scalar(select(NewsSource).where(NewsSource.id == source_id, NewsSource.deleted_at.is_(None)))
    if source is None:
        raise AIError('not_found', '新闻来源不存在。', 404)
    problem = source_crawl_error(source, worker)
    if problem is not None:
        raise problem
    job_kind = RSS_JOB_KIND if source.kind == 'rss' else JOB_KIND
    key = f'{job_kind}:{request_id}'
    existing = await db.scalar(select(BackgroundJob).where(BackgroundJob.idempotency_key == key))
    expected_payload = {
        'source_id': str(source_id), 'request_id': str(request_id), 'trigger': trigger,
        'retry_of': str(retry_of) if retry_of else None,
    }
    if existing is not None:
        if existing.payload != expected_payload:
            raise AIError('request_conflict', '请求编号已用于其他采集参数。', 409)
        task = await db.scalar(select(NewsCrawlTask).where(NewsCrawlTask.background_job_id == existing.id))
        if task is None:
            raise AIError('task_state_invalid', '采集任务状态不完整，请联系管理员。', 500)
        await db.commit()
        worker.kick()
        return task

    if retry_of is not None:
        original = await db.get(NewsCrawlTask, retry_of)
        if original is None:
            raise AIError('not_found', '待重试的采集任务不存在。', 404)
        if original.source_id != source_id or original.status not in {'failed', 'partial', 'unknown'}:
            raise AIError('task_not_retryable', '只有同一来源的失败或中断任务可以重试。', 409)

    in_flight = await db.scalar(select(NewsCrawlTask.id).where(
        NewsCrawlTask.source_id == source_id, NewsCrawlTask.status.in_(['queued', 'running']),
    ).limit(1))
    if in_flight is not None:
        raise AIError('source_busy', '该来源已有待执行或正在运行的采集任务。', 409)

    active = await db.scalar(select(func.count()).select_from(BackgroundJob).where(
        BackgroundJob.job_type.in_(NEWS_JOB_KINDS), BackgroundJob.status.in_(['queued', 'running']),
    ))
    if int(active or 0) >= QUEUE_LIMIT:
        raise AIError('queue_full', '新闻采集队列已满，请稍后再试。', 429)

    task_id, job_id = uuid4(), uuid4()
    task = NewsCrawlTask(
        id=task_id, source_id=source_id, background_job_id=job_id, trigger=trigger,
        status='queued', idempotency_key=key, attempt=0, items_seen=0, items_created=0,
    )
    job = BackgroundJob(
        id=job_id, job_type=job_kind, payload=expected_payload, status='queued',
        attempts=0, max_attempts=MAX_ATTEMPTS, run_after=now(),
        idempotency_key=key,
    )
    db.add_all([task, job])
    await db.commit()
    await db.refresh(task)
    worker.kick()
    return task


async def enqueue_hotlist(
    db: AsyncSession, worker: 'NewsHotlistWorker', source_id: UUID, request_id: UUID,
    *, trigger: str = 'manual', retry_of: UUID | None = None,
) -> NewsCrawlTask:
    """Compatibility wrapper; source-kind validation remains authoritative."""
    return await enqueue_source_crawl(
        db, worker, source_id, request_id, trigger=trigger, retry_of=retry_of,
    )


async def retry_hotlist_task(db: AsyncSession, worker: 'NewsHotlistWorker', task_id: UUID, request_id: UUID):
    task = await db.get(NewsCrawlTask, task_id)
    if task is None:
        raise AIError('not_found', '采集任务不存在。', 404)
    if task.trigger == 'system' and task.background_job_id is None:
        raise AIError('verification_retry_required', '请使用来源验证入口重新验证；验证任务不会转为新闻采集。', 409)
    if task.status not in {'failed', 'partial', 'unknown'}:
        raise AIError('task_not_retryable', '只有失败或中断的采集任务可以重试。', 409)
    return await enqueue_source_crawl(
        db, worker, task.source_id, request_id, trigger='retry', retry_of=task.id,
    )


class NewsHotlistWorker:
    """Single in-process consumer; database locks coordinate multiple app replicas."""

    def __init__(self, sessions, registry: HotListAdapterRegistry, fetcher) -> None:
        self.sessions = sessions
        self.registry = registry
        self.fetcher = fetcher
        self.loop: asyncio.Task | None = None
        self.wakeup = asyncio.Event()
        self.closed = False

    def kick(self) -> None:
        self.wakeup.set()
        if not self.closed and (self.loop is None or self.loop.done()):
            self.loop = asyncio.create_task(self.drain())

    async def close(self) -> None:
        self.closed = True
        if self.loop and not self.loop.done():
            self.loop.cancel()
            await asyncio.gather(self.loop, return_exceptions=True)

    async def drain(self) -> None:
        unavailable_delay = 1
        while not self.closed:
            self.wakeup.clear()
            try:
                claim, delay = await self.claim()
                if claim is not None:
                    await self.execute(claim)
                    unavailable_delay = 1
                    continue
                unavailable_delay = 1
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning('News worker unavailable; retrying after backoff.')
                # Do not make API startup depend on PostgreSQL availability.
                try:
                    await asyncio.wait_for(self.wakeup.wait(), timeout=unavailable_delay)
                except TimeoutError:
                    pass
                unavailable_delay = min(unavailable_delay * 2, 30)
                continue
            if delay is None:
                try:
                    await asyncio.wait_for(self.wakeup.wait(), timeout=30)
                except TimeoutError:
                    pass
                continue
            try:
                await asyncio.wait_for(self.wakeup.wait(), timeout=max(0.1, min(delay, 30)))
            except TimeoutError:
                pass

    async def claim(self) -> tuple[NewsClaim | None, float | None]:
        async with self.sessions.begin() as db:
            await db.execute(select(func.pg_advisory_xact_lock(QUEUE_LOCK)))
            current = now()
            await recover_verifications(db, current)
            active_rows = list((await db.scalars(select(BackgroundJob).where(
                BackgroundJob.job_type.in_(NEWS_JOB_KINDS), BackgroundJob.status == 'running',
            ).with_for_update())).all())
            live_until: list[datetime] = []
            for job in active_rows:
                expires = (job.locked_at or job.updated_at or job.created_at) + timedelta(seconds=LEASE_SECONDS)
                if expires > current:
                    live_until.append(expires)
                    continue
                task = await db.scalar(select(NewsCrawlTask).where(NewsCrawlTask.background_job_id == job.id).with_for_update())
                if task is not None and job.attempts < job.max_attempts:
                    job.status, job.locked_at, job.run_after = 'queued', None, current
                    task.status, task.next_retry_at = 'queued', current
                    _log(db, task, 'warning', 'recovery', 'worker_interrupted', '中断任务已重新排队。')
                else:
                    job.status, job.error_message, job.updated_at = 'failed', 'worker_interrupted', current
                    if task is not None:
                        task.status, task.safe_error_code, task.finished_at = 'unknown', 'worker_interrupted', current
                        _log(db, task, 'error', 'recovery', 'worker_interrupted', '采集进程中断，任务需要人工重试。')
                        source = await db.get(NewsSource, task.source_id, with_for_update=True)
                        if source is not None:
                            source.safe_error_code = 'worker_interrupted'
                            source.next_crawl_at = current + timedelta(seconds=source.poll_interval_seconds)
            await self.schedule_due(db, current)
            if live_until:
                from app.services.system_settings import preferences
                limit = (await preferences(db)).queue_concurrency
                queued_now = await db.scalar(select(func.count()).select_from(BackgroundJob).where(
                    BackgroundJob.job_type.in_(NEWS_JOB_KINDS), BackgroundJob.status == 'queued',
                    BackgroundJob.run_after <= current,
                ))
                if not queued_now or len(live_until) >= limit:
                    return None, max(0.1, (min(live_until) - current).total_seconds())

            job = await db.scalar(select(BackgroundJob).where(
                BackgroundJob.job_type.in_(NEWS_JOB_KINDS), BackgroundJob.status == 'queued',
                BackgroundJob.run_after <= current,
            ).order_by(BackgroundJob.run_after, BackgroundJob.created_at).limit(1).with_for_update(skip_locked=True))
            if job is not None:
                task = await db.scalar(select(NewsCrawlTask).where(NewsCrawlTask.background_job_id == job.id).with_for_update())
                source = await db.get(NewsSource, UUID(job.payload['source_id']), with_for_update=True)
                problem = job_source_error(job, source, self) if source else AIError('not_found', '来源不存在。', 404)
                if task is None or problem is not None:
                    code = 'task_state_invalid' if task is None else problem.code
                    job.status, job.error_message, job.updated_at = 'failed', code, current
                    if task is not None:
                        task.status, task.safe_error_code, task.finished_at = 'cancelled', code, current
                        _log(db, task, 'error', 'preflight', code, '来源无法启动采集。')
                    if source is not None:
                        source.next_crawl_at = current + timedelta(seconds=source.poll_interval_seconds)
                        source.safe_error_code = code
                    return None, 0.1
                job.status, job.locked_at = 'running', current
                job.attempts = int(job.attempts or 0) + 1
                job.updated_at = current
                task.status, task.attempt = 'running', int(task.attempt or 0) + 1
                task.started_at = task.started_at or current
                task.next_retry_at = None
                source.last_attempt_at = current
                _log(db, task, 'info', 'start', None, '新闻采集任务已开始。')
                return NewsClaim(job.id, job.attempts, current, source_signature(source)), None

            future = await db.scalar(select(func.min(BackgroundJob.run_after)).where(
                BackgroundJob.job_type.in_(NEWS_JOB_KINDS), BackgroundJob.status == 'queued',
            ))
            if future is not None:
                return None, max(0.1, (future - current).total_seconds())
            if live_until:
                return None, max(0.1, (min(live_until) - current).total_seconds())
            return None, None

    async def schedule_due(self, db: AsyncSession, current: datetime) -> int:
        """Enqueue due enabled sources; no startup/demo sources are created."""
        active_total = int(await db.scalar(select(func.count()).select_from(BackgroundJob).where(
            BackgroundJob.job_type.in_(NEWS_JOB_KINDS), BackgroundJob.status.in_(['queued', 'running']),
        )) or 0)
        capacity = max(0, QUEUE_LIMIT - active_total)
        if capacity == 0:
            return 0
        sources = await db.scalars(select(NewsSource).where(
            NewsSource.kind.in_(['hotlist', 'rss']), NewsSource.enabled.is_(True),
            NewsSource.verification_status == 'verified', NewsSource.deleted_at.is_(None),
            (NewsSource.next_crawl_at.is_(None) | (NewsSource.next_crawl_at <= current)),
            ~select(NewsCrawlTask.id).where(
                NewsCrawlTask.source_id == NewsSource.id,
                NewsCrawlTask.status.in_(['queued', 'running']),
            ).exists(),
        ).order_by(NewsSource.next_crawl_at, NewsSource.created_at, NewsSource.id)
            .limit(min(capacity, 32)).with_for_update(skip_locked=True))
        added = 0
        for source in sources:
            if source_crawl_error(source, self) is not None:
                source.next_crawl_at = current + timedelta(seconds=source.poll_interval_seconds)
                continue
            in_flight = await db.scalar(select(func.count()).select_from(NewsCrawlTask).where(
                NewsCrawlTask.source_id == source.id, NewsCrawlTask.status.in_(['queued', 'running']),
            ))
            if in_flight:
                continue
            slot = int(current.timestamp()) // source.poll_interval_seconds
            request_id = uuid5(NAMESPACE_URL, f'{source.id}:{slot}')
            job_kind = RSS_JOB_KIND if source.kind == 'rss' else JOB_KIND
            key = f'{job_kind}:schedule:{source.id}:{slot}'
            existing = await db.scalar(select(BackgroundJob.id).where(BackgroundJob.idempotency_key == key))
            if existing is not None:
                continue
            task_id, job_id = uuid4(), uuid4()
            task = NewsCrawlTask(
                id=task_id, source_id=source.id, background_job_id=job_id, trigger='scheduler',
                status='queued', idempotency_key=key, attempt=0, items_seen=0, items_created=0,
            )
            job = BackgroundJob(
                id=job_id, job_type=job_kind,
                payload={'source_id': str(source.id), 'request_id': str(request_id), 'trigger': 'scheduler', 'retry_of': None},
                status='queued', attempts=0, max_attempts=MAX_ATTEMPTS, run_after=current,
                idempotency_key=key,
            )
            db.add_all([task, job])
            _log(db, task, 'info', 'schedule', None, '到期来源已加入采集队列。')
            added += 1
        return added

    async def execute(self, claim: NewsClaim) -> None:
        job_id = claim.job_id
        started = monotonic()
        try:
            async with self.sessions() as db:
                job = await db.get(BackgroundJob, job_id)
                if not claim.owns(job):
                    return
                task = await db.scalar(select(NewsCrawlTask).where(NewsCrawlTask.background_job_id == job_id))
                source = await db.get(NewsSource, UUID(job.payload['source_id']))
                if task is None or source is None:
                    raise AIError('task_state_invalid', '采集任务关联记录不存在。', 500)
                problem = job_source_error(job, source, self)
                if problem is not None:
                    raise problem
                if source_signature(source) != claim.source_signature:
                    raise AIError('source_changed_during_collection', '来源配置已改变，请重新采集。', 409)
                async with asyncio.timeout(COLLECT_TIMEOUT_SECONDS):
                    if job.job_type == RSS_JOB_KIND:
                        response = await self.fetcher.fetch(source.feed_url or '')
                        if response.status_code != 200:
                            status = 429 if response.status_code == 429 else (502 if response.status_code >= 500 else 422)
                            raise AIError('news_feed_http_status', '订阅地址未返回成功响应。', status)
                        feed = parse_feed(response.body, base_url=getattr(response, 'final_url', source.feed_url))
                        entries = None
                    else:
                        if source.hotlist_api_url:
                            from app.services.news_http_hotlists import HTTPHotlistAdapter
                            adapter = HTTPHotlistAdapter(source.hotlist_api_url, source.platform_key)
                        else:
                            adapter = self.registry.get(source.platform_key or '')
                        entries = validate_entries(await adapter.collect(self.fetcher))
            elapsed = int((monotonic() - started) * 1000)
            async with self.sessions.begin() as db:
                job = await db.get(BackgroundJob, job_id, with_for_update=True)
                task = await db.scalar(select(NewsCrawlTask).where(NewsCrawlTask.background_job_id == job_id).with_for_update())
                if not claim.owns(job) or task is None:
                    return
                source = await db.get(NewsSource, task.source_id, with_for_update=True)
                problem = job_source_error(job, source, self) if source else AIError('not_found', '来源不存在。', 404)
                if problem is None and source_signature(source) != claim.source_signature:
                    problem = AIError('source_changed_during_collection', '来源配置在采集期间发生变化。', 409)
                if problem is not None:
                    current = now()
                    job.status, job.error_message, job.updated_at, job.locked_at = 'cancelled', problem.code, current, None
                    task.status, task.safe_error_code, task.finished_at = 'cancelled', problem.code, current
                    _log(db, task, 'warning', 'persist', problem.code, '来源状态或配置在采集期间改变，结果未保存。', elapsed)
                    return
                captured_at = now()
                if job.job_type == RSS_JOB_KIND:
                    items_seen, items_created = await persist_feed_items(db, source, feed, captured_at)
                    log_message = 'RSS/Atom 订阅条目已完成幂等写入。'
                    log_metadata = {'entries_seen': items_seen, 'items_created': items_created}
                else:
                    items_seen, items_created = await persist_hot_entries(db, source, task, entries, captured_at)
                    log_message = '热榜快照已保存。'
                    log_metadata = {'snapshots': len(entries), 'items_created': items_created}
                task.status, task.items_seen, task.items_created = 'succeeded', items_seen, items_created
                task.safe_error_code, task.finished_at, task.next_retry_at = None, captured_at, None
                job.status, job.error_message, job.locked_at, job.updated_at = 'success', None, None, captured_at
                source.last_success_at = captured_at
                source.next_crawl_at = captured_at + timedelta(seconds=source.poll_interval_seconds)
                source.safe_error_code = None
                _log(db, task, 'info', 'persist', None, log_message, elapsed, log_metadata)
        except asyncio.CancelledError:
            await self.fail(claim, 'worker_interrupted', int((monotonic() - started) * 1000), interrupted=True)
            raise
        except AIError as exc:
            await self.fail(claim, exc.code, int((monotonic() - started) * 1000), retryable=exc.status == 429 or exc.status >= 500)
        except Exception:
            await self.fail(claim, 'news_collection_failed', int((monotonic() - started) * 1000), retryable=True)

    async def fail(self, claim: NewsClaim, code: str, elapsed_ms: int, *, retryable: bool = False, interrupted: bool = False) -> None:
        job_id = claim.job_id
        async with self.sessions.begin() as db:
            job = await db.get(BackgroundJob, job_id, with_for_update=True)
            if not claim.owns(job):
                return
            task = await db.scalar(select(NewsCrawlTask).where(NewsCrawlTask.background_job_id == job_id).with_for_update())
            current = now()
            if task is None:
                job.status, job.error_message, job.updated_at = 'failed', 'task_state_invalid', current
                return
            source = await db.get(NewsSource, task.source_id, with_for_update=True)
            if source is None or source_signature(source) != claim.source_signature:
                job.status, job.error_message, job.locked_at, job.updated_at = 'cancelled', 'source_changed_during_collection', None, current
                task.status, task.safe_error_code, task.finished_at = 'cancelled', 'source_changed_during_collection', current
                task.next_retry_at = None
                _log(db, task, 'warning', 'collect', 'source_changed_during_collection',
                     '采集配置已改变，旧请求的失败未写回来源，也未安排重试。', elapsed_ms)
                return
            if interrupted and job.attempts < job.max_attempts:
                retryable = True
            if retryable and job.attempts < job.max_attempts:
                delay = min(900, 30 * (2 ** max(0, int(job.attempts or 1) - 1)))
                job.status, job.error_message, job.locked_at = 'queued', code, None
                job.run_after = current + timedelta(seconds=delay)
                task.status, task.safe_error_code = 'queued', code
                task.next_retry_at = job.run_after
                _log(db, task, 'warning', 'retry', code, '采集失败，系统已安排安全重试。', elapsed_ms, {'retry_after_seconds': delay})
            else:
                job.status, job.error_message, job.locked_at, job.updated_at = 'failed', code, None, current
                task.status, task.safe_error_code, task.finished_at = 'failed', code, current
                task.next_retry_at = None
                _log(db, task, 'error', 'collect', code, '采集失败，可从任务页面手动重试。', elapsed_ms)
            if source is not None:
                source.safe_error_code = code
                if job.status == 'failed':
                    source.next_crawl_at = current + timedelta(seconds=source.poll_interval_seconds)


def _log(db, task: NewsCrawlTask, level: str, phase: str, code: str | None, message: str,
         elapsed_ms: int | None = None, metadata: dict | None = None) -> None:
    db.add(NewsCrawlLog(
        task_id=task.id, source_id=task.source_id, level=level, phase=phase,
        safe_error_code=code, safe_message=message, elapsed_ms=elapsed_ms,
        safe_metadata=metadata or {},
    ))
