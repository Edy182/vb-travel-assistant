import { NextResponse } from "next/server";
import { cookies } from "next/headers";

const FLASK_URL = process.env.FLASK_URL || "http://localhost:5007";
const AUTH_URL = process.env.PANEL_AUTH === "staffbot" && process.env.STAFF_BOT_URL ? process.env.STAFF_BOT_URL : FLASK_URL;   // see login-api

export async function GET() {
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

  // A RELATIVE redirect: the browser resolves «/login» against the address it is looking at, so it works on every deployment (Vercel, Railway, a custom
  // domain, localhost) with no env var. Building the address from `request.url` does not: behind Railway's proxy the server sees its own internal address
  // (`localhost:8080`), and that is where it sent the person (2026-10-26, usevoyage.pro). Vercel hid it because its `request.url` is the public one.
  const res = new NextResponse(null, { status: 307, headers: { Location: "/login" } });
  // Explicitly overwrite the cookie with an expired one at the same path
  // Flask used; .delete() alone is sometimes not enough across hosts.
  res.cookies.set("session", "", { path: "/", maxAge: 0 });
  return res;
}
