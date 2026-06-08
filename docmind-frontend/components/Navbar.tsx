"use client";

import Link from "next/link";
import { useRouter, usePathname } from "next/navigation";
import { useUser } from "@/lib/hooks";
import { logout } from "@/lib/auth";
import { PlanBadge } from "./PlanBadge";

export function Navbar() {
  const { user, loading, refresh } = useUser();
  const router = useRouter();
  const pathname = usePathname();

  async function onLogout() {
    try {
      await logout();
    } catch {
      /* even if logout call fails, drop the local user state */
    }
    await refresh();
    router.push("/");
  }

  return (
    <header className="border-b border-border">
      <div className="mx-auto flex h-14 max-w-5xl items-center justify-between px-4">
        <Link href="/" className="font-semibold tracking-tight">
          DocMind
        </Link>
        <nav className="flex items-center gap-4 text-sm">
          {loading ? null : user ? (
            <>
              <NavLink href="/dashboard" current={pathname}>
                Dashboard
              </NavLink>
              <NavLink href="/billing" current={pathname}>
                Billing
              </NavLink>
              <PlanBadge plan={user.plan} />
              <button
                onClick={onLogout}
                className="text-muted-foreground hover:text-foreground"
              >
                Log out
              </button>
            </>
          ) : (
            <>
              <NavLink href="/login" current={pathname}>
                Log in
              </NavLink>
              <Link
                href="/register"
                className="inline-flex h-8 items-center justify-center rounded-md bg-primary px-3 text-xs font-medium text-primary-foreground hover:opacity-90"
              >
                Sign up
              </Link>
            </>
          )}
        </nav>
      </div>
    </header>
  );
}

function NavLink({
  href,
  current,
  children,
}: {
  href: string;
  current: string | null;
  children: React.ReactNode;
}) {
  const active = current === href || current?.startsWith(href + "/");
  return (
    <Link
      href={href}
      className={
        active
          ? "font-medium"
          : "text-muted-foreground hover:text-foreground"
      }
    >
      {children}
    </Link>
  );
}
