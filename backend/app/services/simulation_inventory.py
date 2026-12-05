"""Read-only evidence inventory. Association is not proof that an article is disposable."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy import String, cast, exists, func, literal, or_, select, union_all

from app.models import (AIRun, BackgroundJob, Document, DocumentVersion, Idea, MediaAsset,
                        PlatformDerivative, PlatformDraft, PlatformImage, PlatformRevision,
                        PublishingRecord, ReviewEvent, VersionImage)
from app.schemas.common import DTO

Kind = Literal['jobs', 'candidates', 'assets', 'documents', 'platform_drafts', 'runs']


class Reference(DTO):
    kind: str
    id: str
    label: str


class Entry(DTO):
    id: UUID
    label: str
    evidence: str
    caution: str
    reference_count: int
    references: list[Reference]
    references_more: bool


class Inventory(DTO):
    generated_at: datetime
    counts: dict[str, int]
    kind: Kind
    page: int
    more: bool
    entries: list[Entry]
    read_only: bool = True
    notice: str = Field(default='只读盘点，不删除、不隐藏、不启动任务。关联文章可能含人工修改；无已知引用也不等于可安全删除。手工复制且未保留来源的内容无法自动识别。')


def queries():
    mock_job = or_(BackgroundJob.job_type.in_(['image.mock', 'platform.mock']),
                   (BackgroundJob.job_type == 'writing') &
                   (func.coalesce(BackgroundJob.payload['mode'].astext, 'mock') == 'mock'))
    candidate = Idea.source_notes.startswith('Mock · ', autoescape=True)
    # Include crops of mock assets, even when nested crops are labelled as uploads.
    assets = select(MediaAsset.id).where(or_(MediaAsset.source_type == 'mock',
                                          MediaAsset.provenance['mock'].astext == 'true')).cte('mock_assets', recursive=True)
    assets = assets.union(select(PlatformDerivative.asset_id).join(assets, PlatformDerivative.original_id == assets.c.id))
    document = or_(Document.idea_id.in_(select(Idea.id).where(candidate)),
                   exists().where(mock_job, BackgroundJob.payload['document_id'].astext == cast(Document.id, String)),
                   exists(select(1).select_from(VersionImage).join(DocumentVersion, VersionImage.version_id == DocumentVersion.id)
                          .where(DocumentVersion.document_id == Document.id, VersionImage.asset_id.in_(select(assets.c.id)))))
    platform = or_(PlatformDraft.platform_options['mock'].astext == 'true',
                   PlatformDraft.document_id.in_(select(Document.id).where(document)),
                   exists().where(PlatformRevision.draft_id == PlatformDraft.id,
                                  or_(PlatformRevision.reason == 'mock', PlatformRevision.content['platform_options']['mock'].astext == 'true')),
                   exists().where(PlatformImage.draft_id == PlatformDraft.id, PlatformImage.asset_id.in_(select(assets.c.id))))
    return {
        'jobs': select(BackgroundJob).where(mock_job),
        'candidates': select(Idea).where(candidate),
        'assets': select(MediaAsset).where(MediaAsset.id.in_(select(assets.c.id))),
        'documents': select(Document).where(document),
        'platform_drafts': select(PlatformDraft).where(platform),
        'runs': select(AIRun).where(or_(AIRun.task_type.startswith('mock.', autoescape=True),
                                      AIRun.id.in_(select(BackgroundJob.id).where(mock_job)))),
    }


def ref(kind, id, label):
    return select(literal(kind).label('kind'), cast(id, String).label('id'), label.label('label'))


async def reference_list(db, statements):
    if not statements:
        return 0, []
    combined = union_all(*statements).subquery()
    total = await db.scalar(select(func.count()).select_from(combined))
    rows = (await db.execute(select(combined).order_by(combined.c.kind, combined.c.id, combined.c.label).limit(20))).mappings().all()
    return total, [dict(row) for row in rows]


async def entry(db, kind, row):
    related = []
    caution = '仅供确认清理范围；当前没有执行删除。'
    if kind == 'assets':
        label = row.original_name
        evidence = '素材标记为模拟生成，或为模拟图片的裁切衍生图。'
        caution = '已采纳或收藏，需人工确认。' if row.adopted_at or row.favorite else '有引用时必须保留；无引用也需备份并确认。'
        related = [
            ref('document_version', Document.id, Document.title + ' · v' + cast(DocumentVersion.version_no, String))
            .select_from(VersionImage).join(DocumentVersion, VersionImage.version_id == DocumentVersion.id)
            .join(Document, DocumentVersion.document_id == Document.id).where(VersionImage.asset_id == row.id),
            ref('platform_revision', PlatformDraft.id, func.coalesce(PlatformDraft.title, '平台稿') + ' · v' + cast(PlatformImage.number, String))
            .select_from(PlatformImage).join(PlatformDraft, PlatformImage.draft_id == PlatformDraft.id).where(PlatformImage.asset_id == row.id),
            ref('legacy_platform_reference', PlatformDraft.id, func.coalesce(PlatformDraft.title, '平台稿'))
            .where(PlatformDraft.media_asset_ids.contains([str(row.id)])),
            ref('derived_asset', MediaAsset.id, MediaAsset.original_name).join(PlatformDerivative, PlatformDerivative.asset_id == MediaAsset.id)
            .where(PlatformDerivative.original_id == row.id),
        ]
    elif kind == 'candidates':
        label, evidence = row.title, '选题或标题来源记录包含历史 Mock 生成标记。'
        related = [ref('document', Document.id, Document.title).where(Document.idea_id == row.id)]
    elif kind == 'documents':
        label, evidence = row.title, '关联模拟选题、模拟写作任务或历史模拟图片；不表示正文全部来自模拟。'
        caution = '必须人工核对正文与历史版本，不自动删除文章。'
        related = [ref('platform_draft', PlatformDraft.id, func.coalesce(PlatformDraft.title, '平台稿')).where(PlatformDraft.document_id == row.id),
                   ref('document_version', DocumentVersion.id, DocumentVersion.title + ' · v' + cast(DocumentVersion.version_no, String)).where(DocumentVersion.document_id == row.id)]
    elif kind == 'platform_drafts':
        label = row.title or '无标题平台稿'
        evidence = '当前或历史修订有模拟标记，或关联待核查文章、模拟图片。'
        caution = '可能已人工编辑、审核或发布，保留所有历史，确认前不删除。'
        related = [ref('publication', PublishingRecord.id, PublishingRecord.status).where(PublishingRecord.platform_draft_id == row.id),
                   ref('review', ReviewEvent.id, literal('审核历史')).where(ReviewEvent.draft_id == row.id)]
    elif kind == 'jobs':
        label = row.job_type + ' · ' + row.status
        evidence = '任务类型或载荷标记为模拟；旧版 writing 无 mode 也属于模拟。'
        related = [ref('asset', MediaAsset.id, MediaAsset.original_name).where(MediaAsset.job_id == row.id),
                   ref('candidate', Idea.id, Idea.title).where(Idea.source_notes == 'Mock · ' + str(row.id)),
                   ref('audit', AIRun.id, AIRun.task_type).where(AIRun.id == row.id)]
        for key, model, title, name in [('document_id', Document, Document.title, 'document'),
                                        ('draft_id', PlatformDraft, func.coalesce(PlatformDraft.title, '平台稿'), 'platform_draft')]:
            try:
                id = UUID(row.payload.get(key) or '')
            except (ValueError, TypeError, AttributeError):
                continue
            related.append(ref(name, model.id, title).where(model.id == id))
    else:
        label, evidence = row.task_type + ' · ' + row.status, '调用记录类型或关联任务被标记为模拟。'
        caution = '调用记录用于审计，不能据此认定关联文章可删除。'
    total, references = await reference_list(db, related)
    return Entry(id=row.id, label=label, evidence=evidence, caution=caution, reference_count=total,
                 references=references, references_more=total > len(references))


async def inventory(db, kind: Kind, page: int):
    statements = queries()
    counts = {key: await db.scalar(select(func.count()).select_from(query.subquery())) for key, query in statements.items()}
    query = statements[kind]
    model = query.column_descriptions[0]['entity']
    rows = (await db.scalars(query.order_by(model.created_at.desc(), model.id).offset((page - 1) * 20).limit(21))).all()
    return Inventory(generated_at=await db.scalar(select(func.now())), counts=counts, kind=kind, page=page,
                     more=len(rows) > 20, entries=[await entry(db, kind, row) for row in rows[:20]])
