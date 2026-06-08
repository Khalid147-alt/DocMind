/**
 * Small set of client-side hooks the dashboard / chat pages use.
 *
 * We hand-roll instead of pulling in SWR / TanStack Query — the surface is
 * narrow (current user, document list, single doc with polling) and the
 * implementations are short enough that an extra dependency is hard to
 * justify for a portfolio project.
 */
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";
import { me, User } from "./auth";

export function useUser() {
  const [user, setUser] = useState<User | null | undefined>(undefined);

  const refresh = useCallback(async () => {
    const u = await me();
    setUser(u);
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return { user, refresh, loading: user === undefined };
}

export interface DocumentRow {
  id: string;
  filename: string;
  file_size_bytes: number;
  page_count: number | null;
  status: "processing" | "ready" | "failed";
  uploaded_at: string;
}

export function useDocuments() {
  const [docs, setDocs] = useState<DocumentRow[] | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const { data } = await api.get<DocumentRow[]>("/documents");
      setDocs(data);
      setError(null);
    } catch (e) {
      setError("Couldn't load documents.");
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return { docs, refresh, error, loading: docs === undefined };
}

export interface BillingStatus {
  mock_mode: boolean;
  plan: "free" | "pro";
  subscription_status: "active" | "inactive" | "past_due" | "cancelled";
}

/**
 * Load the caller's billing status. Returns the status plus a `refresh` so the
 * billing page can re-read after a mock activation flips the plan.
 */
export function useBillingStatus() {
  const [status, setStatus] = useState<BillingStatus | null | undefined>(
    undefined,
  );

  const refresh = useCallback(async () => {
    try {
      const { data } = await api.get<BillingStatus>("/billing/status");
      setStatus(data);
    } catch {
      setStatus(null);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return { status, refresh, loading: status === undefined };
}

export interface Source {
  page: number;
  text: string;
  score: number;
}

export interface QueryHistoryItem {
  id: string;
  document_id: string;
  question: string;
  answer: string | null;
  sources: Source[];
  created_at: string;
}

export interface AskResponse {
  answer: string;
  sources: Source[];
}

/**
 * Fetch a single document's metadata. Used by the chat page to show the
 * filename in the header and to guard against navigating to a doc that
 * isn't `ready` (or isn't ours — the backend 404s either way).
 */
export function useDocument(docId: string) {
  const [doc, setDoc] = useState<DocumentRow | null | undefined>(undefined);

  useEffect(() => {
    let cancelled = false;
    api
      .get<DocumentRow>(`/documents/${docId}`)
      .then(({ data }) => {
        if (!cancelled) setDoc(data);
      })
      .catch(() => {
        if (!cancelled) setDoc(null);
      });
    return () => {
      cancelled = true;
    };
  }, [docId]);

  return { doc, loading: doc === undefined };
}

/**
 * Load prior questions+answers for a document so the chat replays on reload.
 * Returns the history plus a setter so the chat page can append new turns
 * optimistically without a refetch.
 */
export function useQueryHistory(docId: string) {
  const [history, setHistory] = useState<QueryHistoryItem[] | undefined>(
    undefined,
  );

  useEffect(() => {
    let cancelled = false;
    api
      .get<QueryHistoryItem[]>("/queries", { params: { document_id: docId } })
      .then(({ data }) => {
        if (!cancelled) setHistory(data);
      })
      .catch(() => {
        if (!cancelled) setHistory([]);
      });
    return () => {
      cancelled = true;
    };
  }, [docId]);

  return { history, setHistory, loading: history === undefined };
}

/**
 * Poll a single doc's /status with exponential-ish backoff, capped at 5s.
 * Stops on terminal status or when the abort signal fires (component unmount,
 * doc deleted, navigation). The 90s safety timeout protects against a doc
 * stuck in `processing` if the backend crashes mid-index — without it, a
 * naive interval would run forever.
 */
export function useDocumentStatus(
  docId: string | null,
  onTerminal?: (status: "ready" | "failed") => void,
) {
  const [status, setStatus] = useState<DocumentRow["status"] | null>(null);
  const onTerminalRef = useRef(onTerminal);
  onTerminalRef.current = onTerminal;

  useEffect(() => {
    if (!docId) return;
    let cancelled = false;
    let delay = 500;
    const started = Date.now();

    async function tick() {
      if (cancelled) return;
      if (Date.now() - started > 90_000) {
        // Give up polling — caller can surface a "still processing, refresh later" message.
        return;
      }
      try {
        const { data } = await api.get<{ status: DocumentRow["status"] }>(
          `/documents/${docId}/status`,
        );
        if (cancelled) return;
        setStatus(data.status);
        if (data.status === "ready" || data.status === "failed") {
          onTerminalRef.current?.(data.status);
          return;
        }
      } catch {
        // transient — keep polling
      }
      delay = Math.min(delay * 1.5, 5000);
      setTimeout(tick, delay);
    }
    tick();

    return () => {
      cancelled = true;
    };
  }, [docId]);

  return status;
}
