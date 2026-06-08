"use client";

import { useRef, useState } from "react";
import { api } from "@/lib/api";
import { formatBytes } from "@/lib/format";

const MAX_BYTES = 10 * 1024 * 1024;

type UploadProps = {
  onUploaded: () => void;
  disabled?: boolean;
  disabledReason?: string;
};

/**
 * Drag-drop + click-to-pick PDF uploader.
 *
 * The backend's POST /documents/upload returns 202 with a doc id; we don't
 * need that id in this component — the parent refetches the list and the
 * new row renders in `processing` state, then its per-row polling drives
 * the transition to `ready`.
 */
export function Upload({ onUploaded, disabled, disabledReason }: UploadProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);

  async function handle(file: File) {
    setError(null);
    if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) {
      setError("Only PDF files are supported.");
      return;
    }
    if (file.size > MAX_BYTES) {
      setError(`File too large (${formatBytes(file.size)}). Max 10MB.`);
      return;
    }
    setUploading(true);
    try {
      const form = new FormData();
      form.append("file", file);
      await api.post("/documents/upload", form);
      onUploaded();
    } catch (e) {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const detail = (e as any)?.response?.data?.detail;
      if (typeof detail === "object" && detail?.code === "FREE_LIMIT_REACHED") {
        setError(detail.message ?? "Free plan limit reached.");
      } else if (typeof detail === "string") {
        setError(detail);
      } else {
        setError("Upload failed. Please try again.");
      }
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  return (
    <div className="space-y-2">
      <div
        role="button"
        tabIndex={0}
        onClick={() => !disabled && inputRef.current?.click()}
        onKeyDown={(e) => {
          if ((e.key === "Enter" || e.key === " ") && !disabled) {
            e.preventDefault();
            inputRef.current?.click();
          }
        }}
        onDragOver={(e) => {
          if (disabled) return;
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          if (disabled) return;
          const file = e.dataTransfer.files?.[0];
          if (file) handle(file);
        }}
        aria-disabled={disabled}
        className={[
          "flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-10 text-center transition",
          disabled
            ? "cursor-not-allowed border-border bg-muted/30 opacity-60"
            : "cursor-pointer hover:bg-muted/40",
          dragging ? "border-primary bg-muted/60" : "border-border",
        ].join(" ")}
      >
        <input
          ref={inputRef}
          type="file"
          accept="application/pdf,.pdf"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) handle(file);
          }}
        />
        <p className="text-sm font-medium">
          {uploading
            ? "Uploading…"
            : disabled
              ? disabledReason ?? "Upload disabled"
              : "Drop a PDF here, or click to browse"}
        </p>
        <p className="mt-1 text-xs text-muted-foreground">
          PDF only. Max 10MB.
        </p>
      </div>
      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
