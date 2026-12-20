from fastapi import FastAPI

from backend.api import documents, files, processing, questions
from backend.api.middleware import configure_middleware
from backend.core.config import Settings
from backend.core.logging import configure_logging
from backend.lifespan import lifespan


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    configure_logging()
    app = FastAPI(title="Multimodal Document Intelligence Engine", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings
    configure_middleware(app, settings)
    for router in (documents.router, files.router, processing.router, questions.router):
        app.include_router(router)

    @app.get("/health", tags=["health"])
    def health():
        return {"status": "ok"}

    return app


app = create_app()
