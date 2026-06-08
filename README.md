# DocMind

Multi-tenant RAG SaaS — upload PDFs, ask questions, get cited page-level answers.

This is a **monorepo** with two deployable apps:

| Directory | Stack | Deploys to |
|-----------|-------|------------|
| [`docmind-backend/`](./docmind-backend) | FastAPI + aiosqlite + ChromaDB + Gemini 2.5 Flash | HuggingFace Spaces (Docker, port 7860) |
| [`docmind-frontend/`](./docmind-frontend) | Next.js 14 (App Router) + Tailwind | Vercel (Root Directory: `docmind-frontend`) |

See `docmind-backend/DEPLOY.md` for full deployment instructions.

## Quick start (local)

```bash
# Backend
cd docmind-backend
python -m venv .venv && .venv/Scripts/activate   # or source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in GEMINI_API_KEY, SECRET_KEY
uvicorn main:app --reload --port 8000

# Frontend (separate terminal)
cd docmind-frontend
npm install
cp .env.local.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```
