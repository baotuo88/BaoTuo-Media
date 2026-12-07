"""Database-only news overview. No source requests or generated sample metrics."""
from datetime import date, timedelta

from sqlalchemy import Date, DateTime, cast, func, literal, select

from app.models import NewsCrawlTask, NewsHotSnapshot, NewsItem, NewsSource

async def dashboard(db, local_date: date | None = None):
    # Use PostgreSQL's timezone database on both Windows and Ubuntu. This also
    # avoids requiring a new tzdata package solely for dashboard day boundaries.
    day = local_date or await db.scalar(select(func.date(func.timezone('Asia/Shanghai', func.now()))))
    def midnight(value):
        return func.timezone('Asia/Shanghai', cast(literal(value, Date()), DateTime()))
    start, end, week_start = (await db.execute(select(
        midnight(day), midnight(day + timedelta(days=1)), midnight(day - timedelta(days=6)),
    ))).one()
    news_count = int(await db.scalar(select(func.count()).select_from(NewsItem).where(
        NewsItem.first_seen_at >= start, NewsItem.first_seen_at < end,
    )) or 0)
    hot_count = int(await db.scalar(select(func.count()).select_from(NewsHotSnapshot).where(
        NewsHotSnapshot.captured_at >= start, NewsHotSnapshot.captured_at < end,
    )) or 0)
    source_count = int(await db.scalar(select(func.count()).select_from(NewsSource).where(
        NewsSource.deleted_at.is_(None),
    )) or 0)
    enabled_count = int(await db.scalar(select(func.count()).select_from(NewsSource).where(
        NewsSource.deleted_at.is_(None), NewsSource.enabled.is_(True),
    )) or 0)
    task_counts = dict((await db.execute(select(NewsCrawlTask.status, func.count())
        .group_by(NewsCrawlTask.status))).all())
    latest_items = list(await db.scalars(select(NewsItem).order_by(
        NewsItem.first_seen_at.desc(), NewsItem.id,
    ).limit(8)))
    latest_tasks = list(await db.scalars(select(NewsCrawlTask).order_by(
        NewsCrawlTask.created_at.desc(), NewsCrawlTask.id,
    ).limit(8)))
    counts = (await db.execute(select(
        NewsSource.id, NewsSource.name, NewsSource.enabled,
        NewsSource.deleted_at, func.count(NewsItem.id).label('item_count'),
    ).outerjoin(NewsItem, NewsItem.source_id == NewsSource.id)
        .group_by(NewsSource.id).order_by(func.count(NewsItem.id).desc(), NewsSource.id).limit(50))).all()
    series = {}
    for model, field, key in ((NewsItem, NewsItem.first_seen_at, 'news_count'),
                              (NewsHotSnapshot, NewsHotSnapshot.captured_at, 'snapshot_count')):
        local_day = func.date(func.timezone('Asia/Shanghai', field))
        grouped = await db.execute(select(local_day, func.count()).select_from(model)
            .where(field >= week_start, field < end).group_by(local_day))
        series[key] = dict(grouped.all())
    return dict(local_date=day, timezone='Asia/Shanghai', today_news_count=news_count,
        today_hot_snapshot_count=hot_count, source_count=source_count,
        enabled_source_count=enabled_count, task_counts=task_counts,
        latest_items=latest_items, latest_tasks=latest_tasks,
        source_counts=[dict(source_id=row.id, name=row.name, enabled=row.enabled,
                            archived=row.deleted_at is not None, item_count=row.item_count) for row in counts],
        activity_series=[dict(local_date=day - timedelta(days=offset),
            news_count=series['news_count'].get(day - timedelta(days=offset), 0),
            snapshot_count=series['snapshot_count'].get(day - timedelta(days=offset), 0))
            for offset in range(6, -1, -1)])
