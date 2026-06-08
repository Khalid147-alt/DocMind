"""SQLite (aiosqlite) connection pool + schema bootstrap.

We deliberately keep the API surface narrow and *asyncpg-ish* so that the
router code can later be ported to Postgres without rewriting call sites:

    async with get_db() as db:
        row    = await db.fetchrow("SELECT ...", arg1, arg2)
        rows   = await db.fetch   ("SELECT ...", arg1)
        value  = await db.fetchval("SELECT COUNT(*) ...", arg1)
        await db.execute("INSERT ...", arg1, arg2)

SQLite uses '?' placeholders while asyncpg uses '$1, $2'. The `_Conn` wrapper
rewrites '$N' → '?' on every call so router code can stay written in the
asyncpg dialect described in the spec.
"""
from __future__ import annotations

import re
import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import aiosqlite

from config import settings


# --- SQL dialect glue --------------------------------------------------------

_PLACEHOLDER_RE = re.compile(r"\$(\d+)")


def _translate(sql: str) -> str:
    """Rewrite asyncpg-style '$1, $2, ...' placeholders to SQLite '?'.

    asyncpg also accepts mixed/repeated indices, but we don't use that here.
    The substitution is positional: '$1' becomes the first '?', etc.
    """
    return _PLACEHOLDER_RE.sub("?", sql)


def _adapt(value: Any) -> Any:
    """Coerce Python values that aiosqlite doesn't bind natively."""
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


class _Conn:
    """Thin asyncpg-compatible wrapper around an aiosqlite.Connection."""

    def __init__(self, conn: aiosqlite.Connection):
        self._conn = conn

    async def execute(self, sql: str, *args: Any) -> None:
        await self._conn.execute(_translate(sql), tuple(_adapt(a) for a in args))
        await self._conn.commit()

    async def fetchrow(self, sql: str, *args: Any) -> aiosqlite.Row | None:
        async with self._conn.execute(
            _translate(sql), tuple(_adapt(a) for a in args)
        ) as cur:
            return await cur.fetchone()

    async def fetch(self, sql: str, *args: Any) -> list[aiosqlite.Row]:
        async with self._conn.execute(
            _translate(sql), tuple(_adapt(a) for a in args)
        ) as cur:
            return list(await cur.fetchall())

    async def fetchval(self, sql: str, *args: Any) -> Any:
        row = await self.fetchrow(sql, *args)
        if row is None:
            return None
        return row[0]


# --- Pool / lifecycle --------------------------------------------------------
#
# aiosqlite gives us one async connection at a time; SQLite itself serializes
# writes. For this app's load (a single dev box / HF free tier) we use one
# shared connection guarded by aiosqlite's internal queue, which is the same
# pattern used by FastAPI's own SQLite examples. If we move to Postgres we
# swap this module for an asyncpg pool — call sites don't change.

_conn: aiosqlite.Connection | None = None


async def connect() -> None:
    """Open the shared connection and initialize the schema."""
    global _conn
    if _conn is not None:
        return
    _conn = await aiosqlite.connect(settings.sqlite_path)
    _conn.row_factory = aiosqlite.Row
    # Sensible defaults for a small web app.
    await _conn.execute("PRAGMA journal_mode = WAL")
    await _conn.execute("PRAGMA foreign_keys = ON")
    await _init_schema(_conn)


async def disconnect() -> None:
    global _conn
    if _conn is not None:
        await _conn.close()
        _conn = None


@asynccontextmanager
async def get_db() -> AsyncIterator[_Conn]:
    """FastAPI dependency-friendly context manager.

    Usage as a dependency::

        async def endpoint(db = Depends(get_db_dep)):
            await db.execute(...)
    """
    if _conn is None:
        raise RuntimeError("Database not connected — did startup run?")
    yield _Conn(_conn)


async def get_db_dep() -> AsyncIterator[_Conn]:
    """FastAPI `Depends` shim (yields the same wrapper as `get_db`)."""
    async with get_db() as db:
        yield db


# --- Schema ------------------------------------------------------------------
#
# This is the SQLite mirror of the Postgres schema in the project spec.
# Notable translations:
#   * UUID PKs → TEXT, generated app-side (uuid.uuid4().hex-style) since SQLite
#     has no gen_random_uuid(). We expose helpers for that below.
#   * TIMESTAMPTZ DEFAULT NOW() → TEXT DEFAULT CURRENT_TIMESTAMP (ISO-8601 UTC).
#   * JSONB → TEXT (we'll json.dumps before insert, json.loads on read).
#   * ON DELETE CASCADE works in SQLite once `PRAGMA foreign_keys = ON`.

_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT UNIQUE NOT NULL,
        hashed_password TEXT NOT NULL,
        full_name TEXT,
        plan TEXT NOT NULL DEFAULT 'free',
        lemonsqueezy_customer_id TEXT,
        lemonsqueezy_subscription_id TEXT,
        subscription_status TEXT NOT NULL DEFAULT 'inactive',
        token_version INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS documents (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        filename TEXT NOT NULL,
        file_size_bytes INTEGER,
        page_count INTEGER,
        chroma_collection_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'processing',
        uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS queries (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        question TEXT NOT NULL,
        answer TEXT,
        sources TEXT,  -- JSON-encoded list
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_documents_user ON documents(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_queries_user ON queries(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_queries_doc ON queries(document_id)",
]


async def _init_schema(conn: aiosqlite.Connection) -> None:
    for stmt in _SCHEMA:
        await conn.execute(stmt)
    await _run_migrations(conn)
    await conn.commit()


# --- Tiny in-place migrations ------------------------------------------------
#
# We don't pull in Alembic for the SQLite path — instead we additively patch
# columns the original CREATE TABLE may have missed (the dev DB from Step 1
# predates `token_version`). Each migration is idempotent: we check whether
# the column already exists before adding it.

async def _column_exists(
    conn: aiosqlite.Connection, table: str, column: str
) -> bool:
    async with conn.execute(f"PRAGMA table_info({table})") as cur:
        return any(row[1] == column for row in await cur.fetchall())


async def _run_migrations(conn: aiosqlite.Connection) -> None:
    if not await _column_exists(conn, "users", "token_version"):
        # SQLite forbids non-constant DEFAULTs in ALTER TABLE ADD COLUMN, but
        # an integer literal is fine.
        await conn.execute(
            "ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0"
        )


def new_id() -> str:
    """App-side UUID generator (Postgres uses gen_random_uuid())."""
    return str(uuid.uuid4())
