"""Non-secret administrator preferences; shared by HTTP and maintenance processes."""
import os

from pydantic import Field
from app.models import AppSetting
from app.schemas.common import DTO

KEY = 'system.preferences.v1'


class Preferences(DTO):
    media_quota_mib: int = Field(1024, ge=32, le=1048576)
    media_upload_mib: int = Field(8, ge=1, le=24)
    media_warn_percent: int = Field(80, ge=1, le=100)
    media_retain_days: int = Field(30, ge=1, le=3650)
    queue_concurrency: int = Field(1, ge=1, le=4)
    keep_daily: int = Field(7, ge=1, le=365)
    keep_weekly: int = Field(4, ge=1, le=104)
    keep_monthly: int = Field(6, ge=1, le=120)


def defaults() -> Preferences:
    fields = {'media_quota_mib':'MEDIA_QUOTA_MIB', 'media_upload_mib':'MEDIA_UPLOAD_MIB',
              'media_warn_percent':'MEDIA_WARN_PERCENT', 'media_retain_days':'MEDIA_RETAIN_DAYS',
              'keep_daily':'BT_KEEP_DAILY', 'keep_weekly':'BT_KEEP_WEEKLY', 'keep_monthly':'BT_KEEP_MONTHLY'}
    return Preferences(**{key:int(os.environ[var]) for key,var in fields.items() if var in os.environ})


async def preferences(db) -> Preferences:
    row = await db.get(AppSetting, KEY)
    return Preferences.model_validate(row.value_json) if row else defaults()


async def configure_store(db, store) -> None:
    row = await db.get(AppSetting, KEY)
    if row:  # Preserve existing environment and injected test limits unless explicitly saved.
        settings = Preferences.model_validate(row.value_json)
        store.quota = settings.media_quota_mib * 1024**2
        store.upload_limit = settings.media_upload_mib * 1024**2
        store.warn, store.days = settings.media_warn_percent, settings.media_retain_days
