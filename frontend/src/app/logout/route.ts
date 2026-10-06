import { NextResponse } from "next/server";
import { cookies } from "next/headers";

const FLASK_URL = process.env.FLASK_URL || "http://localhost:5007";
const AUTH_URL = process.env.PANEL_AUTH === "staffbot" && process.env.STAFF_BOT_URL ? process.env.STAFF_BOT_URL : FLASK_URL;   // see login-api

export async function GET(request: Request) {
  // Call Flask logout to clear the server-side session
  const cookieStore = await cookies();
  const sessionCookie = cookieStore.get("session");

  if (sessionCookie) {
    try {
      await fetch(`${AUTH_URL}/logout`, {
        headers: { Cookie: `session=${sessionCookie.value}` },
      });
    } catch {
      // If Flask is unreachable, still log the user out locally — the
      // worst case is a stale server session that expires on its own.
    }
  }

  // Use the current request's origin for the redirect URL so this works
  // on every deployment (Vercel preview, prod, localhost) without needing
  // a NEXT_PUBLIC_URL env var. The previous version hardcoded localhost.
  const res = NextResponse.redirect(new URL("/login", request.url));
  // Explicitly overwrite the cookie with an expired one at the same path
  // Flask used; .delete() alone is sometimes not enough across hosts.
  res.cookies.set("session", "", { path: "/", maxAge: 0 });
  return res;
}
