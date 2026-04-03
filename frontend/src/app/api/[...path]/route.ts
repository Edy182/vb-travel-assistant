import { NextRequest, NextResponse } from "next/server";
import { cookies } from "next/headers";

const FLASK_URL = process.env.FLASK_URL || "http://localhost:5007";

async function proxyToFlask(request: NextRequest) {
  const path = request.nextUrl.pathname;
  const url = `${FLASK_URL}${path}${request.nextUrl.search}`;

  // Forward the session cookie to Flask
  const cookieStore = await cookies();
  const sessionCookie = cookieStore.get("session");
  const headers: Record<string, string> = {
    "Content-Type": request.headers.get("content-type") || "application/json",
  };
  if (sessionCookie) {
    headers["Cookie"] = `session=${sessionCookie.value}`;
  }

  const fetchOptions: RequestInit = {
    method: request.method,
    headers,
  };

  if (request.method !== "GET" && request.method !== "HEAD") {
    try {
      fetchOptions.body = await request.text();
    } catch {
      // no body
    }
  }

  const flaskRes = await fetch(url, fetchOptions);
  const data = await flaskRes.text();

  const res = new NextResponse(data, {
    status: flaskRes.status,
    headers: { "Content-Type": flaskRes.headers.get("content-type") || "application/json" },
  });

  // Forward any Set-Cookie from Flask
  const setCookie = flaskRes.headers.get("set-cookie");
  if (setCookie) {
    res.headers.set("set-cookie", setCookie);
  }

  return res;
}

export async function GET(request: NextRequest) {
  return proxyToFlask(request);
}

export async function POST(request: NextRequest) {
  return proxyToFlask(request);
}

export async function PUT(request: NextRequest) {
  return proxyToFlask(request);
}

export async function DELETE(request: NextRequest) {
  return proxyToFlask(request);
}
