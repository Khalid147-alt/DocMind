"""Documents router: upload, list, get, status, delete.

Upload semantics
----------------
1. Request comes in with the file. We validate content-type and size before
   reading anything heavy into memory.
2. We insert a `documents` row in `processing` state and return its id
   immediately. The frontend polls /documents/{id}/status.
3. The actual parse + embed work runs in a FastAPI BackgroundTask. The task
   wraps the CPU-bound MiniLM encode in `asyncio.to_thread` so a 50-page PDF
   embedding doesn't block other requests on the event loop.
4. On success the row moves to `ready`; on any exception it moves to
   `failed`. We log the failure server-side but don't leak details to the
   client — `GET /documents/{id}/status` just reports the status string.

Free-plan limit gating happens via `check_document_limit` (Step 2 dependency)
on the upload endpoint. The other endpoints use the lighter
`get_current_user` so users can still view/delete documents at the cap.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    UploadFile,
    status,
)
from pydantic import BaseModel

import database
from dependencies import check_document_limit, get_current_user
from services.pdf_parser import extract_chunks
from services.rag import delete_document, get_collection_name, index_document


router = APIRouter(prefix="/documents", tags=["documents"])
log = logging.getLogger("docmind.documents")

# Hard limits — kept here so the API and the UI can stay in sync without
# magic numbers being scattered.
MAX_PDF_BYTES = 10 * 1024 * 1024  # 10 MB per spec
ACCEPTED_CONTENT_TYPE = "application/pdf"


# --- Schemas -----------------------------------------------------------------

class DocumentOut(BaseModel):
    id: str
    filename: str
    file_size_bytes: int | None
    page_count: int | None
    status: str
    uploaded_at: str


class UploadResponse(BaseModel):
    document_id: str
    status: str


class StatusResponse(BaseModel):
    id: str
    status: str
    page_count: int | None


def _doc_out(row: dict) -> DocumentOut:
    return DocumentOut(
        id=row["id"],
        filename=row["filename"],
        file_size_bytes=row["file_size_bytes"],
        page_count=row["page_count"],
        status=row["status"],
        uploaded_at=row["uploaded_at"],
    )


# --- Background indexing task -----------------------------------------------

async def _process_document(
    user_id: str, doc_id: str, pdf_bytes: bytes
) -> None:
    """Parse a PDF, embed it, persist Chroma collection + DB row update.

    Both `extract_chunks` and `index_document` are synchronous CPU-bound
    calls. We push them through `asyncio.to_thread` so other requests on
    this worker don't stall while a large PDF is being processed.
    """
    # We open a fresh DB handle from the global connection wrapper. The
    # wrapper is a thin shim around the single shared aiosqlite connection,
    # so this is cheap and thread-safe via aiosqlite's own queue.
    try:
        chunks = await asyncio.to_thread(extract_chunks, pdf_bytes)
    except ValueError as exc:
        # Empty / scanned PDF — mark failed and stop.
        log.warning("PDF parse failed for doc %s: %s", doc_id, exc)
        async with database.get_db() as db:
            await db.execute(
                "UPDATE documents SET status='failed' WHERE id=$1", doc_id
            )
        return
    except Exception as exc:  # noqa: BLE001 — record & move on
        log.exception("PDF parse crashed for doc %s: %s", doc_id, exc)
        async with database.get_db() as db:
            await db.execute(
                "UPDATE documents SET status='failed' WHERE id=$1", doc_id
            )
        return

    page_count = max(c["page"] for c in chunks)

    try:
        await asyncio.to_thread(index_document, user_id, doc_id, chunks)
    except Exception as exc:  # noqa: BLE001
        log.exception("Indexing crashed for doc %s: %s", doc_id, exc)
        async with database.get_db() as db:
            await db.execute(
                "UPDATE documents SET status='failed' WHERE id=$1", doc_id
            )
        return

    collection_id = get_collection_name(user_id, doc_id)
    async with database.get_db() as db:
        await db.execute(
            """
            UPDATE documents
            SET status='ready', page_count=$1, chroma_collection_id=$2
            WHERE id=$3
            """,
            page_count,
            collection_id,
            doc_id,
        )


# --- Endpoints ---------------------------------------------------------------

@router.post(
    "/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    user: dict = Depends(check_document_limit),
    db: Any = Depends(database.get_db_dep),
):
    """Accept a PDF, persist a `processing` row, kick off background indexing."""
    if file.content_type != ACCEPTED_CONTENT_TYPE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files are accepted (content-type must be application/pdf)",
        )

    content = await file.read()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Empty file",
        )
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File exceeds {MAX_PDF_BYTES // (1024 * 1024)}MB limit",
        )

    doc_id = database.new_id()
    # We populate `chroma_collection_id` at insert time using the final name —
    # we know both ids already, no need to write a placeholder and update later.
    collection_id = get_collection_name(user["id"], doc_id)
    await db.execute(
        """
        INSERT INTO documents
            (id, user_id, filename, file_size_bytes, chroma_collection_id, status)
        VALUES ($1, $2, $3, $4, $5, 'processing')
        """,
        doc_id,
        user["id"],
        file.filename or "document.pdf",
        len(content),
        collection_id,
    )

    background_tasks.add_task(
        _process_document, user["id"], doc_id, content
    )

    return UploadResponse(document_id=doc_id, status="processing")


@router.get("", response_model=list[DocumentOut])
async def list_documents(
    user: Annotated[dict, Depends(get_current_user)],
    db: Any = Depends(database.get_db_dep),
):
    """All documents belonging to the caller, newest first."""
    rows = await db.fetch(
        """
        SELECT * FROM documents
        WHERE user_id=$1
        ORDER BY uploaded_at DESC
        """,
        user["id"],
    )
    return [_doc_out(dict(r)) for r in rows]


@router.get("/{doc_id}", response_model=DocumentOut)
async def get_document(
    doc_id: str,
    user: Annotated[dict, Depends(get_current_user)],
    db: Any = Depends(database.get_db_dep),
):
    row = await db.fetchrow(
        "SELECT * FROM documents WHERE id=$1 AND user_id=$2",
        doc_id,
        user["id"],
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Document not found"
        )
    return _doc_out(dict(row))


@router.get("/{doc_id}/status", response_model=StatusResponse)
async def get_document_status(
    doc_id: str,
    user: Annotated[dict, Depends(get_current_user)],
    db: Any = Depends(database.get_db_dep),
):
    """Lightweight poll endpoint for the frontend's upload card."""
    row = await db.fetchrow(
        "SELECT id, status, page_count FROM documents WHERE id=$1 AND user_id=$2",
        doc_id,
        user["id"],
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Document not found"
        )
    return StatusResponse(
        id=row["id"], status=row["status"], page_count=row["page_count"]
    )


@router.delete("/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document_endpoint(
    doc_id: str,
    user: Annotated[dict, Depends(get_current_user)],
    db: Any = Depends(database.get_db_dep),
):
    """Remove the document row and its Chroma collection.

    ON DELETE CASCADE on `queries.document_id` (Step 1 schema) tears down
    the related query history automatically.
    """
    row = await db.fetchrow(
        "SELECT id FROM documents WHERE id=$1 AND user_id=$2",
        doc_id,
        user["id"],
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Document not found"
        )

    # Delete DB row first; even if Chroma cleanup hiccups we don't want the
    # row sticking around. delete_document is idempotent (Step 4 design).
    await db.execute("DELETE FROM documents WHERE id=$1", doc_id)
    # Run the Chroma cleanup off-thread; it's synchronous filesystem I/O.
    await asyncio.to_thread(delete_document, user["id"], doc_id)
