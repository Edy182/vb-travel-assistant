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


/** Las ventas registradas de la franquicia, las más recientes primero. */
export async function getVentas() {
  const res = await fetchAPI("/api/crm/ventas");
  const data = await res.json();
  return data.ventas ?? [];
}

/** El directorio de proveedores de la franquicia, con sus contactos: información de referencia, sin cifras. */
export async function getProveedores() {
  const res = await fetchAPI("/api/crm/proveedores");
  if (!res.ok) throw new Error(`proveedores ${res.status}`);   // un fallo no es «no hay proveedores»: la pantalla avisa en lugar de mostrar el directorio vacío
  return (await res.json()).proveedores ?? [];
}

/** Un portal de proveedor de la franquicia: el nombre del botón y la dirección que abre. */
export interface Portal {
  id: number;
  nombre: string;
  url: string;
}

export async function getPortales(): Promise<Portal[]> {
  const res = await fetchAPI("/api/crm/portales");
  if (!res.ok) throw new Error(`portales ${res.status}`);   // un fallo no es «no hay portales»
  return (await res.json()).portales ?? [];
}

type ResultadoPortal = { ok: true; portal: Portal } | { ok: false; error: string };

async function resultadoPortal(res: Response): Promise<ResultadoPortal> {
  const cuerpo = await res.json().catch(() => ({}));
  return res.ok ? { ok: true, portal: cuerpo.portal } : { ok: false, error: cuerpo.error || "No se pudo guardar." };
}

/** Agrega un portal a la lista de la franquicia (solo un dueño); el servidor revisa la dirección. */
export async function crearPortal(nombre: string, url: string): Promise<ResultadoPortal> {
  return resultadoPortal(await fetchAPI("/api/crm/portales", { method: "POST", body: JSON.stringify({ nombre, url }) }));
}

export async function cambiarPortal(id: number, datos: { nombre?: string; url?: string }): Promise<ResultadoPortal> {
  return resultadoPortal(await fetchAPI(`/api/crm/portales/${id}`, { method: "PATCH", body: JSON.stringify(datos) }));
}

