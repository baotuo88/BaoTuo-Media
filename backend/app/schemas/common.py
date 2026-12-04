from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DTO(BaseModel):
    model_config = ConfigDict(extra='forbid', from_attributes=True)


class Result[T](DTO):
    data: T


class Error(DTO):
    code: str
    message: str


class ErrorResponse(DTO):
    error: Error


class Pagination(DTO):
    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=100)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


class Page[T](Pagination):
    items: list[T]
    total: int = Field(ge=0)


class Health(DTO):
    status: Literal['ok'] = 'ok'
    database: Literal['up'] = 'up'
