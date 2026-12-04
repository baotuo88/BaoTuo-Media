from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AIModel(Base):
    __tablename__ = 'ai_models'
    __table_args__ = (sa.UniqueConstraint('provider_id', 'model_type', 'name'),
                      sa.CheckConstraint("model_type IN ('text','image')"),
                      sa.CheckConstraint('NOT is_default OR is_enabled'),
                      sa.Index('uq_ai_models_default_type', 'model_type', unique=True,
                               postgresql_where=sa.text('is_default')))
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=sa.text('gen_random_uuid()'))
    provider_id: Mapped[UUID] = mapped_column(sa.ForeignKey('ai_providers.id', ondelete='CASCADE'))
    name: Mapped[str] = mapped_column(sa.String(160))
    model_type: Mapped[str] = mapped_column(sa.String(10))
    is_enabled: Mapped[bool] = mapped_column(server_default=sa.true())
    is_default: Mapped[bool] = mapped_column(server_default=sa.false())
    capabilities: Mapped[dict] = mapped_column(JSONB, server_default=sa.text("'{}'::jsonb"))
    parameters: Mapped[dict] = mapped_column(JSONB, server_default=sa.text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
