from time import perf_counter
import logging
from secrets import compare_digest

from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse


log = logging.getLogger(__name__)

def configure_middleware(app, settings):
    @app.middleware("http")
    async def demo_access(request, call_next):
        token = settings.demo_access_token.get_secret_value()
        if token and request.url.path != "/health":
            supplied = request.headers.get("Authorization", "")
            if not compare_digest(supplied.encode(), f"Bearer {token}".encode()):
                return JSONResponse(status_code=401, content={"detail": "Enter the demo access code to continue."},
                                    headers={"WWW-Authenticate": "Bearer"})
        return await call_next(request)

    @app.middleware("http")
    async def request_metrics(request, call_next):
        started = perf_counter()
        response = await call_next(request)
        if request.method != "GET" or response.status_code >= 400:
            log.info("http_request", extra={"fields": {"method": request.method, "path": request.url.path,
                "status": response.status_code, "latency_ms": round((perf_counter() - started) * 1000, 2)}})
        return response

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        log.error("unhandled_request_error", extra={"fields": {"path": request.url.path, "error_type": type(exc).__name__}})
        return JSONResponse(status_code=500, content={"detail": "An internal processing error occurred. Check server logs and retry."})

    app.add_middleware(CORSMiddleware, allow_origins=[str(settings.frontend_origin).rstrip("/")],
                       allow_methods=["GET", "POST", "DELETE"], allow_headers=["Content-Type", "Authorization"])
