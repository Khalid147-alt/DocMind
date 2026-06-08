"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { DocumentRow as Doc, useDocumentStatus } from "@/lib/hooks";
import { formatBytes, formatDate } from "@/lib/format";

type Props = {
  doc: Doc;
  onChanged: () => void;
};

export function DocumentRow({ doc, onChanged }: Props) {
  // Only poll if the row is currently `processing`. Once we observe a
  // terminal state we notify the parent so it can refresh its list (giving
  // us the canonical page_count from /documents).
  const polledStatus = useDocumentStatus(
    doc.status === "processing" ? doc.id : null,
    () => onChanged(),
  );
  const status = polledStatus ?? doc.status;

  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);

  // Auto-revert "Confirm?" prompt after 5 seconds if user doesn't click.
  useEffect(() => {
    if (!confirming) return;
    const t = setTimeout(() => setConfirming(false), 5000);
    return () => clearTimeout(t);
  }, [confirming]);

  async function onDelete() {
    if (!confirming) {
      setConfirming(true);
      return;
    }
    setDeleting(true);
    try {
      await api.delete(`/documents/${doc.id}`);
      onChanged();
    } catch {
      setDeleting(false);
      setConfirming(false);
    }
  }

  const canChat = status === "ready";

  return (
    <li className="flex items-center justify-between gap-4 rounded-md border border-border px-4 py-3">
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <p className="truncate text-sm font-medium">{doc.filename}</p>
          <StatusPill status={status} />
        </div>
        <p className="mt-0.5 text-xs text-muted-foreground">
          {formatBytes(doc.file_size_bytes)}
          {doc.page_count != null && ` · ${doc.page_count} pages`}
          {" · uploaded "}
          {formatDate(doc.uploaded_at)}
        </p>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        {canChat ? (
          <Link
            href={`/dashboard/${doc.id}`}
            className="inline-flex h-8 items-center rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:opacity-90"
          >
            Chat
          </Link>
        ) : (
          <button
            disabled
            className="inline-flex h-8 cursor-not-allowed items-center rounded-md border border-border px-3 text-xs font-medium text-muted-foreground"
          >
            Chat
          </button>
        )}
        <button
          onClick={onDelete}
          disabled={deleting}
          className={[
            "inline-flex h-8 items-center rounded-md border px-3 text-xs font-medium transition",
            confirming
              ? "border-destructive bg-destructive text-destructive-foreground"
              : "border-border text-muted-foreground hover:text-foreground",
          ].join(" ")}
        >
          {deleting ? "Deleting…" : confirming ? "Confirm?" : "Delete"}
        </button>
      </div>
    </li>
  );
}

function StatusPill({ status }: { status: Doc["status"] }) {
  const styles: Record<Doc["status"], string> = {
    processing: "bg-amber-500/15 text-amber-700 dark:text-amber-300",
    ready: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300",
    failed: "bg-destructive/15 text-destructive",
  };
  const labels: Record<Doc["status"], string> = {
    processing: "Indexing…",
    ready: "Ready",
    failed: "Failed",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-medium ${styles[status]}`}
    >
      {labels[status]}
    </span>
  );
}
