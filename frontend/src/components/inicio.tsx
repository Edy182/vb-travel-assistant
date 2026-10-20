"use client";

/**
 * Las piezas de la portada, del diseño de v0 (Altitude, el zip `travel-agency-crm-dashboard`) y la auditoría de UX del 2026-10-17: el encabezado con el saludo y el
 * filtro, la franja de lo que hay que atender, los destinos, las cotizaciones por seguir con su botón de WhatsApp, la tabla de operación con pestañas, los estados
 * de carga, vacíos y de error, y el desplegable de lo secundario.
 *
 * Los colores son los del tema: superficie `bg-white`, fondo `bg-slate-50`, texto `text-slate-950` (#111827), bordes `border-slate-200/80`. El texto chico va en
 * `text-slate-500` o más oscuro (contraste mínimo 4.5:1, WCAG AA): el `slate-400` solo queda en lo deshabilitado, que la norma exime.
 *
 * Lo que el diseño traía de ejemplo y aquí NO está como dato: el vuelo retrasado, «todos los sistemas funcionan», los «142 viajeros activos», la meta de conversión
 * de 30 % y el «follow-up in 2 hours increases close rate by 40 %». Cada cifra y cada frase sale de los datos de la franquicia.
 */

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowUpRight, ChevronDown, Filter, Inbox, MessageCircle, TriangleAlert } from "lucide-react";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { paisDe } from "@/lib/destinos";
import { saludoDe } from "@/lib/atmosferas";
import { useSesion } from "@/hooks/useSesion";
import { guardarTelefono } from "@/lib/api";
import { cx } from "@/lib/tremor";

const TONOS_AVATAR = [
  "bg-violet-100 text-violet-700",
  "bg-amber-100 text-amber-700",
  "bg-emerald-100 text-emerald-700",
  "bg-sky-100 text-sky-700",
  "bg-rose-100 text-rose-700",
];
const TONOS_DESTINO = ["bg-rose-100", "bg-blue-100", "bg-cyan-100", "bg-amber-100", "bg-emerald-100"];

function iniciales(nombre: string) {
  const p = nombre.trim().split(/\s+/).filter(Boolean);
  return ((p[0]?.[0] ?? "?") + (p[1]?.[0] ?? "")).toUpperCase();
}

function hash(texto: string) {
  let h = 0;
  for (const c of texto) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return h;
}

/** El enlace que abre WhatsApp con el chat del cliente y el mensaje ya escrito: quien lo abre lo revisa y le da enviar (no se manda nada solo). */
export function enlaceWhatsApp(telefono: string, mensaje: string): string | null {
  const numero = telefono.replace(/\D/g, "");
  return numero ? `https://wa.me/${numero}?text=${encodeURIComponent(mensaje)}` : null;
}

export function PuntoVivo({ tono = "bg-emerald-500" }: { tono?: string }) {
  return <span className={`inline-block size-1.5 animate-pulse rounded-full ${tono}`} />;
}

/** Un estado vacío que dice qué pasa y qué hacer: un ícono, una línea, otra de ayuda y un botón que lleva a algún lado. */
export function EstadoVacio({ titulo, texto, cta, className }: { titulo: string; texto?: string; cta?: { texto: string; href: string }; className?: string }) {
  return (
    <div className={cx("flex flex-col items-center rounded-lg border border-dashed border-slate-200 px-4 py-8 text-center", className)}>
      <span className="flex size-9 items-center justify-center rounded-full bg-slate-100">
        <Inbox className="size-4 text-slate-500" aria-hidden />
      </span>
      <p className="mt-3 text-xs font-semibold text-slate-950">{titulo}</p>
      {texto ? <p className="mt-1 max-w-xs text-[11px] leading-relaxed text-slate-500">{texto}</p> : null}
      {cta ? (
        <Link href={cta.href} className="mt-3 inline-flex h-8 items-center gap-1 rounded-md bg-slate-950 px-3 text-[11px] font-medium text-white transition hover:bg-slate-800">
          {cta.texto} <ArrowUpRight className="size-3" aria-hidden />
        </Link>
      ) : null}
    </div>
  );
}

