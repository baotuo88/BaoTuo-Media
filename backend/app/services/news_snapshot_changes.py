"""Compare a page of observations with the immediately preceding complete run."""
from sqlalchemy import select, true
from sqlalchemy.orm import aliased

from app.models import NewsCrawlTask, NewsHotSnapshot


async def add_snapshot_changes(db, rows):
    if not rows:
        return []
    observed = aliased(NewsHotSnapshot, name='observed')
    prior = aliased(NewsHotSnapshot, name='prior')
    previous = aliased(NewsHotSnapshot, name='previous')
    prior_run = (select(prior.crawl_task_id.label('task_id'), prior.captured_at)
        .join(NewsCrawlTask, NewsCrawlTask.id == prior.crawl_task_id)
        .where(prior.source_id == observed.source_id, prior.list_key == observed.list_key,
               prior.crawl_task_id != observed.crawl_task_id,
               prior.captured_at < observed.captured_at, NewsCrawlTask.status == 'succeeded')
        .order_by(prior.captured_at.desc(), prior.crawl_task_id.desc()).limit(1)
        .correlate(observed).lateral('prior_run'))
    previous_item = (select(previous.rank, previous.heat_value, previous.heat_unit)
        .where(previous.crawl_task_id == prior_run.c.task_id,
               previous.source_id == observed.source_id, previous.list_key == observed.list_key,
               previous.news_item_id == observed.news_item_id)
        .order_by(previous.rank).limit(1).correlate(observed, prior_run).lateral('previous_item'))
    comparisons = (await db.execute(select(
        observed.id, prior_run.c.task_id, prior_run.c.captured_at,
        previous_item.c.rank, previous_item.c.heat_value, previous_item.c.heat_unit,
    ).select_from(observed).outerjoin(prior_run, true()).outerjoin(previous_item, true())
        .where(observed.id.in_([row.id for row in rows])))).all()
    by_id = {record.id: record for record in comparisons}
    result = []
    for row in rows:
        previous_row = by_id[row.id]
        data = {column.key: getattr(row, column.key) for column in NewsHotSnapshot.__table__.columns}
        comparable = row.news_item_id is not None and previous_row.task_id is not None
        previous_rank = previous_row.rank if comparable else None
        data.update(
            previous_rank=previous_rank,
            rank_change=previous_rank - row.rank if previous_rank is not None else None,
            comparison_captured_at=previous_row.captured_at,
            is_new=(previous_rank is None) if comparable else None,
            heat_change=(row.heat_value - previous_row.heat_value
                if previous_rank is not None and row.heat_value is not None
                and previous_row.heat_value is not None and row.heat_unit is not None
                and row.heat_unit == previous_row.heat_unit else None),
        )
        result.append(data)
    return result
