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
from app.services.real_image_jobs import RealImageWorker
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
from app.services.platform_ai import PlatformAIWorker
from app.api.platform_ai import router as platform_ai_router
from app.services.illustrations import IllustrationWorker
from app.api.illustrations import router as illustration_router
from app.api.covers import router as cover_router
from app.api.news import router as news_router
from app.services.news_hotlists import HotListAdapterRegistry
from app.services.news_fetch import SafeNewsFetcher
from app.services.news_hotlist_jobs import NewsHotlistWorker
from app.services.news_content_jobs import NewsContentWorker
from app.services.news_analysis import NewsAIWorker
from app.api.news_intelligence import router as news_intelligence_router


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings or Settings.from_env()
        app.state.db = Database(app.state.settings)
        app.state.news_hotlists = HotListAdapterRegistry()
        app.state.news_fetcher = SafeNewsFetcher()
        app.state.news_hotlist_worker = NewsHotlistWorker(
            app.state.db.sessions, app.state.news_hotlists, app.state.news_fetcher,
        )
        app.state.news_hotlist_worker.kick()
        app.state.news_content_worker = NewsContentWorker(app.state.db.sessions, app.state.news_fetcher)
        app.state.news_content_worker.kick()
        app.state.ai = AIService(app.state.db.sessions)
        app.state.news_ai = NewsAIWorker(app.state.ai)
        app.state.news_ai.kick()
        app.state.writing = WritingWorker(app.state.ai)
        app.state.platform = PlatformWorker(app.state.ai)
        app.state.platform_ai = PlatformAIWorker(app.state.ai)
        app.state.illustrations = IllustrationWorker(app.state.ai)
        app.state.images = ImageWorker(app.state.ai,LocalImages())
        app.state.real_images = RealImageWorker(app.state.ai, app.state.images.store)
        try:
            yield
        finally:
            await app.state.news_ai.close()
            await app.state.news_content_worker.close()
            await app.state.news_hotlist_worker.close()
            await app.state.illustrations.close()
            await app.state.platform_ai.close()
            await app.state.real_images.close()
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
    app.include_router(platform_ai_router)
    app.include_router(illustration_router)
    app.include_router(cover_router)
    app.include_router(operations_router)
    app.include_router(system_router)
    app.include_router(news_router)
    app.include_router(news_intelligence_router)
    return app


app = create_app()
