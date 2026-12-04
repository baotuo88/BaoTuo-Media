from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router
from app.api.auth import router as auth_router
from app.api.providers import router as provider_router
from app.services.ai import AIService
from app.api.writing import router as writing_router
from app.api.media import router as image_router
from app.services.image_jobs import ImageWorker
from app.services.image_store import LocalImages
from app.services.writing_jobs import WritingWorker
from app.core.config import Settings
from app.core.errors import register_errors
from app.core.logging import install_request_log
from app.db.session import Database
from app.api.platform import router as platform_router
from app.api.operations import router as operations_router
from app.api.system import router as system_router
from app.services.platform_jobs import PlatformWorker


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings or Settings.from_env()
        app.state.db = Database(app.state.settings)
        app.state.ai = AIService(app.state.db.sessions)
        app.state.writing = WritingWorker(app.state.ai)
        app.state.platform = PlatformWorker(app.state.ai)
        app.state.images = ImageWorker(app.state.ai,LocalImages())
        try:
            yield
        finally:
            await app.state.platform.close()
            await app.state.writing.close()
            await app.state.images.close()
            await app.state.db.engine.dispose()

    app = FastAPI(title='BaoTuo Media API', version='1.0.0', lifespan=lifespan,
                  docs_url='/api/docs', redoc_url='/api/redoc', openapi_url='/api/openapi.json',
                  swagger_ui_oauth2_redirect_url=None)
    register_errors(app)
    install_request_log(app)
    app.include_router(router)
    app.include_router(auth_router)
    app.include_router(provider_router)
    app.include_router(writing_router)
    app.include_router(image_router)
    app.include_router(platform_router)
    app.include_router(operations_router)
    app.include_router(system_router)
    return app


app = create_app()
