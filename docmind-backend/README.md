---
title: DocMind API
emoji: 📄
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
---

# DocMind API

Backend for **DocMind** — a multi-tenant RAG SaaS where users upload PDFs and
ask questions with cited, page-level answers.

- **Framework**: FastAPI (async)
- **Vector store**: ChromaDB (per-document collections), persisted on disk
- **Embeddings**: `sentence-transformers/all-MiniLM-L6-v2` (baked into the image)
- **LLM**: Google Gemini 2.5 Flash
- **DB**: SQLite via aiosqlite (auto-initialized on startup)
- **Auth**: JWT (HS256) in httpOnly cookies, access + rotating refresh

The container serves on **port 7860** (HF Spaces convention).

## Endpoints

| Path | Notes |
|------|-------|
| `GET /health` | Liveness + DB/Chroma/model status |
| `GET /warmup` | Force-load the embedding model (soften cold start) |
| `GET /docs` | OpenAPI / Swagger UI |
| `/auth/*` | register, login, refresh, logout, me |
| `/documents/*` | upload, list, get, status, delete |
| `/queries/*` | ask, history |
| `/billing/*` | checkout, webhook, portal, mock-activate, status |

## Configuration (Space Secrets)

Set these under **Settings → Variables and secrets**. Never commit `.env`.

| Secret | Required | Purpose |
|--------|----------|---------|
| `SECRET_KEY` | **Yes** | JWT signing key. Generate: `openssl rand -hex 32` |
| `GEMINI_API_KEY` | **Yes** | Google Gemini key. Without it, `/queries/ask` returns 503. |
| `FRONTEND_URL` | **Yes** | Your Vercel URL, e.g. `https://docmind.vercel.app`. Drives CORS + cookie `SameSite`/`Secure`. |
| `LEMONSQUEEZY_API_KEY` | No | Leave blank for **mock billing mode** (demo). Set to enable real checkout. |
| `LEMONSQUEEZY_WEBHOOK_SECRET` | If billing | HMAC secret for webhook verification. |
| `LS_STORE_ID` | If billing | LemonSqueezy store id. |
| `LS_PRO_VARIANT_ID` | If billing | The Pro plan variant id. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | Default 30. |
| `REFRESH_TOKEN_EXPIRE_DAYS` | No | Default 7. |
| `CHROMA_PERSIST_PATH` | No | Default `./chroma_db`. |

> **Cookies across origins**: because the frontend (Vercel) and backend (this
> Space) are different origins, set `FRONTEND_URL` to the **https** Vercel URL.
> The auth layer then issues `SameSite=None; Secure` cookies so they round-trip;
> on `http://localhost` it falls back to `SameSite=Lax`.

## Persistence note

The SQLite DB and Chroma store live on the Space's ephemeral disk. On the free
tier these are **wiped when the Space restarts/rebuilds** — fine for a portfolio
demo, but attach persistent storage for anything you care about keeping.

See `DEPLOY.md` for full step-by-step deployment instructions.
