"""Gemini 2.5 Flash answer generation with page-level citations.

The contract this service guarantees to the rest of the app:

  - Input: a user question + a list of `RetrievedSource` dicts from RAG.
  - Output: a natural-language answer string that either (a) cites at least
    one page using the literal substring "(Page N)", or (b) is the verbatim
    fallback "I couldn't find this in the document." We enforce (a)/(b) at
    the prompt level — Gemini is very compliant when the rules are spelled
    out and a fallback string is provided.
  - Errors: `LLMUnavailable` if GEMINI_API_KEY isn't set (router maps to 503).
    `LLMError` for any SDK / API failure (router maps to 502 / 500 depending).

Design note on configure(): google-generativeai's `genai.configure(api_key=...)`
mutates module-global state. We call it lazily on first generate() rather than
at import time, so the app boots without a key and only fails on the first
/queries/ask. This matches the agreed "raise 503 at call time" policy.
"""
from __future__ import annotations

import threading
from typing import TypedDict

from config import settings


class _Source(TypedDict):
    text: str
    page: int
    score: float


FALLBACK_ANSWER = "I couldn't find this in the document."

# Anchor strings the prompt repeats; kept as constants so smoke tests can
# assert the prompt actually contains them without hardcoding the full body.
_CITE_RULE = "Cite specific page numbers inline using format (Page X)"


# --- Lazy SDK configuration --------------------------------------------------

_configured = False
_configure_lock = threading.Lock()


class LLMUnavailable(RuntimeError):
    """No GEMINI_API_KEY configured. Router should return 503."""


class LLMError(RuntimeError):
    """Generation failed for any other reason (API error, safety filter, ...)."""


def _looks_like_placeholder(value: str) -> bool:
    """Catch obvious placeholders so we 503 cleanly instead of letting the
    Gemini API reject them with an opaque INVALID_ARGUMENT."""
    if not value:
        return True
    lowered = value.strip().lower()
    if len(lowered) < 20:
        # Real Gemini keys are ~39 chars (AIza…). Anything shorter is almost
        # certainly a placeholder or truncated value.
        return True
    return lowered.startswith(("your_", "replace", "<", "todo", "xxxx"))


def _ensure_configured() -> None:
    global _configured
    if _configured:
        return
    with _configure_lock:
        if _configured:
            return
        if _looks_like_placeholder(settings.GEMINI_API_KEY):
            raise LLMUnavailable(
                "GEMINI_API_KEY is not set (or is a placeholder). "
                "The LLM endpoint is unavailable."
            )
        # Import inside the function so the module can be loaded even when
        # google-generativeai isn't usable (e.g. in tests that mock). The
        # SDK is named `google-generativeai` even though our env var uses
        # the more familiar GEMINI_ prefix.
        import google.generativeai as genai

        genai.configure(api_key=settings.GEMINI_API_KEY)
        _configured = True


# --- Prompt builder ----------------------------------------------------------

def _build_prompt(question: str, sources: list[_Source]) -> str:
    """Render the few-shot-free prompt the spec describes.

    Each source gets a labeled `[Page N]:` prefix so the model has a direct
    template to mirror when it cites. We deliberately keep this compact and
    deterministic — temperature is also pinned low at the call site.
    """
    context = "\n\n".join(
        f"[Page {s['page']}]: {s['text']}" for s in sources
    )
    return (
        "You are a precise document assistant. Answer ONLY from the provided "
        "context.\n"
        f"{_CITE_RULE}.\n"
        f'If the answer is not in the context, say: "{FALLBACK_ANSWER}"\n'
        "\n"
        "Context:\n"
        f"{context}\n"
        "\n"
        f"Question: {question}\n"
        "\n"
        "Answer:"
    )


# --- Public API --------------------------------------------------------------

def generate_answer(question: str, sources: list[_Source]) -> str:
    """Call Gemini 2.5 Flash on (question, sources) and return its answer.

    If `sources` is empty we shortcut to the fallback — there's nothing for
    the model to cite, and we shouldn't waste an API call on a guaranteed
    "I couldn't find this in the document." response.
    """
    if not sources:
        return FALLBACK_ANSWER

    _ensure_configured()

    import google.generativeai as genai

    prompt = _build_prompt(question, sources)
    model = genai.GenerativeModel("gemini-2.5-flash")

    try:
        response = model.generate_content(
            prompt,
            generation_config={
                "max_output_tokens": 1024,
                "temperature": 0.2,
            },
        )
    except Exception as exc:  # noqa: BLE001 — re-raise as our own type
        raise LLMError(f"Gemini generation failed: {exc!s}") from exc

    text = (response.text or "").strip()
    if not text:
        # Safety filter or empty completion — fall back so the caller never
        # gets an empty answer string.
        return FALLBACK_ANSWER
    return text
