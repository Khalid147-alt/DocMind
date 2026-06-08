"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";

/**
 * Simulated checkout page (mock billing mode only).
 *
 * The real LemonSqueezy checkout is replaced by a single "Simulate Payment"
 * button that calls POST /billing/mock-activate, which flips the user to Pro
 * directly in the DB. On success we bounce back to /billing so the plan badge
 * and status reflect the upgrade.
 *
 * In real mode the backend's /billing/mock-activate returns 404, so if a user
 * somehow lands here in real mode the button surfaces an error rather than
 * silently doing nothing.
 */
export default function MockUpgradePage() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSimulate() {
    setError(null);
    setBusy(true);
    try {
      await api.post("/billing/mock-activate");
      router.push("/billing");
      router.refresh();
    } catch (e) {
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      const status = (e as any)?.response?.status;
      if (status === 404) {
        setError(
          "Mock checkout is disabled — the backend is running in real billing mode.",
        );
      } else {
        setError("Couldn't simulate the payment. Please try again.");
      }
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-md py-12">
      <div
        className="mb-6 rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-800 dark:text-amber-200"
        role="status"
      >
        <span className="font-medium">Demo mode</span> — payments are simulated.
        No real charge will occur.
      </div>

      <div className="rounded-lg border border-border p-6">
        <h1 className="text-xl font-bold">Upgrade to DocMind Pro</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Unlimited document uploads.
        </p>

        <div className="mt-6 flex items-end justify-between border-y border-border py-4">
          <span className="text-sm text-muted-foreground">DocMind Pro</span>
          <span className="text-lg font-semibold">
            $9<span className="text-sm font-normal text-muted-foreground">/mo</span>
          </span>
        </div>

        <button
          onClick={onSimulate}
          disabled={busy}
          className="mt-6 inline-flex h-11 w-full items-center justify-center rounded-md bg-primary px-6 text-sm font-medium text-primary-foreground transition hover:opacity-90 disabled:opacity-50"
        >
          {busy ? "Processing…" : "Simulate Payment"}
        </button>

        {error && (
          <p className="mt-4 text-sm text-destructive" role="alert">
            {error}
          </p>
        )}

        <Link
          href="/billing"
          className="mt-4 block text-center text-sm text-muted-foreground underline hover:text-foreground"
        >
          Cancel
        </Link>
      </div>
    </div>
  );
}
