import { NextResponse } from "next/server";
import { AUTH_COOKIE } from "@/lib/auth";

/** Sign out: the session cookie is dropped now instead of 30 idle minutes from now (a shared desk PC). */
export async function POST() {
  const res = NextResponse.json({ ok: true });
  res.cookies.set(AUTH_COOKIE, "", {
    httpOnly: true, secure: process.env.NODE_ENV === "production", sameSite: "lax", path: "/", maxAge: 0,
  });
  return res;
}
