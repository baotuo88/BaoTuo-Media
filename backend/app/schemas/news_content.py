from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.schemas.common import DTO, Page


class ContentOrder(DTO):
    request_id: UUID
    rights_confirmed: Literal[True]
    rights_basis_url: str = Field(min_length=1, max_length=2048)
    rights_note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    retention_days: int = Field(7, ge=1, le=30)


class ContentView(DTO):
    news_item_id: UUID
    extraction_status: str
    body_text: str | None
    body_hash: str | None
    byte_count: int
    char_count: int
    engine: str | None
    engine_version: str | None
    extracted_at: datetime | None
    safe_error_code: str | None
    rights_status: str
    retention_expires_at: datetime | None


class ContentExtractionAttempt(DTO):
    engine: Literal['trafilatura', 'newspaper4k']
    version: str
    attempted_at: datetime
    status: Literal['success', 'failed']
    safe_error_code: str | None = None
    job_attempt: int = Field(ge=1, le=3)


class ContentJobView(DTO):
    id: UUID
    news_item_id: UUID
    status: str
    attempts: int
    safe_error_code: str | None
    created_at: datetime
    updated_at: datetime
    run_after: datetime
    rights_basis_url: str
    rights_note: str
    rights_confirmed_at: datetime
    retention_expires_at: datetime
    last_attempt_at: datetime | None
    trafilatura_version: str
    newspaper4k_version: str | None = None
    pipeline_version: str
    extraction_attempts: list[ContentExtractionAttempt] = Field(default_factory=list)


class ContentJobPage(Page[ContentJobView]):
    pass
