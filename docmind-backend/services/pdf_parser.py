"""PDF → page-aware chunks via PyMuPDF.

We keep the chunking semantics from the spec so each chunk maps to exactly
one page — that makes the (Page X) citations in the Gemini prompt trivial to
produce and the source-chip UX trivial to render. The trade-off (small final
chunks on short pages get dropped by the 50-char floor) is acceptable.

The parser is purely mechanical and synchronous; the upload route runs it in
a BackgroundTask, so blocking is fine.
"""
from __future__ import annotations

import re
import unicodedata
from typing import TypedDict

import fitz  # PyMuPDF


class Chunk(TypedDict):
    text: str
    page: int  # 1-indexed, matches what users see in a PDF viewer
    chunk_index: int  # monotonic over the whole document


# Match any C0/C1 control char except common whitespace (\t, \n, \r).
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
# Soft hyphen often appears mid-word in PDFs; collapse to nothing.
_SOFT_HYPHEN = "­"
_WHITESPACE_RE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    """Light cleanup that improves embedding quality without changing meaning.

    - NFC-normalize so ligatures like 'ﬁ' collapse to canonical forms (fitz can
      emit either depending on the PDF's font program).
    - Drop control characters and soft hyphens.
    - Collapse runs of whitespace to single spaces.
    """
    text = unicodedata.normalize("NFC", text)
    text = text.replace(_SOFT_HYPHEN, "")
    text = _CONTROL_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text)
    return text.strip()


def extract_chunks(
    pdf_bytes: bytes,
    *,
    chunk_size: int = 500,
    overlap: int = 50,
) -> list[Chunk]:
    """Extract per-page word chunks from a PDF byte stream.

    Each chunk holds ``chunk_size`` words at most, sliding by
    ``chunk_size - overlap`` words per step within a single page. Chunks
    shorter than 50 characters after normalization are dropped — these are
    almost always page-number footers or header runners.

    Raises:
        ValueError: if no usable text was extracted from any page (typically
            a scanned/image-only PDF). The upload route catches this and
            marks the document as ``status='failed'``.
    """
    if chunk_size <= overlap:
        raise ValueError("chunk_size must be greater than overlap")

    chunks: list[Chunk] = []
    stride = chunk_size - overlap

    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page_num, page in enumerate(doc, start=1):
            raw = page.get_text("text")
            text = _normalize(raw)
            if not text:
                continue

            words = text.split()
            if not words:
                continue

            for i in range(0, len(words), stride):
                window = words[i : i + chunk_size]
                chunk_text = " ".join(window)
                if len(chunk_text) <= 50:
                    # Skip stub chunks — usually a page footer or a tail
                    # window that's mostly redundant with the previous chunk
                    # via the overlap region.
                    continue
                chunks.append(
                    Chunk(
                        text=chunk_text,
                        page=page_num,
                        chunk_index=len(chunks),
                    )
                )
                # When the window already covered the rest of the page,
                # don't loop again to emit an empty tail.
                if i + chunk_size >= len(words):
                    break

    if not chunks:
        raise ValueError(
            "No extractable text found in PDF. "
            "Is this a scanned document? OCR is not supported."
        )

    return chunks
