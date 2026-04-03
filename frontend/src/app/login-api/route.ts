import { NextResponse } from "next/server";

const FLASK_URL = process.env.FLASK_URL || "http://localhost:5007";

export async function POST(request: Request) {
  const body = await request.json();

  const flaskRes = await fetch(`${FLASK_URL}/login`, {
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
