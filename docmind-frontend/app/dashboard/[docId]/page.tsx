"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import {
  AskResponse,
  QueryHistoryItem,
  Source,
  useDocument,
  useQueryHistory,
} from "@/lib/hooks";

/**
 * Chat interface for a single document.
 *
 * A "turn" is one question + its answer + sources. On mount we hydrate from
 * GET /queries?document_id=… (history replay). New turns are appended
 * optimistically: we render the question immediately with a pending answer,
 * then POST /queries/ask and fill the answer in when it returns.
 *
 * The answer text from the backend contains literal "(Page N)" citations
 * inline; we render those as-is. The structured `sources` array drives the
 * citation chips below each answer.
 */
export default function ChatPage() {
  const { docId } = useParams<{ docId: string }>();
  const { doc, loading: docLoading } = useDocument(docId);
  const { history, loading: historyLoading } = useQueryHistory(docId);

  const [turns, setTurns] = useState<QueryHistoryItem[]>([]);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  // Hydrate the turn list once history arrives.
  useEffect(() => {
    if (history) setTurns(history);
  }, [history]);

  // Keep the newest turn in view.
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns, asking]);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    const q = question.trim();
    if (!q || asking) return;

    setError(null);
    setAsking(true);
    setQuestion("");

    // Optimistic question bubble with a placeholder id; replaced on success.
    const tempId = `pending-${Date.now()}`;
    setTurns((prev) => [
      ...prev,
      {
        id: tempId,
        document_id: docId,
        question: q,
        answer: null,
        sources: [],
        created_at: new Date().toISOString(),
      },
    ]);

    try {
      const { data } = await api.post<AskResponse>("/queries/ask", {
        document_id: docId,
        question: q,
      });
      setTurns((prev) =>
        prev.map((t) =>
          t.id === tempId
            ? { ...t, answer: data.answer, sources: data.sources }
            : t,
        ),
      );
    } catch (e) {
      // Drop the optimistic turn and surface the error.
      setTurns((prev) => prev.filter((t) => t.id !== tempId));
      setQuestion(q); // let the user retry without retyping
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const status = (e as any)?.response?.status;
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const detail = (e as any)?.response?.data?.detail;
      if (status === 503) {
        setError(
          typeof detail === "string"
            ? detail
            : "The answer service is unavailable. Check the GEMINI_API_KEY on the server.",
        );
      } else if (status === 404) {
        setError("This document is no longer available.");
      } else if (typeof detail === "string") {
        setError(detail);
      } else {
        setError("Something went wrong. Please try again.");
      }
    } finally {
      setAsking(false);
    }
  }

  if (!docLoading && doc === null) {
    return (
      <div className="space-y-3">
        <BackLink />
        <h1 className="text-2xl font-bold">Document not found</h1>
        <p className="text-sm text-muted-foreground">
          This document doesn&apos;t exist, isn&apos;t ready yet, or
          isn&apos;t yours.
        </p>
      </div>
    );
  }

  return (
    <div className="flex h-[calc(100vh-8rem)] flex-col">
      <div className="shrink-0 space-y-1 border-b border-border pb-4">
        <BackLink />
        <h1 className="truncate text-2xl font-bold">
          {doc?.filename ?? "Loading…"}
        </h1>
        {doc?.page_count != null && (
          <p className="text-sm text-muted-foreground">
            {doc.page_count} pages · ask anything about this document
          </p>
        )}
      </div>

      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto py-6">
        {historyLoading ? (
          <p className="text-sm text-muted-foreground">Loading history…</p>
        ) : turns.length === 0 ? (
          <div className="rounded-md border border-dashed border-border px-6 py-10 text-center">
            <p className="text-sm text-muted-foreground">
              No questions yet. Ask something below to get a cited answer.
            </p>
          </div>
        ) : (
          turns.map((t) => <Turn key={t.id} turn={t} pending={asking && t.answer === null} />)
        )}
        <div ref={bottomRef} />
      </div>

      <form
        onSubmit={onSubmit}
        className="shrink-0 space-y-2 border-t border-border pt-4"
      >
        {error && (
          <p className="text-sm text-destructive" role="alert">
            {error}
          </p>
        )}
        <div className="flex gap-2">
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask a question about this document…"
            disabled={asking}
            className="h-11 flex-1 rounded-md border border-border bg-transparent px-4 text-sm shadow-sm focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
          />
          <button
            type="submit"
            disabled={asking || !question.trim()}
            className="inline-flex h-11 items-center rounded-md bg-primary px-5 text-sm font-medium text-primary-foreground transition hover:opacity-90 disabled:opacity-50"
          >
            {asking ? "Asking…" : "Ask"}
          </button>
        </div>
      </form>
    </div>
  );
}

function BackLink() {
  return (
    <Link
      href="/dashboard"
      className="text-sm text-muted-foreground underline hover:text-foreground"
    >
      ← Back to dashboard
    </Link>
  );
}

function Turn({ turn, pending }: { turn: QueryHistoryItem; pending: boolean }) {
  return (
    <div className="space-y-3">
      {/* Question (right-aligned bubble) */}
      <div className="flex justify-end">
        <div className="max-w-[80%] rounded-2xl rounded-br-sm bg-primary px-4 py-2 text-sm text-primary-foreground">
          {turn.question}
        </div>
      </div>

      {/* Answer (left-aligned bubble) */}
      <div className="flex justify-start">
        <div className="max-w-[80%] space-y-3">
          <div className="rounded-2xl rounded-bl-sm border border-border bg-muted/40 px-4 py-2 text-sm">
            {turn.answer === null ? (
              pending ? (
                <span className="text-muted-foreground">Thinking…</span>
              ) : (
                <span className="text-muted-foreground italic">
                  No answer was recorded for this question.
                </span>
              )
            ) : (
              <p className="whitespace-pre-wrap leading-relaxed">{turn.answer}</p>
            )}
          </div>

          {turn.sources.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {turn.sources.map((s, i) => (
                <SourceChip key={i} source={s} />
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * A citation chip. Hover reveals the snippet the score was computed from.
 * Score is clamped to [0,1] for display — the backend's `1 - cosine_distance`
 * can go slightly negative for weak matches, which would look broken as a raw
 * percentage.
 */
function SourceChip({ source }: { source: Source }) {
  const pct = Math.round(Math.max(0, Math.min(1, source.score)) * 100);
  return (
    <span
      title={source.text}
      className="inline-flex cursor-default items-center gap-1 rounded-full border border-border bg-background px-2.5 py-1 text-xs"
    >
      <span className="font-medium">Page {source.page}</span>
      <span className="text-muted-foreground">· {pct}%</span>
    </span>
  );
}
