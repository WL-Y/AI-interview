"""FastAPI application factory."""

import logging
import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import interview, learning
from app.services.interview_flow import SessionError
from app.core.startup import run_startup_checks
from app.services.llm_service import has_real_llm, llm_pool

logger = logging.getLogger(__name__)


async def _cleanup_sessions():
    while True:
        await asyncio.sleep(60)
        await asyncio.to_thread(interview.sessions.cleanup)


@asynccontextmanager
async def lifespan(app: FastAPI):
    run_startup_checks()
    task = asyncio.create_task(_cleanup_sessions())
    try:
        async with llm_pool():
            yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


# ── App ──────────────────────────────────────────────────

def create_app() -> FastAPI:
    app = FastAPI(
        title="AI 面试 Agent",
        version="0.3.0",
        lifespan=lifespan,
    )

    # CORS — allow Next.js dev server
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def no_cache_interviews(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "private, no-store"
        return response

    # Register routers
    app.include_router(learning.router, prefix="/api/learning", tags=["learning"])
    app.include_router(interview.router, prefix="/api/interview", tags=["interview"])

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        # Validation errors can otherwise echo an incomplete request, including its password.
        if request.url.path.startswith("/api/learning/"):
            return JSONResponse(status_code=422, content={"detail": "请检查输入是否完整、格式是否正确"})
        return await request_validation_exception_handler(request, exc)

    @app.exception_handler(SessionError)
    async def session_error(request: Request, exc: SessionError):
        return JSONResponse(status_code=exc.status, content={"detail": str(exc)})

    # ── Global error handler ─────────────────────────────
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled request error: %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "error": "internal_error",
                "message": str(exc) if app.debug else "服务器内部错误，请稍后重试。",
            },
        )

    # ── Health check ─────────────────────────────────────
    @app.get("/health")
    async def health():
        return {
            "status": "ok",
            "version": "0.3.0",
            "llm": "real" if has_real_llm() else "mock",
        }

    return app


app = create_app()
