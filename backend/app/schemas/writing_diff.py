from typing import Literal

from app.schemas.common import DTO


class ComparisonVersion(DTO):
    version: int
    title: str
    summary: str
    tags: list[str]
    status: str


class ComparisonBlock(DTO):
    id: int
    kind: Literal['equal', 'replace', 'insert', 'delete']
    before_line: int
    after_line: int
    before: str
    after: str


class VersionComparison(DTO):
    before: ComparisonVersion
    after: ComparisonVersion
    detailed: bool
    blocks: list[ComparisonBlock]
