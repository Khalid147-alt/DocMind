"""Queries router: ask a question against an indexed document.

The flow per spec:
  1. Verify the (document_id, user_id) row exists AND is in `ready` state.
     If it's still `processing` or `failed`, 404 (per spec's "Document not
     found or still processing"). This collapses two cases on purpose: we
     don't want clients to know whether a doc id exists if it isn't ours
     or isn't queryable yet.
  2. Retrieve top-k chunks from the per-doc Chroma collection (Step 4 API).
  3. Generate an answer with Gemini (Step 5 API).
  4. Persist the question/answer/sources tuple to the `queries` table.
  5. Return {answer, sources}.

Retrieval and generation are both synchronous, CPU- or network-bound. We
push them through `asyncio.to_thread` so a single in-flight question doesn't
block the worker for the ~1–3s that Gemini round-trips can take. Same
pattern Step 6's indexer uses.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

import database
from dependencies import get_current_user
from services.gemini import LLMError, LLMUnavailable, generate_answer
from services.rag import retrieve


router = APIRouter(prefix="/queries", tags=["queries"])
log = logging.getLogger("docmind.queries")


# --- Schemas -----------------------------------------------------------------

class AskRequest(BaseModel):
    document_id: str
    question: str = Field(min_length=1, max_length=2000)


class SourceOut(BaseModel):
    page: int
    text: str
    score: float


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceOut]


class QueryHistoryItem(BaseModel):
    id: str
    document_id: str
    question: str
    answer: str | None
    sources: list[SourceOut]
    created_at: str


# --- Endpoints ---------------------------------------------------------------

@router.post("/ask", response_model=AskResponse)
async def ask_question(
    body: AskRequest,
    user: Annotated[dict, Depends(get_current_user)],
    db: Any = Depends(database.get_db_dep),
):
    # Ownership + readiness check (collapsed on purpose — see module docstring).
    doc = await db.fetchrow(
        """
        SELECT id, status FROM documents
        WHERE id=$1 AND user_id=$2 AND status='ready'
        """,
        body.document_id,
        user["id"],
    )
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found or still processing",
        )

    # Retrieval is fast (~50ms for 5 results) but is sync CPU work — offload.
    try:
        sources = await asyncio.to_thread(
            retrieve, user["id"], body.document_id, body.question
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("retrieval crashed for doc %s: %s", body.document_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Retrieval failed",
        )

    # Gemini call: 1–3s typically, network-bound. Offload too.
    try:
        answer = await asyncio.to_thread(
            generate_answer, body.question, sources
        )
    except LLMUnavailable as exc:
        # Most common: GEMINI_API_KEY missing / placeholder. Surface clearly.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except LLMError as exc:
        log.exception("Gemini generation failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream LLM error",
        )

    # Persist for history. JSONB-equivalent is TEXT in SQLite; we serialize
    # the sources list to JSON so the schema matches the Postgres design.
    await db.execute(
        """
        INSERT INTO queries (id, user_id, document_id, question, answer, sources)
        VALUES ($1, $2, $3, $4, $5, $6)
        """,
        database.new_id(),
        user["id"],
        body.document_id,
        body.question,
        answer,
        json.dumps(sources),
    )

    return AskResponse(
        answer=answer,
        sources=[SourceOut(**s) for s in sources],
    )


@router.get("", response_model=list[QueryHistoryItem])
async def list_queries(
    user: Annotated[dict, Depends(get_current_user)],
    document_id: str | None = Query(default=None),
    db: Any = Depends(database.get_db_dep),
):
    """Return prior questions+answers, oldest-first within each conversation.

    Frontend uses this on dashboard/[docId] to repaint the chat history. We
    sort ascending so chat replay reads naturally top-to-bottom.
    """
    if document_id is not None:
        # Confirm the doc belongs to the user before exposing any rows.
        owned = await db.fetchval(
            "SELECT 1 FROM documents WHERE id=$1 AND user_id=$2",
            document_id,
            user["id"],
        )
        if not owned:
            # Don't differentiate 404 from "not yours" — same reason as /ask.
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found",
            )
        rows = await db.fetch(
            """
            SELECT id, document_id, question, answer, sources, created_at
            FROM queries
            WHERE user_id=$1 AND document_id=$2
            ORDER BY created_at ASC
            """,
            user["id"],
            document_id,
        )
    else:
        rows = await db.fetch(
            """
            SELECT id, document_id, question, answer, sources, created_at
            FROM queries
            WHERE user_id=$1
            ORDER BY created_at ASC
            """,
            user["id"],
        )

    items: list[QueryHistoryItem] = []
    for r in rows:
        r = dict(r)
        # `sources` was stored as JSON-encoded TEXT.
        srcs = json.loads(r["sources"]) if r["sources"] else []
        items.append(
            QueryHistoryItem(
                id=r["id"],
                document_id=r["document_id"],
                question=r["question"],
                answer=r["answer"],
                sources=[SourceOut(**s) for s in srcs],
                created_at=r["created_at"],
            )
        )
    return items
