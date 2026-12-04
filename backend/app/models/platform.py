from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PlatformRevision(Base):
    __tablename__ = 'platform_revisions'
    draft_id: Mapped[UUID] = mapped_column(sa.ForeignKey('platform_drafts.id', ondelete='CASCADE'), primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    content: Mapped[dict] = mapped_column(JSONB)
    reason: Mapped[str] = mapped_column(sa.String(32))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class PlatformImage(Base):
    __tablename__ = 'platform_images'
    __table_args__ = (sa.ForeignKeyConstraint(['draft_id','number'], ['platform_revisions.draft_id','platform_revisions.number'], ondelete='CASCADE'),
                      sa.Index('idx_platform_images_asset','asset_id'), sa.CheckConstraint('position >= 0'))
    draft_id: Mapped[UUID] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[UUID] = mapped_column(sa.ForeignKey('media_assets.id', ondelete='RESTRICT'))
    purpose: Mapped[str] = mapped_column(sa.String(24))
    caption: Mapped[str] = mapped_column(sa.Text())
    sha256: Mapped[str | None] = mapped_column(sa.String(64))


class PlatformDerivative(Base):
    __tablename__ = 'platform_derivatives'
    asset_id: Mapped[UUID] = mapped_column(sa.ForeignKey('media_assets.id', ondelete='CASCADE'),primary_key=True)
    original_id: Mapped[UUID] = mapped_column(sa.ForeignKey('media_assets.id', ondelete='RESTRICT'), index=True)
    crop: Mapped[dict] = mapped_column(JSONB)
