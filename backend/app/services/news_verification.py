"""Audited, mutually exclusive administrator source verification attempts."""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import func, select

from app.models import NewsCrawlLog, NewsCrawlTask, NewsSource
from app.services.news_feeds import verify_rss_source
from app.services.news_http_hotlists import verify_http_hotlist
from app.services.news_sources import get_source, invalidate_source_verification
from app.services.provider_keys import AIError


async def verify_source_with_log(db, source_id, fetcher):
    from app.services.news_hotlist_jobs import QUEUE_LOCK, LEASE_SECONDS, recover_verifications, source_signature
    await db.execute(select(func.pg_advisory_xact_lock(QUEUE_LOCK)))
    await recover_verifications(db, datetime.now(timezone.utc))
    source = await get_source(db, source_id)
    if source.kind not in {'rss', 'hotlist'}:
        raise AIError('source_kind_unsupported', '该来源类型不支持网络验证。', 409)
    busy = await db.scalar(select(NewsCrawlTask.id).where(
        NewsCrawlTask.source_id == source_id, NewsCrawlTask.status.in_(['running', 'queued']),
    ).limit(1))
    if busy:
        raise AIError('source_busy', '该来源已有待执行或正在运行的任务。', 409)
    revision = source_signature(source)
    task_id = uuid4()
    started = datetime.now(timezone.utc)
    task = NewsCrawlTask(id=task_id, source_id=source_id, trigger='system',
                         status='running', attempt=1, started_at=started)
    db.add(task)
    await db.flush()
    db.add(NewsCrawlLog(task_id=task_id, source_id=source_id, phase='verification',
                        level='info', safe_message='管理员已发起来源验证。'))
    await db.commit()
    problem = None
    cancelled = False
    try:
        # Crash recovery uses the same 150-second lease horizon as collectors.
        async with asyncio.timeout(90):
            verifier = verify_http_hotlist if source.kind == 'hotlist' else verify_rss_source
            await verifier(db, source_id, fetcher, commit=False)
    except asyncio.CancelledError:
        cancelled = True
        problem = AIError('worker_interrupted', '来源验证已中断，请重新验证。', 409)
    except AIError as exc:
        problem = exc
    except Exception:
        problem = AIError('source_verification_failed', '来源验证失败，请查看来源日志后重试。', 502)
    # A failed HTTP/DB operation may have left the session in a failed transaction.
    if problem:
        await db.rollback()
    task = await db.scalar(select(NewsCrawlTask).where(NewsCrawlTask.id == task_id)
        .execution_options(populate_existing=True).with_for_update())
    current = datetime.now(timezone.utc)
    if (task is None or task.status != 'running'
            or started + timedelta(seconds=LEASE_SECONDS) <= current):
        # Fence any late response after crash recovery; discard pending evidence.
        await db.rollback()
        if cancelled:
            raise asyncio.CancelledError
        raise AIError('verification_lease_expired', '来源验证已过期或中断，请重新验证。', 409)
    task.status = 'cancelled' if cancelled else 'failed' if problem else 'succeeded'
    task.safe_error_code = problem.code if problem else None
    task.finished_at = current
    task.items_seen = task.items_created = 0  # Verification never ingests stories.
    if problem:
        source = await db.get(NewsSource, source_id, with_for_update=True)
        if source is not None and source_signature(source) == revision:
            invalidate_source_verification(source)
            source.safe_error_code = problem.code
            source.updated_at = current
    db.add(NewsCrawlLog(task_id=task_id, source_id=source_id, phase='verification',
        level='warning' if cancelled else 'error' if problem else 'info',
        safe_error_code=problem.code if problem else None,
        safe_message='来源验证未完成，请检查地址、协议及条款记录。' if problem else '来源验证成功；未采集新闻。',
        elapsed_ms=int((current - started).total_seconds() * 1000)))
    await db.commit()
    if cancelled:
        raise asyncio.CancelledError
    if problem:
        raise problem
    # Reload the current row for the response after the atomic evidence/task commit.
    return await get_source(db, source_id)
