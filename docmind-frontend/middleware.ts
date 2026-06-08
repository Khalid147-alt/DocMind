/**
 * Edge middleware: gate /dashboard and /billing on cookie presence.
 *
 * Note we only check that the `access` cookie EXISTS, not that it's valid —
 * Edge runtime can't talk to the backend cheaply, and the cookie is httpOnly
 * and signed, so a forged value gets rejected by the API anyway. The point of
 * this gate is the UX: an unauthenticated visit to /dashboard should bounce
 * to /login immediately, not flash protected content while a fetch resolves.
 *
 * Logged-in users who hit /login or /register get bounced back to /dashboard.
 */
import { NextRequest, NextResponse } from "next/server";

const PROTECTED = ["/dashboard", "/billing"];
const AUTH_PAGES = ["/login", "/register"];

export function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;
  // Cookie name must match the backend's ACCESS_COOKIE constant in auth.py.
  const hasAccess = Boolean(req.cookies.get("docmind_access")?.value);

  if (PROTECTED.some((p) => pathname === p || pathname.startsWith(p + "/"))) {
    if (!hasAccess) {
      const url = req.nextUrl.clone();
      url.pathname = "/login";
      url.searchParams.set("next", pathname);
      return NextResponse.redirect(url);
    }
  }

  if (AUTH_PAGES.includes(pathname) && hasAccess) {
    const url = req.nextUrl.clone();
    url.pathname = "/dashboard";
    url.search = "";
    return NextResponse.redirect(url);
  }

  return NextResponse.next();
}

export const config = {
  matcher: ["/dashboard/:path*", "/billing/:path*", "/login", "/register"],
};
