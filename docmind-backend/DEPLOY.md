# Deploying DocMind

Two pieces: the **backend** (FastAPI) on a HuggingFace Space, and the
**frontend** (Next.js) on Vercel. Deploy the backend first so you know its URL.

---

## 1. Backend → HuggingFace Spaces

### 1.1 Create the Space

1. https://huggingface.co/new-space
2. **SDK: Docker** → *Blank* template.
3. Name it, e.g. `your-name/docmind-api`.

The Space gets a git remote like `https://huggingface.co/spaces/your-name/docmind-api`.

### 1.2 Set secrets

In the Space, **Settings → Variables and secrets**, add (see `README.md` for the
full table):

```
SECRET_KEY=<openssl rand -hex 32>
GEMINI_API_KEY=<your Gemini key>
FRONTEND_URL=https://<your-app>.vercel.app
# Optional — leave LEMONSQUEEZY_API_KEY blank for mock billing mode:
# LEMONSQUEEZY_API_KEY=...
# LEMONSQUEEZY_WEBHOOK_SECRET=...
# LS_STORE_ID=...
# LS_PRO_VARIANT_ID=...
```

> You can set `FRONTEND_URL` to a placeholder now and update it after Vercel
> gives you the real URL (step 2). Changing a secret triggers a rebuild.

### 1.3 Push the backend

Push **only the `docmind-backend/` contents** to the Space root (the `Dockerfile`
and `README.md` must sit at the repo root for HF to pick them up):

```bash
cd docmind-backend
git init
git remote add space https://huggingface.co/spaces/your-name/docmind-api
git add .
git commit -m "DocMind backend"
git push space main
```

`.gitignore` and `.dockerignore` already exclude `.env`, `*.db`, `chroma_db/`,
and `.venv/`, so no local state or secrets are shipped.

### 1.4 First build

The build pre-downloads MiniLM (~90MB) into the image, so the first build takes
a few minutes. Watch the **Logs** tab.

### 1.5 Verify

Your API is at `https://your-name-docmind-api.hf.space`.

```bash
curl https://your-name-docmind-api.hf.space/health
# {"status":"ok","db":"connected","chroma":"...","model_loaded": true|false}
```

`model_loaded` may be `false` for the first few seconds while the background
warmup runs. Force it:

```bash
curl https://your-name-docmind-api.hf.space/warmup
# {"warmed": true, "model_loaded": true}
```

---

## 2. Frontend → Vercel

1. Import the repo (or the `docmind-frontend/` subdirectory) at https://vercel.com/new.
2. **Environment Variables**:
   ```
   NEXT_PUBLIC_API_URL=https://your-name-docmind-api.hf.space
   ```
3. Deploy. Vercel gives you `https://<your-app>.vercel.app`.
4. **Go back to the HF Space** and set `FRONTEND_URL` to that exact Vercel URL
   (no trailing slash). This is required for CORS and for cross-site cookies to
   work. The Space rebuilds.

---

## 3. Smoke-test the deployed stack

- Register → confirm you land on the dashboard (cookies set across origins).
- Upload a PDF → status goes `processing` → `ready`.
- Ask a question → answer contains `(Page N)` citations.
- (Mock billing) Billing → Upgrade → Simulate Payment → plan flips to Pro.

If register "works" but you're immediately logged out, the cookie didn't stick:
double-check `FRONTEND_URL` is the **https** Vercel origin and that
`NEXT_PUBLIC_API_URL` points at the Space.

---

## Notes & gotchas

- **Cold starts**: free Spaces sleep. The first request after wake triggers the
  background warmup; ping `/warmup` from the frontend on app load to hide the
  latency from the user's first upload.
- **Ephemeral disk**: the SQLite DB and Chroma store reset on rebuild/restart on
  the free tier. Attach persistent storage for durable data.
- **Single worker**: the Dockerfile runs one uvicorn worker on purpose — SQLite
  and the in-process Chroma client aren't safe to share across processes.
- **Webhooks** (real billing): point the LemonSqueezy webhook at
  `https://your-name-docmind-api.hf.space/billing/webhook` and use the same
  secret you set in `LEMONSQUEEZY_WEBHOOK_SECRET`.
