/** Tiny formatters used across dashboard and chat. Kept dependency-free. */

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDate(iso: string): string {
  // Backend stamps SQLite TEXT in CURRENT_TIMESTAMP form (UTC, no tz suffix).
  // Treat it as UTC explicitly so it doesn't render as local-time-of-naive.
  const d = new Date(iso.includes("Z") || iso.includes("+") ? iso : iso + "Z");
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
