from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.schemas.common import Error, ErrorResponse
from app.services.auth import AuthError
from app.services.provider_keys import AIError


class DatabaseUnavailable(Exception):
    pass


def failure(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    body = ErrorResponse(error=Error(code=code, message=message))
    return JSONResponse(body.model_dump(), status_code=status, headers=headers)


def register_errors(app: FastAPI) -> None:
    @app.exception_handler(AIError)
    async def ai_error(_: Request, exc: AIError) -> JSONResponse:
        return failure(exc.status, exc.code, exc.message)

    @app.exception_handler(AuthError)
    async def auth(_: Request, exc: AuthError) -> JSONResponse:
        return failure(exc.status, exc.code, exc.message, {'Retry-After': str(exc.retry)} if exc.retry else None)

    @app.exception_handler(DatabaseUnavailable)
    async def unavailable(_: Request, exc: DatabaseUnavailable) -> JSONResponse:
        return failure(503, 'database_unavailable', 'Database is unavailable')

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        return failure(422, 'validation_error', 'Invalid request parameters')

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        return failure(exc.status_code, f'http_{exc.status_code}', 'HTTP request failed', exc.headers)

    @app.exception_handler(Exception)
    async def internal(_: Request, exc: Exception) -> JSONResponse:
        return failure(500, 'internal_error', 'Internal server error')
