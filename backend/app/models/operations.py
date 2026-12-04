from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ReviewEvent(Base):
    __tablename__ = 'review_events'
    __table_args__ = (sa.ForeignKeyConstraint(['draft_id','version'], ['platform_revisions.draft_id','platform_revisions.number'], ondelete='RESTRICT'),
                      sa.Index('idx_review_events_draft','draft_id','created_at'),)
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=sa.text('gen_random_uuid()'))
    draft_id: Mapped[UUID]
    version: Mapped[int]
    action: Mapped[str] = mapped_column(sa.String(20))
    before: Mapped[str] = mapped_column(sa.String(30))
    after: Mapped[str] = mapped_column(sa.String(30))
    actor_id: Mapped[UUID] = mapped_column(sa.ForeignKey('app_users.id',ondelete='RESTRICT'))
    actor_name: Mapped[str] = mapped_column(sa.String(80))
    note: Mapped[str] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True),server_default=sa.func.now())


class ManualMetric(Base):
    __tablename__ = 'manual_metrics'
    __table_args__ = (sa.UniqueConstraint('record_id','kind','observed_at'),sa.CheckConstraint('value BETWEEN 0 AND 1000000000000'),)
    id: Mapped[UUID] = mapped_column(primary_key=True,server_default=sa.text('gen_random_uuid()'))
    record_id: Mapped[UUID] = mapped_column(sa.ForeignKey('publishing_records.id',ondelete='RESTRICT'))
    kind: Mapped[str] = mapped_column(sa.String(64))
    value: Mapped[int] = mapped_column(sa.BigInteger)
    observed_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    notes: Mapped[str] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True),server_default=sa.func.now())
