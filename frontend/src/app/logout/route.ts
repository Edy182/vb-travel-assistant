import { NextResponse } from "next/server";
import { cookies } from "next/headers";

const FLASK_URL = process.env.FLASK_URL || "http://localhost:5007";

export async function GET() {
  // Call Flask logout to clear server session
  const cookieStore = await cookies();
  const sessionCookie = cookieStore.get("session");

  if (sessionCookie) {
    await fetch(`${FLASK_URL}/logout`, {
      headers: { Cookie: `session=${sessionCookie.value}` },
    });
  }

  // Clear the session cookie on the browser
  const res = NextResponse.redirect(new URL("/login", process.env.NEXT_PUBLIC_URL || "http://localhost:3000"));
  res.cookies.delete("session");
  return res;
}
