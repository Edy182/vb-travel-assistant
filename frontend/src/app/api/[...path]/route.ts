import { NextRequest, NextResponse } from "next/server";
import { cookies } from "next/headers";

const FLASK_URL = process.env.FLASK_URL || "http://localhost:5007";

// The CRM screens (trips, clients, commissions, reports, what is due, documents) read from the STAFF BOT's server, where Gisela and Edgar's
// real clients are registered; everything else (login included) keeps going to the old server. Only when STAFF_BOT_URL is set: without it
// nothing changes. The session cookie is the same for both (the staff bot reads the one the old server makes).
const STAFF_BOT_URL = process.env.STAFF_BOT_URL || "";
const STAFF_BOT_PATHS = [
  /^\/api\/crm\/(ventas|clientes|clientes\/similares|comisiones|reportes|proveedores|operaciones|proximos|recordatorios|portales)$/,   // `recordatorios`: what an owner set for their team (owners only, read only)
  /^\/api\/crm\/ventas\/\d+\/documentos$/,
  /^\/api\/crm\/ventas\/\d+(\/(edicion|reactivar|cerrar|telefono|elegir))?$/,   // an owner edits, closes or reactivates an operation (owners only); its own salesperson or an owner sets the client's phone; `elegir`: the owner chooses one option of a trip (it is the sale)
  /^\/api\/crm\/ventas\/\d+\/comisiones-cobradas$/,   // the commission the wholesaler paid, per sale (document 52)
  /^\/api\/crm\/comisiones-cobradas\/\d+$/,   // voiding a mistaken receipt
  /^\/api\/crm\/recordatorios\/\d+\/reenviar$/,   // «Reenviar ahora»: the owner sends again a reminder nobody answered
  /^\/api\/crm\/documentos\/\d+$/,
  /^\/api\/crm\/portales\/\d+$/,   // change or remove one portal link (owners only); the list and the add are in the first pattern
  /^\/api\/crm\/monitor(\/\d+\/\d+)?$/,   // the Staff Bot monitor (administrator only)
  /^\/api\/crm\/franquicias(\/\d+\/personas(\/\d+(\/(numeros(\/(\d+|principal))?|activo))?)?)?$/,   // the franchises and the people the administrator adds to them (platform administrator only)
  /^\/api\/crm\/mi-contrasena$/,   // each person changes their own password
  /^\/api\/crm\/ver-como$/,   // «Ver como esta franquicia» (platform administrator only, read only)
  /^\/api\/crm\/equipo(\/\d+)?$/,   // the franchise team: who may write to the bot and enter the panel (owners only)
];
// The login moves to the staff bot when the panel says so (PANEL_AUTH=staffbot): the old app is retired and its database is no longer the one that matters.
// Off by default: until then the login, the session check and the logout stay where they were.
const AUTH_FROM_STAFF_BOT = process.env.PANEL_AUTH === "staffbot" && Boolean(STAFF_BOT_URL);

function backendFor(path: string): string {
  if (AUTH_FROM_STAFF_BOT && path === "/api/auth/check") return STAFF_BOT_URL;
  return STAFF_BOT_URL && STAFF_BOT_PATHS.some((pattern) => pattern.test(path)) ? STAFF_BOT_URL : FLASK_URL;
}

async function proxyToFlask(request: NextRequest) {
  const path = request.nextUrl.pathname;
  const url = `${backendFor(path)}${path}${request.nextUrl.search}`;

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
  // Bytes, not text: reading the body with `.text()` decodes it as UTF-8, and any byte that is not
  // valid text (every real PDF has some) comes out replaced by U+FFFD, so the file grows and no
  // longer opens ("Failed to load PDF document"). scripts/check_panel_documents.py checks this.
  const data = await flaskRes.arrayBuffer();

  const responseHeaders: Record<string, string> = {
    "Content-Type": flaskRes.headers.get("content-type") || "application/json",
  };
  // Without this the browser never learns whether a file is meant to open or to download.
  const disposition = flaskRes.headers.get("content-disposition");
  if (disposition) {
    responseHeaders["Content-Disposition"] = disposition;
  }

  const res = new NextResponse(data, {
    status: flaskRes.status,
    headers: responseHeaders,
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

export async function PATCH(request: NextRequest) {
  return proxyToFlask(request);   // the Equipo page changes people with PATCH: without this the proxy answered 405
}

export async function DELETE(request: NextRequest) {
  return proxyToFlask(request);
}
