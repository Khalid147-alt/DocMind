"use client";

import Link from "next/link";
import { useDocuments, useUser } from "@/lib/hooks";
import { Upload } from "@/components/Upload";
import { DocumentRow } from "@/components/DocumentRow";

const FREE_LIMIT = 3;

export default function DashboardPage() {
  const { user } = useUser();
  const { docs, refresh, error, loading } = useDocuments();

  const count = docs?.length ?? 0;
  const atLimit = user?.plan === "free" && count >= FREE_LIMIT;

  return (
    <div className="space-y-8">
      <div className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-bold">Your documents</h1>
          {user && (
            <p className="mt-1 text-sm text-muted-foreground">
              {user.plan === "free"
                ? `Free plan — ${count}/${FREE_LIMIT} documents used`
                : "Pro plan — unlimited uploads"}
            </p>
          )}
        </div>
        {user?.plan === "free" && (
          <Link
            href="/billing"
            className="text-sm underline text-muted-foreground hover:text-foreground"
          >
            Upgrade to Pro →
          </Link>
        )}
      </div>

      <Upload
        onUploaded={refresh}
        disabled={atLimit}
        disabledReason={`Free plan limit reached (${FREE_LIMIT} documents). Upgrade to Pro for unlimited uploads.`}
      />

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}

      {loading ? (
        <p className="text-sm text-muted-foreground">Loading documents…</p>
      ) : count === 0 ? (
        <div className="rounded-md border border-dashed border-border px-6 py-8 text-center">
          <p className="text-sm text-muted-foreground">
            No documents yet. Upload a PDF above to get started.
          </p>
        </div>
      ) : (
        <ul className="space-y-2">
          {docs!.map((d) => (
            <DocumentRow key={d.id} doc={d} onChanged={refresh} />
          ))}
        </ul>
      )}
    </div>
  );
}
