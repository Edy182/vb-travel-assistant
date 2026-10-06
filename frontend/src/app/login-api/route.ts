import { NextResponse } from "next/server";

const FLASK_URL = process.env.FLASK_URL || "http://localhost:5007";
// With PANEL_AUTH=staffbot the login is the staff bot's (the old app is retired); off by default, the login stays where it was.
const AUTH_URL = process.env.PANEL_AUTH === "staffbot" && process.env.STAFF_BOT_URL ? process.env.STAFF_BOT_URL : FLASK_URL;

export async function POST(request: Request) {
  const body = await request.json();

  const flaskRes = await fetch(`${AUTH_URL}/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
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
