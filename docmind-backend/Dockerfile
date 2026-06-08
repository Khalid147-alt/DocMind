# DocMind backend — HuggingFace Spaces (Docker SDK), serves on port 7860.
#
# HF Spaces runs the container as a non-root user (uid 1000) with HOME=/home/user.
# The working dir must be writable: SQLite (docmind.db) and the Chroma store
# (chroma_db/) are created there at runtime. We bake the MiniLM weights into the
# image at build time so the first /warmup after a cold start is fast and doesn't
# need network access to the HF model hub.

FROM python:3.11-slim

# --- System deps -------------------------------------------------------------
# build-essential is only needed by some transitive wheels; slim base lacks it.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

# --- Non-root user (matches HF Spaces convention) ----------------------------
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    # Keep HF/transformers caches inside the user's home (writable).
    HF_HOME=/home/user/.cache/huggingface \
    # Torch single-threaded-ish keeps the free CPU tier from thrashing.
    OMP_NUM_THREADS=2

WORKDIR /home/user/app

# --- Python deps (cached layer) ----------------------------------------------
COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# --- Pre-download MiniLM so it's baked into the image ------------------------
# Without this, the model downloads on first /warmup (slow + needs network).
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"

# --- App code ----------------------------------------------------------------
COPY --chown=user . .

# HF Spaces expects the app on 7860.
EXPOSE 7860

# Single worker: SQLite + the in-process Chroma client are not safe to share
# across worker processes. Scale vertically on the free tier.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "7860"]
