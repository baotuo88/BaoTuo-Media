from datetime import datetime
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AdminSession(Base):
    __tablename__ = 'admin_sessions'

    digest: Mapped[str] = mapped_column(sa.String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(sa.ForeignKey('app_users.id', ondelete='CASCADE'), unique=True)
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), index=True)


class LoginWindow(Base):
    __tablename__ = 'admin_login_window'
    __table_args__ = (sa.CheckConstraint('slot = 1'),)

    slot: Mapped[int] = mapped_column(sa.SmallInteger, primary_key=True, autoincrement=False)
    failures: Mapped[int] = mapped_column(sa.Integer)
    resets_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