/** Si alguna llamada falló, un aviso discreto con lo que no cargó y el botón para volver a intentarlo; lo que sí cargó se sigue viendo. */
export function AvisoError({ fallos, alReintentar }: { fallos: string[]; alReintentar: () => void }) {
  if (fallos.length === 0) return null;
  return (
    <div role="alert" className="mb-5 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[11px] text-red-800">
      <TriangleAlert className="size-3.5 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">
        No pudimos cargar: {fallos.join(", ")}. Lo que ves puede estar incompleto.
      </span>
      <button type="button" onClick={alReintentar} className="rounded-md border border-red-300 bg-white px-2.5 py-1 font-medium text-red-800 transition hover:bg-red-100">
        Reintentar
      </button>
    </div>
  );
}

/** Lo secundario, plegado: se abre con un clic y no estorba mientras tanto (divulgación progresiva). */
export function Divulgacion({ titulo, subtitulo, children }: { titulo: string; subtitulo?: string; children: React.ReactNode }) {
  return (
    <details className="group rounded-xl border border-slate-200/80 bg-white shadow-sm">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-xl p-4 text-sm font-semibold text-slate-950 marker:hidden [&::-webkit-details-marker]:hidden">
        <span>
          {titulo}
          {subtitulo ? <span className="ml-2 text-[11px] font-normal text-slate-500">{subtitulo}</span> : null}
        </span>
        <ChevronDown className="size-4 shrink-0 text-slate-500 transition-transform group-open:rotate-180" aria-hidden />
      </summary>
      <div className="space-y-5 border-t border-slate-200/80 p-4">{children}</div>
    </details>
  );
}

/** Los esqueletos de la portada: la misma geometría que las tarjetas de verdad (mismos rellenos, mismas alturas), para que al llegar los datos nada se mueva. */
export function EsqueletoInicio({ tarjetas = 3 }: { tarjetas?: number }) {
  const barra = "rounded bg-slate-200/60";
  return (
    <div aria-busy="true" aria-label="Cargando">
      <div className={cx("grid gap-3 min-[640px]:grid-cols-2", tarjetas >= 3 ? "min-[1100px]:grid-cols-3" : "")}>
        {Array.from({ length: tarjetas }, (_, i) => (
          <Card key={i} className="animate-pulse border-slate-200/80 bg-white p-4 shadow-sm">
            <div className={cx("h-2.5 w-28", barra)} />
            <div className={cx("mt-5 h-7 w-32", barra)} />
            <div className={cx("mt-4 h-2 w-full rounded-full", barra)} />
            <div className={cx("mt-3 h-8 w-full rounded-md", barra)} />
          </Card>
        ))}
      </div>
      <div className="mt-5 grid gap-5 xl:grid-cols-[1fr_1.35fr]">
        {[0, 1].map((i) => (
          <Card key={i} className="animate-pulse border-slate-200/80 bg-white shadow-sm">
            <CardHeader className="p-4 pb-2">
              <div className={cx("h-3.5 w-40", barra)} />
              <div className={cx("mt-2 h-2.5 w-56", barra)} />
            </CardHeader>
            <CardContent className="flex flex-col gap-2 p-4 pt-2">
              {[0, 1, 2].map((j) => (
                <div key={j} className="flex items-center gap-3 rounded-lg border border-slate-100 p-3">
                  <span className="size-9 shrink-0 rounded-full bg-slate-200/60" />
                  <div className="flex-1">
                    <div className={cx("h-3 w-32", barra)} />
                    <div className={cx("mt-2 h-2.5 w-24", barra)} />
                  </div>
                  <div className={cx("h-7 w-16 rounded-md", barra)} />
                </div>
              ))}
            </CardContent>
          </Card>
        ))}
      </div>
      <Card className="mt-5 animate-pulse overflow-hidden border-slate-200/80 bg-white p-0 shadow-sm">
        <CardHeader className="border-b border-slate-200/80 p-4">
          <div className={cx("h-3.5 w-36", barra)} />
          <div className={cx("mt-2 h-2.5 w-60", barra)} />
        </CardHeader>
        <div className="flex gap-4 border-b border-slate-200/80 px-4 py-3">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className={cx("h-3 w-14", barra)} />
          ))}
        </div>
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <div key={i} className="flex items-center gap-3 border-b border-slate-100 px-4 py-3">
            <span className="size-7 shrink-0 rounded-full bg-slate-200/60" />
            <div className={cx("h-3 w-40", barra)} />
            <div className={cx("ml-auto h-3 w-20", barra)} />
          </div>
        ))}
      </Card>
    </div>
  );
}

