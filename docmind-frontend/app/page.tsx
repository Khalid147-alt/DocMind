import Link from "next/link";

export default function LandingPage() {
  return (
    <div className="space-y-8 py-12">
      <div className="space-y-4">
        <h1 className="text-4xl font-bold tracking-tight sm:text-5xl">
          Ask your PDFs.
          <br />
          <span className="text-muted-foreground">Get cited answers.</span>
        </h1>
        <p className="max-w-2xl text-lg text-muted-foreground">
          DocMind indexes your PDFs into a private vector store and answers
          questions with page-level citations. Every claim links back to the
          exact page it came from.
        </p>
      </div>

      <div className="flex flex-wrap gap-3">
        <Link
          href="/register"
          className="inline-flex h-10 items-center justify-center rounded-md bg-primary px-6 text-sm font-medium text-primary-foreground transition hover:opacity-90"
        >
          Get started — it&rsquo;s free
        </Link>
        <Link
          href="/login"
          className="inline-flex h-10 items-center justify-center rounded-md border border-border px-6 text-sm font-medium transition hover:bg-muted"
        >
          Log in
        </Link>
      </div>

      <div className="grid gap-6 pt-12 sm:grid-cols-3">
        <Feature
          title="Page-level citations"
          body="Every answer cites the exact page. Click a source chip to jump there."
        />
        <Feature
          title="Private per-user index"
          body="Your documents live in an isolated vector collection. Hard tenant isolation."
        />
        <Feature
          title="Free tier"
          body="Three documents free. Upgrade to Pro for unlimited uploads."
        />
      </div>
    </div>
  );
}

function Feature({ title, body }: { title: string; body: string }) {
  return (
    <div className="rounded-lg border border-border p-5">
      <h3 className="font-semibold">{title}</h3>
      <p className="mt-1 text-sm text-muted-foreground">{body}</p>
    </div>
  );
}
