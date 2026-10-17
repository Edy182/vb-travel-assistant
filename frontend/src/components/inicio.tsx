"use client";

/**
 * Las piezas de la portada, copiadas del diseño de v0 (Altitude, el zip `travel-agency-crm-dashboard`): el encabezado con el saludo y el filtro, la franja de lo que
 * hay que atender, los destinos, las cotizaciones por seguir y la tabla de operación con pestañas. Las clases, los espacios y la estructura son los del diseño.
 *
 * Lo que el diseño traía de ejemplo y aquí NO está como dato, porque no es de nadie: el vuelo retrasado, «todos los sistemas funcionan», los «142 viajeros activos»,
 * la meta de conversión de 30 % y el «follow-up in 2 hours increases close rate by 40 %». Cada cifra y cada frase sale de los datos de la franquicia. Lo que el diseño
 * trae y Voyage todavía no tiene (la campana, «Nueva cotización», Calendario, Configuración) se dibuja igual pero deshabilitado.
 */

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowUpRight, ChevronDown, Filter, MessageCircle } from "lucide-react";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PilaDeAvatares } from "@/components/identidad";
import { paisDe } from "@/lib/destinos";
import { saludoDe } from "@/lib/atmosferas";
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

export function PuntoVivo({ tono = "bg-emerald-500" }: { tono?: string }) {
  return <span className={`inline-block size-1.5 animate-pulse rounded-full ${tono}`} />;
}

