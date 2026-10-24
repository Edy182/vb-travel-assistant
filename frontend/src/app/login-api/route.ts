import { NextResponse } from "next/server";

const FLASK_URL = process.env.FLASK_URL || "http://localhost:5007";
// With PANEL_AUTH=staffbot the login is the staff bot's (the old app is retired); off by default, the login stays where it was.
const AUTH_URL = process.env.PANEL_AUTH === "staffbot" && process.env.STAFF_BOT_URL ? process.env.STAFF_BOT_URL : FLASK_URL;

// The staff bot counts failed logins per address too (`staff_bot_v2/login_throttle.py`), but from there every panel user looks like this server. So the real address goes along in
// `X-Voyage-Client-IP`, with a long value shared by both sides (`PANEL_PROXY_SECRET`) that proves the header is ours: this service is also reachable directly, and anyone can write that header.
// Vercel sets `x-forwarded-for` itself (its first entry is the visitor). Without the variable nothing is sent and the staff bot counts per email only.
export async function POST(request: Request) {
  const body = await request.json();

  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const secret = process.env.PANEL_PROXY_SECRET;
  const visitor = (request.headers.get("x-forwarded-for") || "").split(",")[0].trim();
  if (secret && visitor) {
    headers["X-Voyage-Proxy-Secret"] = secret;
    headers["X-Voyage-Client-IP"] = visitor;
  }

  const flaskRes = await fetch(`${AUTH_URL}/login`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
  });

  const data = await flaskRes.json();
  const res = NextResponse.json(data, { status: flaskRes.status });

  // Forward the session cookie from Flask to the browser
  const setCookie = flaskRes.headers.get("set-cookie");
  if (setCookie) {
    res.headers.set("set-cookie", setCookie);
  }

  return res;
}