export async function borrarPortal(id: number): Promise<{ ok: true } | { ok: false; error: string }> {
  const res = await fetchAPI(`/api/crm/portales/${id}`, { method: "DELETE" });
  const cuerpo = await res.json().catch(() => ({}));
  return res.ok ? { ok: true } : { ok: false, error: cuerpo.error || "No se pudo quitar." };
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

/** Las comisiones y cuántas ventas activas no tienen comisión registrada (no están en ninguna suma). */
export async function getComisionesConAviso(): Promise<{ filas: any[]; sinComision: number }> {
  const res = await fetchAPI("/api/crm/comisiones");
  const cuerpo = await res.json();
  return { filas: cuerpo.comisiones ?? [], sinComision: cuerpo.ventas_sin_comision ?? 0 };
}

/** Conversión, motivos de cancelación y el corte por mes. `meses`: 3, 6 o 12 (los últimos N meses del calendario); `desde`/`hasta` (AAAA-MM-DD): un rango; sin nada, todo el historial. */
export async function getReportes(periodo: { meses?: number; desde?: string; hasta?: string } = {}) {
  const params = new URLSearchParams();
  if (periodo.meses) params.set("meses", String(periodo.meses));
  if (periodo.desde) params.set("desde", periodo.desde);
  if (periodo.hasta) params.set("hasta", periodo.hasta);
  const res = await fetchAPI(`/api/crm/reportes${params.size ? `?${params}` : ""}`);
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

/** Un recordatorio que un dueño le puso a alguien de su equipo (`/api/crm/recordatorios`, solo lectura). `vence` es la hora de la franquicia, sin zona. */
export interface RecordatorioPuesto {
  id: number;
  para: string;
  texto: string;
  vence: string | null;
  estado: "pending" | "claimed" | "sent" | "done" | "dismissed" | "postponed";
  estado_texto: string;
  pedido: string;
  enviado: string | null;
  veces_pospuesto: number;
  ultimo_pospuesto: string | null;
  avisos?: number;                 // cuántas veces salió el recordatorio (el primero y cada reenvío)
  reenvios_automaticos?: number;
  puede_reenviar?: boolean;        // salió y nadie lo contestó: el dueño puede mandarlo otra vez
  relacion?: "puse" | "asignado" | "propio";   // «puse» (se lo puse a otro), «asignado» (me lo puso otro), «propio» (me lo puse yo)
  puesto_por?: string;
  para_id?: number;
  proximo_aviso?: string | null;   // cuándo lo vuelve a mandar el bot solo (hora de la franquicia); vacío si ya se rindió
}

export async function getRecordatoriosPuestos(): Promise<RecordatorioPuesto[]> {
  const res = await fetchAPI("/api/crm/recordatorios");
  return (await res.json()).recordatorios ?? [];
}

/** «Reenviar ahora»: vuelve a mandar un recordatorio que salió y nadie contestó; el reloj del bot lo manda en un minuto. */
export async function reenviarRecordatorio(id: number, confirmado = false): Promise<{ ok: true; mensaje: string } | { ok: false; error: string; confirmar?: boolean }> {
  const res = await fetchAPI(`/api/crm/recordatorios/${id}/reenviar`, { method: "POST", body: JSON.stringify({ confirmado }) });
  const datos = await res.json().catch(() => ({}));
  return res.ok ? { ok: true, mensaje: datos.mensaje ?? "Se manda en un minuto." } : { ok: false, error: datos.error || "No se pudo reenviar.", confirmar: Boolean(datos.necesita_confirmacion) };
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
  // Lo que el dueño le dejó ver, además de lo suyo. Un dueño lo tiene todo siempre.
  permisos: { ver_todo: boolean; ver_comisiones: boolean; ver_documentos_sensibles: boolean };
  // La versión de la extensión del navegador con la que respondió su última cotización (null: nunca la ha usado) y si es la más nueva publicada.
  extension?: { version: string; visto: string; al_dia: boolean | null } | null;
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

/** El administrador de la plataforma da de alta a alguien en una franquicia (staff o dueño): desde ese momento el bot le contesta. */
export async function agregarPersona(franquicia: number, datos: Record<string, unknown>): Promise<Resultado> {
  return resultadoDe(await fetchAPI(`/api/crm/franquicias/${franquicia}/personas`, { method: "POST", body: JSON.stringify(datos) }));
}

/** Un WhatsApp de una persona: el principal (`id` null) o uno de los extra. */
export interface NumeroPersona {
  id: number | null;
  whatsapp: string;
  principal: boolean;
}

/** Una persona de una franquicia, con todos sus números (`/api/crm/franquicias/<id>/personas`, solo el administrador). */
export interface PersonaDeFranquicia {
  id: number;
  nombre: string;
  es_dueno: boolean;
  activo: boolean;
  email: string;
  numeros: NumeroPersona[];
}

type ResultadoNumeros = { ok: true; numeros: NumeroPersona[] } | { ok: false; error: string };

async function resultadoNumeros(res: Response): Promise<ResultadoNumeros> {
  const cuerpo = await res.json().catch(() => ({}));
  return res.ok ? { ok: true, numeros: cuerpo.numeros ?? [] } : { ok: false, error: cuerpo.error || "No se pudo guardar." };
}

export async function getPersonasDeFranquicia(franquicia: number): Promise<PersonaDeFranquicia[]> {
  const res = await fetchAPI(`/api/crm/franquicias/${franquicia}/personas`);
  if (!res.ok) throw new Error(`personas ${res.status}`);
  return (await res.json()).personas ?? [];
}

/** Otro WhatsApp para la misma persona: el bot le contesta a ese número como a ella. */
export async function agregarNumero(franquicia: number, persona: number, whatsapp: string): Promise<ResultadoNumeros> {
  return resultadoNumeros(await fetchAPI(`/api/crm/franquicias/${franquicia}/personas/${persona}/numeros`, { method: "POST", body: JSON.stringify({ whatsapp }) }));
}

/** Quita un número de una persona (`principal` para el principal: el siguiente pasa a serlo). Con un solo número no se puede: se desactiva a la persona. */
export async function quitarNumero(franquicia: number, persona: number, numero: number | "principal"): Promise<ResultadoNumeros> {
  return resultadoNumeros(await fetchAPI(`/api/crm/franquicias/${franquicia}/personas/${persona}/numeros/${numero}`, { method: "DELETE" }));
}

/** Desactiva o reactiva a una persona de cualquier franquicia. */
export async function activarPersona(franquicia: number, persona: number, activo: boolean): Promise<{ ok: true } | { ok: false; error: string }> {
  const res = await fetchAPI(`/api/crm/franquicias/${franquicia}/personas/${persona}/activo`, { method: "POST", body: JSON.stringify({ activo }) });
  const cuerpo = await res.json().catch(() => ({}));
  return res.ok ? { ok: true } : { ok: false, error: cuerpo.error || "No se pudo cambiar." };
}

/** Desactiva o reactiva a alguien, lo hace o le quita lo de dueño, o le cambia el nombre, el correo o la contraseña del panel. */
export async function cambiarPersona(id: number, datos: Record<string, unknown>): Promise<Resultado> {
  return resultadoDe(await fetchAPI(`/api/crm/equipo/${id}`, { method: "PATCH", body: JSON.stringify(datos) }));
}

/** Una franquicia de la plataforma (`/api/crm/franquicias`, solo el administrador). */
export interface Franquicia {
  id: number;
  nombre: string;
  slug: string;
  activa: boolean;
  personas: number;
  duenos: number;
  lista_duenos: { id: number; nombre: string; email: string; acceso_panel: boolean }[];
}

export async function getFranquicias(): Promise<Franquicia[]> {
  const res = await fetchAPI("/api/crm/franquicias");
  return (await res.json()).franquicias ?? [];
}

/** Una franquicia que puede entrar al panel, con su dueña, que desde ese momento le puede escribir al bot. */
export async function crearFranquicia(datos: Record<string, string>): Promise<{ ok: true } | { ok: false; error: string }> {
  const res = await fetchAPI("/api/crm/franquicias", { method: "POST", body: JSON.stringify(datos) });
  const cuerpo = await res.json().catch(() => ({}));
  return res.ok ? { ok: true } : { ok: false, error: cuerpo.error || "No se pudo crear." };
}

/** El administrador mira el panel como si fuera esa franquicia, solo lectura. */
export async function verComo(franquicia: number): Promise<boolean> {
  const res = await fetchAPI("/api/crm/ver-como", { method: "POST", body: JSON.stringify({ franquicia }) });
  return res.ok;
}

export async function salirDeVerComo(): Promise<boolean> {
  const res = await fetchAPI("/api/crm/ver-como", { method: "DELETE" });
  return res.ok;
}

/** Cada quien cambia su propia contraseña (pide la actual). */
export async function cambiarMiContrasena(actual: string, nueva: string): Promise<{ ok: true } | { ok: false; error: string }> {
  const res = await fetchAPI("/api/crm/mi-contrasena", { method: "POST", body: JSON.stringify({ actual, nueva }) });
  const cuerpo = await res.json().catch(() => ({}));
  return res.ok ? { ok: true } : { ok: false, error: cuerpo.error || "No se pudo cambiar." };
}

/** El administrador de la plataforma le pone una contraseña nueva a una dueña (y su correo, si no tenía). */
export async function restablecerDueno(franquicia: number, persona: number, password: string, email: string): Promise<{ ok: true } | { ok: false; error: string }> {
  const datos: Record<string, string> = { password };
  if (email) datos.email = email;
  const res = await fetchAPI(`/api/crm/franquicias/${franquicia}/personas/${persona}`, { method: "PATCH", body: JSON.stringify(datos) });
  const cuerpo = await res.json().catch(() => ({}));
  return res.ok ? { ok: true } : { ok: false, error: cuerpo.error || "No se pudo cambiar." };
}

/** Un dato que el formulario de edición ofrece (`/api/crm/ventas/<id>/edicion`, solo dueños). */
export interface CampoEditable {
  clave: string;
  etiqueta: string;
  tipo: "name" | "phone" | "text" | "date" | "money" | "currency" | "int" | "supplier";
  riesgoso: boolean;   // dinero y fechas límite: piden confirmación
  obligatorio: boolean;
}

export interface EdicionVenta {
  id: number;
  folio: number | null;
  tipo: "sale" | "quote";
  estatus: string;
  version: number;   // la versión que se estaba viendo: si la operación cambió, no se escribe nada
  editable: boolean;
  otras_ventas_del_cliente: number;
  valores: Record<string, string>;
  campos: CampoEditable[];
  motivos: string[];   // con lo que se puede cerrar una operación abierta (la misma lista que le pregunta el bot)
}

export async function getEdicionVenta(id: number): Promise<EdicionVenta> {
  const res = await fetchAPI(`/api/crm/ventas/${id}/edicion`);
  if (!res.ok) throw new Error(`edicion ${res.status}`);
  return (await res.json()).operacion;
}

export type ResultadoEdicion =
  | { ok: true; operacion: EdicionVenta }
  | { ok: false; error: string; necesitaConfirmacion: boolean; necesitaAlcance: boolean };

async function resultadoEdicion(res: Response): Promise<ResultadoEdicion> {
  const cuerpo = await res.json().catch(() => ({}));
  return res.ok
    ? { ok: true, operacion: cuerpo.operacion }
    : { ok: false, error: cuerpo.error || "No se pudo guardar.", necesitaConfirmacion: Boolean(cuerpo.necesita_confirmacion), necesitaAlcance: Boolean(cuerpo.necesita_alcance) };
}

/** Solo un dueño. Escribe igual que el bot: con la versión vista, la confirmación del dinero y el historial. */
export async function guardarVenta(
  id: number,
  datos: { version: number; cambios: Record<string, string | null>; alcance?: "operation" | "client"; confirmado?: boolean }
): Promise<ResultadoEdicion> {
  return resultadoEdicion(await fetchAPI(`/api/crm/ventas/${id}`, { method: "PATCH", body: JSON.stringify(datos) }));
}

/** El teléfono del cliente de una venta o cotización abierta: lo cambia quien la registró o un dueño (el resto de la edición es de dueños). */
export async function guardarTelefono(id: number, telefono: string): Promise<{ ok: true; telefono: string | null } | { ok: false; error: string }> {
  const res = await fetchAPI(`/api/crm/ventas/${id}/telefono`, { method: "PATCH", body: JSON.stringify({ telefono }) });
  const cuerpo = await res.json().catch(() => ({}));
  if (!res.ok) return { ok: false, error: cuerpo?.error || "No se pudo guardar el teléfono." };
  return { ok: true, telefono: cuerpo.cliente_telefono ?? null };
}

/** Solo un dueño: una venta abierta queda cancelada y una cotización abierta, perdida, con el motivo de la lista. Siempre con confirmación. */
export async function cerrarVenta(id: number, version: number, motivo: string, detalle: string): Promise<ResultadoEdicion> {
  const cuerpo: Record<string, unknown> = { version, motivo, confirmado: true };
  if (detalle.trim()) cuerpo.detalle = detalle.trim();
  return resultadoEdicion(await fetchAPI(`/api/crm/ventas/${id}/cerrar`, { method: "POST", body: JSON.stringify(cuerpo) }));
}

/** Solo un dueño: una venta cancelada o una cotización perdida vuelve a estar activa. */
export async function reactivarVenta(id: number, version: number): Promise<ResultadoEdicion> {
  return resultadoEdicion(await fetchAPI(`/api/crm/ventas/${id}/reactivar`, { method: "POST", body: JSON.stringify({ version, confirmado: true }) }));
}

/** Un cliente que ya existe y se parece al nombre que se está escribiendo (`/api/crm/clientes/similares`). */
export interface ClienteSimilar {
  id: number;
  nombre: string;
  operaciones: number;
  ultimo_destino: string;
}

/** Una operación igual a la que se va a registrar: mismo cliente, destino y salida. */
export interface RepetidaEncontrada {
  id: number;
  folio: number | null;
  cliente: string;
  destino: string;
  tipo: string;
  estatus: string;
}

export type ResultadoCrear =
  | { ok: true; operacion: { id: number; folio: number | null; cliente_creado: boolean } }
  | { ok: false; error: string; errores?: Record<string, string>; repetida?: RepetidaEncontrada };

/** Registra una cotización o una venta (`/api/crm/operaciones`): a nombre de quien entró, con las mismas reglas que el bot. */
export async function crearOperacion(cuerpo: Record<string, unknown>): Promise<ResultadoCrear> {
  const res = await fetchAPI("/api/crm/operaciones", { method: "POST", body: JSON.stringify(cuerpo) });
  const datos = await res.json().catch(() => ({}));
  if (res.ok) return { ok: true, operacion: datos.operacion };
  return { ok: false, error: datos.error || "No se pudo registrar.", errores: datos.errores, repetida: datos.repetida };
}

/** Un cobro de la comisión de una venta: lo que el mayorista ya pagó (documento 52). */
export interface CobroComision {
  id: number;
  monto: number;
  moneda: string;
  fecha: string | null;   // vacía cuando quien lo apuntó no recordaba el día
  nota: string;
}

export async function getCobrosComision(ventaId: number): Promise<CobroComision[]> {
  const res = await fetchAPI(`/api/crm/ventas/${ventaId}/comisiones-cobradas`);
  if (!res.ok) throw new Error(`cobros ${res.status}`);
  return (await res.json()).cobros ?? [];
}

export type ResultadoCobro = { ok: true } | { ok: false; error: string };

/** Apunta que el mayorista ya pagó (parte de) la comisión de una venta: quien la registró o un dueño; el servidor revisa que no pase de la comisión. */
export async function registrarCobroComision(ventaId: number, cuerpo: { monto: string; fecha: string; nota: string }): Promise<ResultadoCobro> {
  const res = await fetchAPI(`/api/crm/ventas/${ventaId}/comisiones-cobradas`, { method: "POST", body: JSON.stringify(cuerpo) });
  const datos = await res.json().catch(() => ({}));
  return res.ok ? { ok: true } : { ok: false, error: datos.error || "No se pudo apuntar el cobro." };
}

/** Un cobro equivocado no se edita: se anula (queda en el historial) y se apunta el bueno. */
export async function anularCobroComision(cobroId: number): Promise<ResultadoCobro> {
  const res = await fetchAPI(`/api/crm/comisiones-cobradas/${cobroId}`, { method: "DELETE" });
  const datos = await res.json().catch(() => ({}));
  return res.ok ? { ok: true } : { ok: false, error: datos.error || "No se pudo anular el cobro." };
}

export type ResultadoElegir =
  | { ok: true; operacion: { id: number; folio: number | null; cerradas: number; abiertas_de_otros: number } }
  | { ok: false; error: string; errores?: Record<string, string> };

/** Solo un dueño: la cotización pasa a venta y las otras opciones abiertas de su viaje se cierran («Eligió otra opción»), en una sola escritura: la del bot. */
export async function elegirOpcion(id: number, cuerpo: Record<string, unknown>): Promise<ResultadoElegir> {
  const res = await fetchAPI(`/api/crm/ventas/${id}/elegir`, { method: "POST", body: JSON.stringify(cuerpo) });
  const datos = await res.json().catch(() => ({}));
  if (res.ok) return { ok: true, operacion: datos.operacion };
  return { ok: false, error: datos.error || "No se pudo elegir esa opción.", errores: datos.errores };
}

export async function getClientesSimilares(nombre: string, telefono: string): Promise<ClienteSimilar[]> {
  const params = new URLSearchParams({ nombre });
  if (telefono) params.set("telefono", telefono);
  const res = await fetchAPI(`/api/crm/clientes/similares?${params.toString()}`);
  if (!res.ok) return [];
  return (await res.json()).clientes ?? [];
}
