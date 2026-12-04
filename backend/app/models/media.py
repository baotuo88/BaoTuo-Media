from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class VersionImage(Base):
    __tablename__ = 'version_images'
    __table_args__ = (sa.CheckConstraint('position >= 0'), sa.Index('idx_version_images_asset','asset_id'))
    version_id: Mapped[UUID] = mapped_column(sa.ForeignKey('document_versions.id',ondelete='CASCADE'),primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[UUID] = mapped_column(sa.ForeignKey('media_assets.id',ondelete='RESTRICT'))
    purpose: Mapped[str] = mapped_column(sa.String(24))