/** El encabezado: la fecha en mono, el saludo con su punto cian, el resumen en una línea y el filtro del periodo a la derecha. */
export function EncabezadoInicio({ nombre, filtro }: { nombre: string; filtro: React.ReactNode }) {
  // La fecha y la hora son de quien mira (el servidor tiene otra): se ponen al abrir, no al renderizar en el servidor.
  const [ahora, setAhora] = useState<Date | null>(null);
  useEffect(() => {
    const primera = setTimeout(() => setAhora(new Date()), 0);
    const id = setInterval(() => setAhora(new Date()), 30_000);
    return () => {
      clearTimeout(primera);
      clearInterval(id);
    };
  }, []);
  const primero = nombre.trim().split(/\s+/)[0];
  const fecha = ahora
    ? `${new Intl.DateTimeFormat("es-MX", { weekday: "long" }).format(ahora)} · ${new Intl.DateTimeFormat("es-MX", { day: "numeric", month: "long", year: "numeric" }).format(ahora)} · ${new Intl.DateTimeFormat("es-MX", { hour: "2-digit", minute: "2-digit", hour12: false }).format(ahora)}`
    : " ";
  return (
    <div className="relative mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <p className="mb-2 font-mono text-[10px] uppercase tracking-[.18em] text-slate-500">{fecha}</p>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">
          {ahora ? (primero ? `${saludoDe(ahora)}, ${primero}` : saludoDe(ahora)) : "Hola"}
          <span className="text-cyan-600">.</span>
        </h1>
      </div>
      {filtro}
    </div>
  );
}

