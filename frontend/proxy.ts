import { NextRequest, NextResponse } from "next/server";
import { AUTH_COOKIE, AUTH_TTL, authSecret, makeToken, verifyToken } from "./lib/auth";

function cookieOpts() {
  return {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production", // localhost is http
    sameSite: "lax" as const,
    path: "/",
    maxAge: AUTH_TTL,
  };
}

// Next 16 renamed the "middleware" convention to "proxy" (same runtime & API).
export async function proxy(req: NextRequest) {
  const { pathname } = req.nextUrl;
  // Public: the login page, the auth endpoints, and deploy-status (exposes only
  // a commit hash + deploy time, so the uptime sentinel can read it un-gated).
  if (pathname === "/login" || pathname.startsWith("/api/auth") || pathname === "/api/deploy-status") {
    return NextResponse.next();
  }

  const secret = authSecret();
  const token = req.cookies.get(AUTH_COOKIE)?.value;
  if (await verifyToken(token, secret)) {
    // Valid session → refresh the cookie (sliding window). 30 min of inactivity
    // (no request) lets it expire, which forces the password again.
    const res = NextResponse.next();
    res.cookies.set(AUTH_COOKIE, await makeToken(secret), cookieOpts());
    return res;
  }

  // An API call cannot sign in. Redirected, a desk form's POST landed on the login page, got its 200 and told the desk the
  // figure was "recorded" when nothing was stored (audit A4-08).
  if (pathname.startsWith("/api/")) {
    return NextResponse.json({ ok: false, stage: "not_signed_in", error: "Your session has expired. Sign in again; nothing was stored." }, { status: 401 });
  }

  const url = req.nextUrl.clone();
  const asked = new URLSearchParams(req.nextUrl.search);
  asked.delete("_rsc");                                  // Next's own parameter, not part of the address
  const back = pathname + (asked.size ? `?${asked}` : "");
  url.pathname = "/login";
  url.search = back === "/" ? "" : `?next=${encodeURIComponent(back)}`;
  return NextResponse.redirect(url);
}

export const config = {
  // Gate every page/route except Next internals and static assets.
  matcher: [
    "/((?!_next/static|_next/image|favicon.ico|robots.txt|manifest.webmanifest|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico|woff|woff2|ttf)$).*)",
  ],
};
