"""DocMind FastAPI entrypoint.

Step 1 scope: lifespan-managed aiosqlite connection + schema bootstrap, plus
a /health endpoint that returns DB and (placeholder) Chroma status. Routers
are added in subsequent steps.
"""
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import database
from config import settings
from routers import auth as auth_router
from routers import documents as documents_router
from routers import queries as queries_router
from routers import billing as billing_router

log = logging.getLogger("docmind.startup")


async def _warm_embedding_model() -> None:
    """Load MiniLM off the event loop so the first query/upload isn't slow.

    Fired as a background task during lifespan startup: /health stays green
    immediately while the ~90MB model loads in a worker thread. Kept tolerant
    of failure — if the model can't load (e.g. offline build), the app still
    serves; the lazy path inside rag.py will retry on first real use.
    """
    try:
        from services import rag

        await asyncio.to_thread(rag.warmup)
        log.info("Embedding model warmed.")
    except Exception as exc:  # noqa: BLE001 — best-effort warmup
        log.warning("Embedding warmup failed (will lazy-load later): %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await database.connect()
    # Don't await — let the model warm in the background so boot/health is fast.
    warm_task = asyncio.create_task(_warm_embedding_model())
    try:
        yield
    finally:
        warm_task.cancel()
        await database.disconnect()


app = FastAPI(
    title="DocMind API",
    version="0.1.0",
    lifespan=lifespan,
)

# Frontend runs on a different origin in dev (Next.js → http://localhost:3000)
# and we'll use httpOnly cookies for auth, so credentials must be allowed.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_URL],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


app.include_router(auth_router.router)
app.include_router(documents_router.router)
app.include_router(queries_router.router)
app.include_router(billing_router.router)


@app.get("/health")
async def health() -> dict:
    """Lightweight liveness/readiness check.

    Verifies the DB connection by running a trivial query. Chroma status is
    reported as 'not_configured' until Step 4 wires it up.
    """
    db_status = "connected"
    try:
        async with database.get_db() as db:
            result = await db.fetchval("SELECT 1")
            if result != 1:
                db_status = "degraded"
    except Exception as exc:  # noqa: BLE001 — surface the reason in /health
        db_status = f"error: {exc!s}"

    chroma_status = "not_configured"
    if Path(settings.CHROMA_PERSIST_PATH).exists():
        chroma_status = "ready"

    # Report whether MiniLM is warm without triggering a load.
    from services import rag

    return {
        "status": "ok",
        "db": db_status,
        "chroma": chroma_status,
        "model_loaded": rag.is_model_loaded(),
    }


@app.get("/warmup")
async def warmup() -> dict:
    """Force-load (and await) the embedding model.

    The frontend can ping this after a likely cold start so the user's first
    upload/query doesn't eat the ~90MB model-load latency. Idempotent and safe
    to call repeatedly — returns immediately once the model is warm.
    """
    from services import rag

    if not rag.is_model_loaded():
        await asyncio.to_thread(rag.warmup)
    return {"warmed": True, "model_loaded": rag.is_model_loaded()}


@app.get("/")
async def root() -> dict:
    return {"name": "DocMind API", "version": app.version, "docs": "/docs"}