/** El encabezado: la fecha en mono, el saludo con su punto cian, el resumen en una línea y el filtro del periodo a la derecha. */
export function EncabezadoInicio({ nombre, resumen, filtro }: { nombre: string; resumen: string; filtro: React.ReactNode }) {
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
    <div className="relative mb-5 flex flex-wrap items-end justify-between gap-4">
      <div>
        <p className="mb-2 font-mono text-[10px] uppercase tracking-[.18em] text-slate-500">{fecha}</p>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">
          {ahora ? (primero ? `${saludoDe(ahora)}, ${primero}` : saludoDe(ahora)) : "Hola"}
          <span className="text-cyan-600">.</span>
        </h1>
        <p className="mt-1 text-sm text-slate-500">{resumen}</p>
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
}: {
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
    cx("flex w-full items-center rounded px-2 py-2 text-left text-xs transition hover:bg-slate-50", activo === id ? "font-medium text-cyan-700" : "text-slate-600");
  return (
    <div ref={caja} className="relative">
      <button
        type="button"
        onClick={() => setAbierto((a) => !a)}
        aria-haspopup="menu"
        aria-expanded={abierto}
        className="inline-flex h-8 items-center gap-2 rounded-md border border-slate-200 bg-white px-2.5 text-xs text-slate-600 transition hover:bg-slate-50"
      >
        <Filter className="size-3.5" />
        Filtrar vista
        <ChevronDown className="size-3.5 text-slate-400" />
      </button>
      {abierto ? (
        <div role="menu" className="absolute right-0 z-20 mt-2 max-h-80 w-52 overflow-y-auto rounded-md border border-slate-200 bg-white p-1.5 shadow-lg">
          {periodos.map((p) => (
            <button key={p.id} type="button" role="menuitem" onClick={() => elegir(p.id)} className={clase(p.id)}>
              {p.etiqueta}
            </button>
          ))}
          {meses.length > 0 ? (
            <>
              <p className="px-2 pb-1 pt-2 font-mono text-[9px] uppercase tracking-wider text-slate-400">Otro mes</p>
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

/** La franja de lo que hay que atender, como la «LIVE SYSTEM ALERTS» del diseño: lo vencido va en pastilla roja, lo demás en texto con su punto. Si no hay nada, lo dice en verde. */
export function PanelAtencion({ items }: { items: { texto: string; tono: "rojo" | "ambar" }[] }) {
  if (items.length === 0) {
    return (
      <div className="mb-5 flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-[10px] font-medium text-emerald-700">
        <PuntoVivo /> Todo al corriente: sin saldos vencidos ni salidas esta semana.
      </div>
    );
  }
  return (
    <div className="mb-5 flex items-center gap-2 overflow-x-auto rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] text-slate-500">
      <span className="flex shrink-0 items-center gap-1.5 font-medium uppercase text-amber-700">
        <PuntoVivo tono="bg-amber-500" /> Para atender
      </span>
      <span className="h-3 w-px shrink-0 bg-amber-200" />
      {items.map((i, n) => (
        <span key={i.texto} className="flex shrink-0 items-center gap-2">
          {n > 0 ? <span className="text-slate-300">•</span> : null}
          {i.tono === "rojo" ? (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-red-200 bg-red-50 px-2 py-1 font-medium text-red-700">
              <PuntoVivo tono="bg-red-500" />
              <span className="font-mono text-[9px] uppercase tracking-wide">Vencido</span>
              <span className="text-red-800">{i.texto}</span>
            </span>
          ) : (
            <span>{i.texto}</span>
          )}
        </span>
      ))}
    </div>
  );
}

/** Los destinos con más viajes vendidos («Top destination velocity» del diseño), con la gente que los compró y el atajo a sus viajes. */
export function TarjetaDestinos({ destinos }: { destinos: { nombre: string; valor: number; gente: string[] }[] }) {
  return (
    <Card className="border-slate-200 bg-white shadow-sm">
      <CardHeader className="flex flex-row items-center justify-between p-4 pb-2">
        <div>
          <CardTitle className="text-sm">Destinos con más ventas</CardTitle>
          <p className="mt-1 text-[11px] text-slate-500">Dónde se está vendiendo más, y a quién</p>
        </div>
        {destinos.length > 0 ? (
          <Badge variant="outline" className="gap-1 text-[9px] text-emerald-700">
            <PuntoVivo /> {destinos.reduce((s, d) => s + d.valor, 0)} VIAJES
          </Badge>
        ) : null}
      </CardHeader>
      <CardContent className="flex flex-col gap-2 p-4 pt-2">
        {destinos.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-200 p-6 text-center text-xs text-slate-400">Aún no hay viajes vendidos.</p>
        ) : (
          destinos.slice(0, 3).map((d) => (
            <div key={d.nombre} className="flex items-center gap-3 rounded-lg border border-slate-100 bg-slate-50 p-3">
              <span className={cx("flex size-9 items-center justify-center rounded-full font-mono text-[9px] font-bold text-slate-700", TONOS_DESTINO[hash(d.nombre) % TONOS_DESTINO.length])}>
                {paisDe(d.nombre) ?? "··"}
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-xs font-semibold">{d.nombre}</p>
                <p className="text-[10px] text-slate-500">
                  {d.valor} {d.valor === 1 ? "viaje vendido" : "viajes vendidos"}
                </p>
              </div>
              <PilaDeAvatares nombres={d.gente} />
              <Link
                href={`/dashboard/viajes?q=${encodeURIComponent(d.nombre)}`}
                className="inline-flex h-7 shrink-0 items-center rounded-md border border-slate-200 bg-white px-2 text-[9px] font-medium text-slate-700 transition hover:bg-slate-50"
              >
                Ver viajes
              </Link>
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
  comision?: string;   // la comisión estimada de lo que tiene abierto, si el servidor la pudo estimar
}

const haceDias = (n: number) => (n <= 0 ? "hoy" : n === 1 ? "hace 1 día" : n < 60 ? `hace ${n} días` : `hace ${Math.round(n / 30)} meses`);

/** Las cotizaciones abiertas que llevan más tiempo esperando respuesta («Lead heatmap · urgent actions» del diseño), con el atajo a WhatsApp del cliente. */
export function TarjetaSeguimiento({ cotizaciones, total }: { cotizaciones: CotizacionPorSeguir[]; total: number }) {
  return (
    <Card className="border-slate-200 bg-white shadow-sm">
      <CardHeader className="flex flex-row items-center justify-between p-4 pb-2">
        <div>
          <CardTitle className="text-sm">Cotizaciones por seguir</CardTitle>
          <p className="mt-1 text-[11px] text-slate-500">Las que llevan más tiempo esperando respuesta del cliente</p>
        </div>
        {total > 0 ? <Badge className="bg-amber-50 text-[9px] text-amber-700">{total} {total === 1 ? "necesita atención" : "necesitan atención"}</Badge> : null}
      </CardHeader>
      <CardContent className="flex flex-col gap-2 p-4 pt-2">
        {cotizaciones.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-200 p-6 text-center text-xs text-slate-400">No hay cotizaciones abiertas.</p>
        ) : (
          cotizaciones.map((c) => {
            const numero = c.telefono.replace(/\D/g, "");
            return (
              <div key={c.id} className="flex items-center gap-3 rounded-lg border border-slate-100 p-3">
                <Avatar className="size-8">
                  <AvatarFallback className={cx("text-[9px] font-semibold", TONOS_AVATAR[hash(c.cliente) % TONOS_AVATAR.length])}>{iniciales(c.cliente)}</AvatarFallback>
                </Avatar>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs font-semibold">{c.cliente}</p>
                  <p className="truncate text-[10px] text-slate-500">
                    {c.destino} · {haceDias(c.dias)} desde que cotizó
                  </p>
                </div>
                {c.comision ? <p className="font-mono text-xs font-semibold" title="Comisión estimada de lo que tiene abierto">{c.comision}</p> : null}
                {numero ? (
                  <a
                    href={`https://wa.me/${numero}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label={`Escribirle a ${c.cliente} por WhatsApp`}
                    title="Abrir WhatsApp"
                    className="flex size-8 items-center justify-center rounded-md border border-slate-200 text-emerald-600 transition hover:bg-emerald-50"
                  >
                    <MessageCircle className="size-3.5" />
                  </a>
                ) : (
                  <span
                    aria-disabled="true"
                    title="Este cliente no tiene teléfono registrado"
                    className="flex size-8 cursor-not-allowed items-center justify-center rounded-md border border-slate-200 text-slate-300"
                  >
                    <MessageCircle className="size-3.5" />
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
  meta?: string;
  destino: string;
  fecha: string;
  pastilla: { texto: string; punto: string };
  total: React.ReactNode;
}

export interface PestanaOperativa {
  id: string;
  etiqueta: string;
  filas: FilaOperativa[];
  aviso?: number;            // el número ámbar junto a la pestaña (el «3» de «Expiring» en el diseño)
  titulos?: { fecha?: string; total?: string };
  encabezado?: React.ReactNode;   // lo que va arriba de la tabla en esta pestaña (la barra de antigüedad de saldos, la línea de salidas)
  vacio?: string;
}

/** La tabla de operación del diseño («Recent itineraries»): pestañas arriba, un renglón por viaje, la fila lleva al viaje. Las pestañas son las nuestras: todos, vendidos,
 * cotizados, por cobrar, por salir y los que no se cerraron. */
export function TablaOperativa({ titulo, subtitulo, pestanas }: { titulo: string; subtitulo: string; pestanas: PestanaOperativa[] }) {
  const router = useRouter();
  const [activa, setActiva] = useState(pestanas[0]?.id ?? "");
  const actual = pestanas.find((p) => p.id === activa) ?? pestanas[0];
  if (!actual) return null;
  const filas = actual.filas.slice(0, 12);
  return (
    <Card className="overflow-hidden border-slate-200 bg-white p-0 shadow-sm">
      <CardHeader className="flex flex-col gap-4 border-b border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <CardTitle className="text-sm">{titulo}</CardTitle>
          <p className="mt-1 text-[11px] text-slate-500">{subtitulo}</p>
        </div>
        <Link href="/dashboard/viajes" className="inline-flex w-fit items-center gap-1 rounded-md px-2 py-1 text-[10px] font-medium text-cyan-700 transition hover:bg-cyan-50">
          Ver todos <ArrowUpRight className="size-3" />
        </Link>
      </CardHeader>
      <div className="flex items-center gap-1 overflow-x-auto border-b border-slate-200 px-4 pt-2" role="tablist">
        {pestanas.map((p) => (
          <button
            key={p.id}
            type="button"
            role="tab"
            aria-selected={activa === p.id}
            onClick={() => setActiva(p.id)}
            className={cx(
              "shrink-0 border-b-2 px-3 py-2 text-[10px] font-medium transition",
              activa === p.id ? "border-cyan-600 text-cyan-700" : "border-transparent text-slate-500 hover:text-slate-900"
            )}
          >
            {p.etiqueta}
            {p.aviso ? <span className="ml-1.5 rounded bg-amber-100 px-1 text-[9px] text-amber-700">{p.aviso}</span> : null}
          </button>
        ))}
      </div>
      {actual.encabezado ? <div className="border-b border-slate-100 px-4 py-4">{actual.encabezado}</div> : null}
      <CardContent className="overflow-x-auto p-0">
        {filas.length === 0 ? (
          <p className="p-8 text-center text-xs text-slate-400">{actual.vacio ?? "Nada en esta pestaña."}</p>
        ) : (
          <table className="w-full min-w-[700px] text-left">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 font-mono text-[9px] uppercase tracking-wider text-slate-400">
                <th className="px-4 py-3 font-normal">Cliente</th>
                <th className="px-3 py-3 font-normal">Destino</th>
                <th className="px-3 py-3 font-normal">{actual.titulos?.fecha ?? "Salida"}</th>
                <th className="px-3 py-3 font-normal">Estatus</th>
                <th className="px-3 py-3 text-right font-normal">{actual.titulos?.total ?? "Total"}</th>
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
                        <AvatarFallback className="bg-slate-100 text-[9px]">{iniciales(f.cliente)}</AvatarFallback>
                      </Avatar>
                      <div>
                        <p className="text-xs font-medium">{f.cliente}</p>
                        {f.meta ? <p className="text-[9px] text-slate-500">{f.meta}</p> : null}
                      </div>
                    </div>
                  </td>
                  <td className="px-3 py-3 text-xs text-slate-600">
                    <span className="inline-flex items-center gap-1.5">
                      {paisDe(f.destino) ? <span className="rounded bg-slate-100 px-1 font-mono text-[9px] font-semibold text-slate-500">{paisDe(f.destino)}</span> : null}
                      {f.destino}
                    </span>
                  </td>
                  <td className="px-3 py-3 font-mono text-[10px] text-slate-600">{f.fecha}</td>
                  <td className="px-3 py-3">
                    <Badge variant="outline" className="gap-1.5 border-slate-200 text-[9px]">
                      <PuntoVivo tono={f.pastilla.punto} />
                      {f.pastilla.texto}
                    </Badge>
                  </td>
                  <td className="px-3 py-3 text-right font-mono text-xs font-semibold">{f.total}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  );
}

/** Una tarjeta del diseño con su título y su línea de ayuda: dentro van las gráficas y los bloques que Voyage tiene y el diseño no. */
export function CajaV0({ titulo, subtitulo, derecha, children, className }: { titulo: string; subtitulo?: string; derecha?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <Card className={cx("border-slate-200 bg-white shadow-sm", className)}>
      <CardHeader className="flex flex-row items-center justify-between p-4 pb-2">
        <div>
          <CardTitle className="text-sm">{titulo}</CardTitle>
          {subtitulo ? <p className="mt-1 text-[11px] text-slate-500">{subtitulo}</p> : null}
        </div>
        {derecha}
      </CardHeader>
      <CardContent className="p-4 pt-2">{children}</CardContent>
    </Card>
  );
}