/** El botón «Filtrar vista»: abre un menú con los periodos (los de siempre del panel: este mes, el pasado, este año y cualquier otro mes). */
export function FiltroPeriodo({
  periodos,
  meses,
  activo,
  alElegir,
  etiquetaActiva,
}: {
  etiquetaActiva: string;
  periodos: { id: string; etiqueta: string }[];
  meses: { id: string; etiqueta: string }[];
  activo: string;
  alElegir: (id: string) => void;
}) {
  const [abierto, setAbierto] = useState(false);
  const caja = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!abierto) return;
    const fuera = (e: MouseEvent) => {
      if (caja.current && !caja.current.contains(e.target as Node)) setAbierto(false);
    };
    const tecla = (e: KeyboardEvent) => e.key === "Escape" && setAbierto(false);
    document.addEventListener("mousedown", fuera);
    document.addEventListener("keydown", tecla);
    return () => {
      document.removeEventListener("mousedown", fuera);
      document.removeEventListener("keydown", tecla);
    };
  }, [abierto]);
  const elegir = (id: string) => {
    alElegir(id);
    setAbierto(false);
  };
  const clase = (id: string) =>
    cx("flex w-full items-center rounded px-2 py-2 text-left text-xs transition hover:bg-slate-50", activo === id ? "font-medium text-cyan-700" : "text-slate-700");
  return (
    <div ref={caja} className="relative">
      <button
        type="button"
        onClick={() => setAbierto((a) => !a)}
        aria-haspopup="menu"
        aria-expanded={abierto}
        className="inline-flex h-8 items-center gap-2 rounded-md border border-slate-200/80 bg-white px-2.5 text-xs text-slate-700 transition hover:bg-slate-50 max-md:h-11 max-md:px-3 max-md:active:scale-95"
      >
        <Filter className="size-3.5" />
        {etiquetaActiva}
        <ChevronDown className="size-3.5 text-slate-500" />
      </button>
      {abierto ? (
        <div role="menu" className="absolute z-20 mt-2 max-h-80 w-52 overflow-y-auto max-md:left-0 md:right-0 rounded-md border border-slate-200/80 bg-white p-1.5 shadow-lg">
          {periodos.map((p) => (
            <button key={p.id} type="button" role="menuitem" onClick={() => elegir(p.id)} className={clase(p.id)}>
              {p.etiqueta}
            </button>
          ))}
          {meses.length > 0 ? (
            <>
              <p className="px-2 pb-1 pt-2 font-mono text-[10px] uppercase tracking-wider text-slate-500">Otro mes</p>
              {meses.map((m) => (
                <button key={m.id} type="button" role="menuitem" onClick={() => elegir(`mes:${m.id}`)} className={clase(`mes:${m.id}`)}>
                  {m.etiqueta}
                </button>
              ))}
            </>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/** La franja de lo que hay que atender: lo vencido va en pastilla roja, lo demás en texto con su punto. Si no hay nada que atender, no dice nada (sin noticias, buenas noticias). */
export function PanelAtencion({ items }: { items: { texto: string; tono: "rojo" | "ambar" }[] }) {
  if (items.length === 0) return null;
  return (
    <div className="mb-6 flex items-center gap-2 overflow-x-auto rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-slate-700">
      <span className="flex shrink-0 items-center gap-1.5 font-medium uppercase text-amber-800">
        <PuntoVivo tono="bg-amber-500" /> Para atender
      </span>
      <span className="h-3 w-px shrink-0 bg-amber-200" />
      {items.map((i, n) => (
        <span key={i.texto} className="flex shrink-0 items-center gap-2">
          {n > 0 ? <span className="text-slate-400" aria-hidden>•</span> : null}
          {i.tono === "rojo" ? (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-red-200 bg-red-50 px-2 py-1 font-medium text-red-800">
              <PuntoVivo tono="bg-red-500" />
              <span className="font-mono text-[10px] uppercase tracking-wide">Vencido</span>
              <span>{i.texto}</span>
            </span>
          ) : (
            <span>{i.texto}</span>
          )}
        </span>
      ))}
    </div>
  );
}

/** Un enlace discreto a la lista completa. */
function VerTodos({ href, texto = "Ver todos" }: { href: string; texto?: string }) {
  return (
    <Link href={href} className="inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium text-cyan-700 transition hover:bg-cyan-50 max-md:min-h-11 max-md:text-xs">
      {texto} <ArrowUpRight className="size-3" aria-hidden />
    </Link>
  );
}

/** Los tres destinos con más viajes vendidos: el nombre y cuántos, nada más. */
export function TarjetaDestinos({ destinos }: { destinos: { nombre: string; valor: number; gente: string[] }[] }) {
  return (
    <Card className="border-slate-200/80 bg-white shadow-sm">
      <CardHeader className="flex flex-row items-center justify-between p-5 pb-3">
        <div>
          <CardTitle className="text-sm font-semibold text-slate-950">Destinos con más ventas</CardTitle>
        </div>
        {destinos.length > 0 ? <VerTodos href="/dashboard/viajes" /> : null}
      </CardHeader>
      <CardContent className="flex flex-col p-5 pt-2">
        {destinos.length === 0 ? (
          <EstadoVacio titulo="Aún no hay viajes vendidos" texto="Cuando cierres una venta, aquí verás qué destinos se mueven más." cta={{ texto: "Ver las cotizaciones", href: "/dashboard/viajes" }} />
        ) : (
          destinos.slice(0, 3).map((d) => (
            <div key={d.nombre} className="flex items-center gap-3 border-b border-slate-100 py-3 first:pt-0 last:border-0 last:pb-0">
              <span className={cx("flex size-9 shrink-0 items-center justify-center rounded-full font-mono text-[10px] font-bold text-slate-700", TONOS_DESTINO[hash(d.nombre) % TONOS_DESTINO.length])}>
                {paisDe(d.nombre) ?? "··"}
              </span>
              <p className="min-w-0 flex-1 truncate text-xs font-medium text-slate-950">{d.nombre}</p>
              <p className="shrink-0 text-xs tabular-nums text-slate-500">
                {d.valor} {d.valor === 1 ? "viaje" : "viajes"}
              </p>
            </div>
          ))
        )}
      </CardContent>
    </Card>
  );
}

export interface CotizacionPorSeguir {
  id: number;
  cliente: string;
  destino: string;
  dias: number;
  telefono: string;
  mensaje: string;      // el mensaje que ya va escrito en el WhatsApp de este cliente
  comision?: string;    // la comisión estimada de lo que tiene abierto, si el servidor la pudo estimar
}

const haceDias = (n: number) => (n <= 0 ? "hoy" : n === 1 ? "hace 1 día" : n < 60 ? `hace ${n} días` : `hace ${Math.round(n / 30)} meses`);

/** Las tres cotizaciones abiertas que llevan más tiempo esperando respuesta, cada una con su botón de WhatsApp a un clic con el mensaje ya escrito; «Ver todos» cuando hay más. */
/** El «Agregar teléfono» de una fila de «Cotizaciones por seguir»: el campo aparece en la misma fila; guarda con la ruta del teléfono (quien registró la cotización o un dueño) y avisa para recargar. */
function AgregarTelefono({ id, cliente, alGuardar }: { id: number; cliente: string; alGuardar?: () => void }) {
  const [abierto, setAbierto] = useState(false);
  const [valor, setValor] = useState("");
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);
  async function guardar(e: React.FormEvent) {
    e.preventDefault();
    setGuardando(true);
    setError("");
    const respuesta = await guardarTelefono(id, valor);
    setGuardando(false);
    if (!respuesta.ok) {
      setError(respuesta.error);
      return;
    }
    setAbierto(false);
    setValor("");
    alGuardar?.();
  }
  if (!abierto) {
    return (
      <button
        type="button"
        onClick={() => setAbierto(true)}
        title="Este cliente no tiene teléfono registrado: agrégalo para escribirle por WhatsApp"
        className="inline-flex h-8 shrink-0 items-center rounded-md border border-slate-300 bg-white px-3 text-[11px] font-medium text-slate-700 transition hover:bg-slate-50 max-md:h-11"
      >
        Agregar teléfono
      </button>
    );
  }
  return (
    <form onSubmit={guardar} className="flex shrink-0 flex-col items-end gap-1">
      <div className="flex items-center gap-1.5">
        <input
          type="tel"
          inputMode="tel"
          autoFocus
          value={valor}
          onChange={(e) => setValor(e.target.value)}
          placeholder="55 1234 5678"
          aria-label={`Teléfono de ${cliente}`}
          className="h-8 w-32 rounded-md border border-slate-300 bg-white px-2 text-[12px] text-slate-900 outline-none focus:border-cyan-500 max-md:h-11 max-md:text-base"
        />
        <button type="submit" disabled={guardando || !valor.trim()} className="inline-flex h-8 items-center rounded-md bg-slate-900 px-2.5 text-[11px] font-medium text-white disabled:opacity-50 max-md:h-11">
          {guardando ? "…" : "Guardar"}
        </button>
        <button type="button" onClick={() => { setAbierto(false); setError(""); }} aria-label="Cancelar" className="inline-flex h-8 items-center px-1.5 text-[12px] text-slate-500 max-md:h-11">
          ✕
        </button>
      </div>
      {error ? <p role="alert" className="max-w-56 text-right text-[11px] text-red-700">{error}</p> : null}
    </form>
  );
}

export function TarjetaSeguimiento({ cotizaciones, total, alGuardar }: { cotizaciones: CotizacionPorSeguir[]; total: number; alGuardar?: () => void }) {
  const { ver_como: verComo } = useSesion();
  return (
    <Card className="border-slate-200/80 bg-white shadow-sm">
      <CardHeader className="flex flex-row items-center justify-between p-5 pb-3">
        <div>
          <CardTitle className="text-sm font-semibold text-slate-950">Cotizaciones por seguir</CardTitle>
        </div>
        {total > cotizaciones.length ? <VerTodos href="/dashboard/viajes" texto={`Ver todos (${total})`} /> : null}
      </CardHeader>
      <CardContent className="flex flex-col p-5 pt-2">
        {cotizaciones.length === 0 ? (
          <EstadoVacio titulo="Sin cotizaciones por seguir. ¡Buen trabajo!" texto="Las cotizaciones nuevas aparecen aquí cuando las registras por WhatsApp." cta={{ texto: "Ver los viajes", href: "/dashboard/viajes" }} />
        ) : (
          cotizaciones.slice(0, 3).map((c) => {
            const enlace = enlaceWhatsApp(c.telefono, c.mensaje);
            return (
              <div key={c.id} className="flex items-center gap-3 border-b border-slate-100 py-3 first:pt-0 last:border-0 last:pb-0">
                <Avatar className="size-8">
                  <AvatarFallback className={cx("text-[10px] font-semibold", TONOS_AVATAR[hash(c.cliente) % TONOS_AVATAR.length])}>{iniciales(c.cliente)}</AvatarFallback>
                </Avatar>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs font-medium text-slate-950">{c.cliente}</p>
                  <p className="truncate text-[11px] text-slate-500">
                    {c.destino} · {haceDias(c.dias)}
                  </p>
                </div>
                {enlace ? (
                  <a
                    href={enlace}
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label={`Escribirle a ${c.cliente} por WhatsApp con el mensaje de seguimiento ya escrito`}
                    title="Abre WhatsApp con el mensaje ya escrito; tú le das enviar"
                    className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md bg-emerald-700 px-3 text-[11px] font-medium text-white shadow-sm transition hover:-translate-y-px hover:bg-emerald-800"
                  >
                    <MessageCircle className="size-3.5" aria-hidden />
                    Escribir
                  </a>
                ) : !verComo ? (
                  <AgregarTelefono id={c.id} cliente={c.cliente} alGuardar={alGuardar} />
                ) : (
                  <span title="Este cliente no tiene teléfono registrado" className="shrink-0 text-[11px] text-slate-400">
                    Sin teléfono
                  </span>
                )}
              </div>
            );
          })
        )}
      </CardContent>
    </Card>
  );
}

export interface FilaOperativa {
  id: number | string;
  cliente: string;
  destino: string;
  fecha: string;
  pastilla: { texto: string; punto: string };
  total: React.ReactNode;
  whatsapp?: { href: string; titulo: string };   // el atajo de un clic al final de la fila: escribirle al cliente con el mensaje ya escrito
}

export interface PestanaOperativa {
  id: string;
  etiqueta: string;
  filas: FilaOperativa[];
  aviso?: number;            // el número ámbar junto a la pestaña (el «3» de «Expiring» en el diseño)
  titulos?: { fecha?: string; total?: string };
  encabezado?: React.ReactNode;   // lo que va arriba de la tabla en esta pestaña (la barra de antigüedad de saldos, la línea de salidas)
  vacio?: { titulo: string; texto?: string; cta?: { texto: string; href: string } };
}

/** La tabla de operación del diseño («Recent itineraries»): pestañas arriba, un renglón por viaje, la fila lleva al viaje y, donde hay algo que cobrar o seguir, un botón de WhatsApp. */
export function TablaOperativa({ titulo, pestanas }: { titulo: string; pestanas: PestanaOperativa[] }) {
  const router = useRouter();
  const [activa, setActiva] = useState(pestanas[0]?.id ?? "");
  const actual = pestanas.find((p) => p.id === activa) ?? pestanas[0];
  if (!actual) return null;
  const filas = actual.filas.slice(0, 5);
  return (
    <Card className="overflow-hidden border-slate-200/80 bg-white p-0 shadow-sm">
      <CardHeader className="flex flex-col gap-4 border-b border-slate-200/80 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <CardTitle className="text-sm text-slate-950">{titulo}</CardTitle>
        </div>
        <Link href="/dashboard/viajes" className="inline-flex w-fit items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium text-cyan-700 transition hover:bg-cyan-50 max-md:min-h-11 max-md:text-xs">
          Ver todos <ArrowUpRight className="size-3" />
        </Link>
      </CardHeader>
      <div className="flex items-center gap-1 overflow-x-auto border-b border-slate-200/80 px-4 pt-2" role="tablist">
        {pestanas.map((p) => (
          <button
            key={p.id}
            type="button"
            role="tab"
            aria-selected={activa === p.id}
            onClick={() => setActiva(p.id)}
            className={cx(
              "shrink-0 border-b-2 px-3 py-2 text-[11px] font-medium transition max-md:min-h-11 max-md:px-4 max-md:text-xs",
              activa === p.id ? "border-cyan-600 text-cyan-700" : "border-transparent text-slate-600 hover:text-slate-950"
            )}
          >
            {p.etiqueta}
            {p.aviso ? <span className="ml-1.5 rounded bg-amber-100 px-1 text-[10px] text-amber-800">{p.aviso}</span> : null}
          </button>
        ))}
      </div>
      {actual.encabezado ? <div className="border-b border-slate-100 px-4 py-4">{actual.encabezado}</div> : null}
      <CardContent className="overflow-x-auto p-0">
        {filas.length === 0 ? (
          <div className="p-6">
            <EstadoVacio
              titulo={actual.vacio?.titulo ?? "Nada en esta pestaña"}
              texto={actual.vacio?.texto}
              cta={actual.vacio?.cta ?? { texto: "Ver los viajes", href: "/dashboard/viajes" }}
            />
          </div>
        ) : (
          <>
            {/* En el celular: tarjetas, no tabla. El cliente, lo que debe saber de un vistazo y el toque directo para escribirle. */}
            <ul className="divide-y divide-slate-100 md:hidden">
              {filas.map((f) => (
                <li key={f.id} className="flex items-center gap-1 pr-2">
                  <button
                    type="button"
                    onClick={() => router.push(`/dashboard/viajes?q=${encodeURIComponent(f.cliente)}`)}
                    className="flex min-h-14 min-w-0 flex-1 items-center gap-3 px-4 py-3 text-left transition active:bg-slate-50"
                  >
                    <Avatar className="size-9">
                      <AvatarFallback className="bg-slate-100 text-xs">{iniciales(f.cliente)}</AvatarFallback>
                    </Avatar>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-sm font-medium text-slate-950">{f.cliente}</span>
                      <span className="mt-0.5 flex items-center gap-1.5 text-xs text-slate-500">
                        <PuntoVivo tono={f.pastilla.punto} />
                        <span className="truncate">
                          {f.destino} · {f.fecha}
                        </span>
                      </span>
                    </span>
                    <span className="shrink-0 text-right">
                      <span className="block font-mono text-sm font-semibold text-slate-950">{f.total}</span>
                      <span className="block text-xs text-slate-500">{f.pastilla.texto}</span>
                    </span>
                  </button>
                  {f.whatsapp ? (
                    <a
                      href={f.whatsapp.href}
                      target="_blank"
                      rel="noopener noreferrer"
                      aria-label={f.whatsapp.titulo}
                      className="flex size-11 shrink-0 items-center justify-center rounded-full bg-emerald-50 text-emerald-700 transition active:scale-95"
                    >
                      <MessageCircle className="size-5" aria-hidden />
                    </a>
                  ) : null}
                </li>
              ))}
            </ul>
          <table className="w-full min-w-[700px] text-left max-md:hidden">
            <thead>
              <tr className="border-b border-slate-200/80 bg-slate-50 font-mono text-[10px] uppercase tracking-wider text-slate-500">
                <th className="px-4 py-3 font-normal">Cliente</th>
                <th className="px-3 py-3 font-normal">Destino</th>
                <th className="px-3 py-3 font-normal">{actual.titulos?.fecha ?? "Salida"}</th>
                <th className="px-3 py-3 font-normal">Estatus</th>
                <th className="px-3 py-3 text-right font-normal">{actual.titulos?.total ?? "Total"}</th>
                <th className="w-12 px-3 py-3 font-normal"><span className="sr-only">Escribirle</span></th>
              </tr>
            </thead>
            <tbody>
              {filas.map((f) => (
                <tr
                  key={f.id}
                  onClick={() => router.push(`/dashboard/viajes?q=${encodeURIComponent(f.cliente)}`)}
                  className="cursor-pointer border-b border-slate-100 transition hover:bg-cyan-50/40"
                >
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <Avatar className="size-7">
                        <AvatarFallback className="bg-slate-100 text-[10px]">{iniciales(f.cliente)}</AvatarFallback>
                      </Avatar>
                      <div>
                        <p className="text-xs font-medium text-slate-950">{f.cliente}</p>
                      </div>
                    </div>
                  </td>
                  <td className="px-3 py-3 text-xs text-slate-700">
                    {f.destino}
                  </td>
                  <td className="px-3 py-3 font-mono text-[11px] text-slate-700">{f.fecha}</td>
                  <td className="px-3 py-3">
                    <Badge variant="outline" className="gap-1.5 border-slate-200/80 text-[10px]">
                      <PuntoVivo tono={f.pastilla.punto} />
                      {f.pastilla.texto}
                    </Badge>
                  </td>
                  <td className="px-3 py-3 text-right font-mono text-xs font-semibold text-slate-950">{f.total}</td>
                  <td className="px-3 py-3 text-right">
                    {f.whatsapp ? (
                      <a
                        href={f.whatsapp.href}
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        aria-label={f.whatsapp.titulo}
                        title={f.whatsapp.titulo}
                        className="inline-flex size-8 items-center justify-center rounded-md border border-slate-200/80 text-emerald-700 transition hover:bg-emerald-50"
                      >
                        <MessageCircle className="size-3.5" aria-hidden />
                      </a>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </>
        )}
        {actual.filas.length > filas.length ? (
          <div className="border-t border-slate-100 px-4 py-3 text-center">
            <VerTodos href="/dashboard/viajes" texto={`Ver los ${actual.filas.length} en Viajes`} />
          </div>
        ) : null}
      </CardContent>
    </Card>
  );
}

/** Una tarjeta del diseño con su título y su línea de ayuda: dentro van las gráficas y los bloques que Voyage tiene y el diseño no. */
export function CajaV0({ titulo, subtitulo, derecha, children, className, sinRelleno }: { titulo: string; subtitulo?: string; derecha?: React.ReactNode; children: React.ReactNode; className?: string; sinRelleno?: boolean }) {
  return (
    <Card className={cx("border-slate-200/80 bg-white shadow-sm", className)}>
      <CardHeader className="flex flex-row items-center justify-between p-4 pb-2">
        <div>
          <CardTitle className="text-sm text-slate-950">{titulo}</CardTitle>
          {subtitulo ? <p className="mt-1 text-[11px] text-slate-500">{subtitulo}</p> : null}
        </div>
        {derecha}
      </CardHeader>
      <CardContent className={sinRelleno ? "p-0 pt-2" : "p-4 pt-2"}>{children}</CardContent>
    </Card>
  );
}

/** Los clientes inactivos (ya compraron y llevan más de un año sin comprar): la única etapa de clientes con una acción clara (escribirles). El año es una regla nuestra, no una norma: ninguna guía da un umbral. Sin ninguno, no aparece. */
export function TarjetaReactivar({ cuantos }: { cuantos: number }) {
  if (cuantos <= 0) return null;
  return (
    <Card className="border-slate-200/80 bg-white gap-0 py-0 shadow-sm">
      <CardContent className="flex items-center gap-3 p-4">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-gray-400/15 font-mono text-xs font-bold tabular-nums text-gray-600">{cuantos}</span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-xs font-medium text-slate-950">{cuantos === 1 ? "Cliente inactivo" : "Clientes inactivos"}</p>
          <p className="truncate text-[11px] text-slate-500">Sin comprar hace más de un año</p>
        </div>
        <VerTodos href="/dashboard/clientes?etapa=inactivo" texto="Ver" />
      </CardContent>
    </Card>
  );
}
