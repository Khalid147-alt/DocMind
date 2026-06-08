"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";
import { useBillingStatus } from "@/lib/hooks";
import { PlanBadge } from "@/components/PlanBadge";

/**
 * Billing page.
 *
 * Behaviour depends on the backend mode (reported by GET /billing/status):
 *
 *   mock mode  — POST /billing/checkout returns the *relative* path
 *                "/billing/mock-upgrade". We navigate there in-app (Next
 *                router) so the demo flow stays on-site. A banner makes the
 *                simulated nature explicit.
 *
 *   real mode  — POST /billing/checkout returns an absolute LemonSqueezy URL;
 *                we hard-redirect the browser to it. Pro users get a "Manage
 *                subscription" button hitting POST /billing/portal.
 */
const STATUS_LABELS: Record<string, string> = {
  active: "Active",
  inactive: "Inactive",
  past_due: "Past due",
  cancelled: "Cancelled (active until period end)",
};

export default function BillingPage() {
  const router = useRouter();
  const { status, loading } = useBillingStatus();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onUpgrade() {
    setError(null);
    setBusy(true);
    try {
      const { data } = await api.post<{ checkout_url: string }>(
        "/billing/checkout",
      );
      const url = data.checkout_url;
      // Relative (mock) path -> in-app nav. Absolute LS URL -> full redirect.
      if (url.startsWith("/")) {
        router.push(url);
      } else {
        window.location.href = url;
      }
    } catch (e) {
      setError(extractError(e));
      setBusy(false);
    }
  }

  async function onManage() {
    setError(null);
    setBusy(true);
    try {
      const { data } = await api.post<{ portal_url: string }>(
        "/billing/portal",
      );
      window.location.href = data.portal_url;
    } catch (e) {
      setError(extractError(e));
      setBusy(false);
    }
  }

  if (loading) {
    return <p className="text-sm text-muted-foreground">Loading billing…</p>;
  }

  if (!status) {
    return (
      <p className="text-sm text-destructive" role="alert">
        Couldn&apos;t load your billing status. Please refresh.
      </p>
    );
  }

  const isPro = status.plan === "pro";

  return (
    <div className="mx-auto max-w-2xl space-y-8">
      {status.mock_mode && (
        <div
          className="rounded-md border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-800 dark:text-amber-200"
          role="status"
        >
          <span className="font-medium">Demo mode</span> — payments are
          simulated. No real charge will occur.
        </div>
      )}

      <div>
        <h1 className="text-2xl font-bold">Billing</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Manage your DocMind plan.
        </p>
      </div>

      <div className="rounded-lg border border-border p-6">
        <div className="flex items-center justify-between">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-lg font-semibold">
                {isPro ? "Pro plan" : "Free plan"}
              </h2>
              <PlanBadge plan={status.plan} />
            </div>
            <p className="mt-1 text-sm text-muted-foreground">
              {isPro
                ? "Unlimited document uploads."
                : "Up to 3 documents. Upgrade for unlimited uploads."}
            </p>
            {isPro && (
              <p className="mt-1 text-xs text-muted-foreground">
                Subscription:{" "}
                {STATUS_LABELS[status.subscription_status] ??
                  status.subscription_status}
              </p>
            )}
          </div>
        </div>

        <div className="mt-6">
          {isPro ? (
            status.mock_mode ? (
              <p className="text-sm text-muted-foreground">
                You&apos;re on Pro (simulated). In real mode, a “Manage
                subscription” button would open the LemonSqueezy customer
                portal here.
              </p>
            ) : (
              <button
                onClick={onManage}
                disabled={busy}
                className="inline-flex h-10 items-center rounded-md border border-border px-5 text-sm font-medium transition hover:bg-muted/50 disabled:opacity-50"
              >
                {busy ? "Opening…" : "Manage subscription"}
              </button>
            )
          ) : (
            <button
              onClick={onUpgrade}
              disabled={busy}
              className="inline-flex h-10 items-center rounded-md bg-primary px-5 text-sm font-medium text-primary-foreground transition hover:opacity-90 disabled:opacity-50"
            >
              {busy ? "Starting checkout…" : "Upgrade to Pro"}
            </button>
          )}
        </div>

        {error && (
          <p className="mt-4 text-sm text-destructive" role="alert">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}

function extractError(e: unknown): string {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const detail = (e as any)?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  return "Something went wrong. Please try again.";
}
