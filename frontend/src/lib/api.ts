async function fetchAPI(path: string, options?: RequestInit) {
  const res = await fetch(path, {
    // Polling endpoints (transcript, needs-attention, pending-quotes)
    // would otherwise get served from the browser's HTTP cache and the
    // agent would see stale data. `no-store` forces a network round-trip
    // on every call; cost is negligible for JSON of this size.
    cache: "no-store",
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...options?.headers,
    },
  });
  if (res.status === 401) {
    if (typeof window !== "undefined" && !path.includes("/auth/")) {
      window.location.href = "/login";
    }
    throw new Error("Unauthorized");
  }
  return res;
}

export async function login(email: string, password: string) {
  const res = await fetch("/login-api", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  return res;
}

export async function checkAuth() {
  try {
    const res = await fetchAPI("/api/auth/check");
    return res.json();
  } catch {
    return { authenticated: false };
  }
}

export async function getPendingQuotes() {
  const res = await fetchAPI("/api/pending-quotes");
  return res.json();
}

export async function getNeedsAttention() {
  const res = await fetchAPI("/api/needs-attention");
  return res.json();
}

export async function submitPrices(sessionId: string, prices: unknown[]) {
  const res = await fetchAPI("/api/submit-prices", {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId, prices }),
  });
  return res.json();
}

export async function getQuoteHistory() {
  const res = await fetchAPI("/api/quote-history");
  return res.json();
}

export async function getMetrics() {
  const res = await fetchAPI("/api/metrics");
  return res.json();
}

export async function getMonitor(includeArchived = false) {
  const url = includeArchived ? "/api/monitor?include_archived=1" : "/api/monitor";
  const res = await fetchAPI(url);
  return res.json();
}

export async function getSupplierResults(sessionId: string) {
  const res = await fetchAPI(`/api/supplier-results/${encodeURIComponent(sessionId)}`);
  return res.json();
}

export async function triggerSupplierSearch(sessionId: string) {
  const res = await fetchAPI(`/api/search-suppliers/${encodeURIComponent(sessionId)}`, {
    method: "POST",
  });
  return res.json();
}

export async function stopSupplierSearch(sessionId: string) {
  const res = await fetchAPI(`/api/stop-search/${encodeURIComponent(sessionId)}`, {
    method: "POST",
  });
  return res.json();
}


export async function archiveConversation(sessionId: string) {
  const res = await fetchAPI(`/api/conversations/${encodeURIComponent(sessionId)}/archive`, {
    method: "POST",
  });
  return res.json();
}

export async function unarchiveConversation(sessionId: string) {
  const res = await fetchAPI(`/api/conversations/${encodeURIComponent(sessionId)}/unarchive`, {
    method: "POST",
  });
  return res.json();
}

export async function deleteConversation(sessionId: string) {
  const res = await fetchAPI(`/api/conversations/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
  return res.json();
}

/** Full snapshot payload for a specific past search — used by the
 *  "Búsquedas anteriores → Ver detalle" modal on the transcript page. */
export async function getSearchSnapshot(sessionId: string, idx: number) {
  const res = await fetchAPI(
    `/api/transcript/${encodeURIComponent(sessionId)}/search-history/${idx}`,
  );
  return res.json();
}

export async function getErrors() {
  const res = await fetchAPI("/api/errors");
  return res.json();
}

export async function clearErrors() {
  const res = await fetchAPI("/api/errors", { method: "DELETE" });
  return res.json();
}

export async function getTranscript(sessionId: string) {
  const res = await fetchAPI(`/api/transcript/${sessionId}`);
  return res.json();
}

export async function sendReply(sessionId: string, message: string) {
  const res = await fetchAPI("/api/send-reply", {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId, message }),
  });
  return res.json();
}

export async function updateStatus(sessionId: string, status: string) {
  const res = await fetchAPI("/api/update-status", {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId, status }),
  });
  return res.json();
}

export async function getTenants() {
  const res = await fetchAPI("/api/tenants");
  return res.json();
}

export async function createTenant(data: Record<string, unknown>) {
  const res = await fetchAPI("/api/tenants", {
    method: "POST",
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function updateTenant(id: number, data: Record<string, unknown>) {
  const res = await fetchAPI(`/api/tenants/${id}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
  return res.json();
}

export async function getSubscription() {
  const res = await fetchAPI("/api/subscription");
  return res.json();
}

/** Las ventas registradas de la franquicia, las más recientes primero. */
export async function getVentas() {
  const res = await fetchAPI("/api/crm/ventas");
  const data = await res.json();
  return data.ventas ?? [];
}

/** Los clientes de la franquicia, con lo que llevan comprado. */
export async function getClientes() {
  const res = await fetchAPI("/api/crm/clientes");
  return (await res.json()).clientes ?? [];
}

/** Lo ganado por mes y por persona del staff. */
export async function getComisiones() {
  const res = await fetchAPI("/api/crm/comisiones");
  return (await res.json()).comisiones ?? [];
}

/** Conversión, motivos de cancelación y el corte por mes. */
export async function getReportes() {
  const res = await fetchAPI("/api/crm/reportes");
  return res.json();
}

/** Pagos que vencen y viajes que salen. Lo que hay que atender hoy. */
export async function getProximos() {
  const res = await fetchAPI("/api/crm/proximos");
  return res.json();
}

/** Los archivos guardados en una venta: itinerarios, vouchers, comprobantes. */
export async function getDocumentos(ventaId: number) {
  const res = await fetchAPI(`/api/crm/ventas/${ventaId}/documentos`);
  return (await res.json()).documentos ?? [];
}

/** Quita un documento adjuntado por error. Borrado real, sin deshacer. */
export async function eliminarDocumento(documentoId: number) {
  const res = await fetchAPI(`/api/crm/documentos/${documentoId}`, {
    method: "DELETE",
  });
  return res.json();
}

/** Monitor del Staff Bot (solo el administrador): una entrada por persona que habló con el bot.
 *  `desde`: «Contar desde ahora»; los fallos se cuentan desde ese momento y los anteriores salen aparte. */
export async function getMonitorStaff(desde?: string | null) {
  const res = await fetchAPI(`/api/crm/monitor${desde ? `?desde=${encodeURIComponent(desde)}` : ""}`);
  if (!res.ok) throw new Error(`monitor ${res.status}`);
  return (await res.json()).conversaciones ?? [];
}

/** La conversación completa de una persona con el Staff Bot, de la más vieja a la más nueva. */
export async function getChatStaff(franquicia: number, persona: number) {
  const res = await fetchAPI(`/api/crm/monitor/${franquicia}/${persona}`);
  if (!res.ok) throw new Error(`chat ${res.status}`);
  return res.json();
}

/** Una persona del equipo de la franquicia (`/api/crm/equipo`). */
export interface Persona {
  id: number;
  nombre: string;
  whatsapp: string;
  email: string;
  es_dueno: boolean;
  activo: boolean;
  acceso_panel: boolean;
}

export async function getEquipo(): Promise<Persona[]> {
  const res = await fetchAPI("/api/crm/equipo");
  return (await res.json()).equipo ?? [];
}

type Resultado = { ok: true; persona: Persona } | { ok: false; error: string };

async function resultadoDe(res: Response): Promise<Resultado> {
  const cuerpo = await res.json().catch(() => ({}));
  return res.ok ? { ok: true, persona: cuerpo.persona } : { ok: false, error: cuerpo.error || "No se pudo guardar." };
}

/** Da de alta a alguien: desde ese momento el bot le contesta. */
export async function agregarPersona(datos: Record<string, unknown>): Promise<Resultado> {
  return resultadoDe(await fetchAPI("/api/crm/equipo", { method: "POST", body: JSON.stringify(datos) }));
}

/** Desactiva o reactiva a alguien, lo hace o le quita lo de dueño, o le cambia el nombre, el correo o la contraseña del panel. */
export async function cambiarPersona(id: number, datos: Record<string, unknown>): Promise<Resultado> {
  return resultadoDe(await fetchAPI(`/api/crm/equipo/${id}`, { method: "PATCH", body: JSON.stringify(datos) }));
}
