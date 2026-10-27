"use client";

/**
 * El calendario: el mes completo, siempre, y debajo lo que vence y lo que sale.
 *
 * Arriba va la cuadrícula del mes (`CalendarioMes`), que se ve haya o no cosas pendientes: sirve para ubicarse, y cada día con algo lleva sus
 * puntos. Tocar un día muestra qué hay ese día. Debajo sigue la agenda de siempre (lo vencido primero, después lo que viene, día por día),
 * porque para saber qué toca hoy y esta semana una lista se lee mejor que doce toques en la cuadrícula.
 *
 * Los datos salen de lo que el panel ya sabe (`/api/crm/proximos`): los cobros pendientes de ventas activas (con la fecha límite de pago) y los
 * viajes que salen. El servidor entrega los próximos 30 días y lo vencido, así que los meses lejanos se ven sin puntos: la cuadrícula es
 * el calendario, no un historial.
 *
 * No incluye los recordatorios del bot: viven en otra tabla y el panel no los lee todavía.
 */

import { useMemo, useState, useSyncExternalStore } from "react";
import { RiHandCoinLine, RiPlaneLine } from "@remixicon/react";
import { getProximos } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { PageTransition } from "@/components/page-transition";
import { CalendarioMes, type Marcas } from "@/components/calendario-mes";
import { Encabezado, EsqueletoTabla, Fondo } from "@/components/tremor/shell";
import { AvisoError } from "@/components/inicio";
import { dinero, fecha } from "@/components/panel";
import { cx } from "@/lib/tremor";

interface PorLiquidar {
  id: number;
  cliente_nombre: string;
  destino: string;
  precio_venta: number | null;
  moneda: string;
  fecha_limite_pago: string;
  abonado: number;
}

interface PorSalir {
  id: number;
  cliente_nombre: string;
  destino: string;
  fecha_ida: string;
}

interface Proximos {
  por_liquidar: PorLiquidar[];
  por_salir: PorSalir[];
}

type Evento = { clave: string; dia: string; tipo: "cobro" | "salida"; cliente: string; destino: string; detalle: string };

const DIAS = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];

/** «2026-10-18» de hoy, en la hora local de quien mira (no en UTC: a las 8 de la noche en México ya sería mañana). */
function hoyLocal(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const sinSuscripcion = () => () => {};

function enDias(dia: string, desde: string): number {
  const [a, b, c] = dia.split("-").map(Number);
  const [x, y, z] = desde.split("-").map(Number);
  return Math.round((Date.UTC(a, b - 1, c) - Date.UTC(x, y - 1, z)) / 86_400_000);
}

/** El título de un día: «Hoy», «Mañana», o el día de la semana y la fecha. */
function tituloDelDia(dia: string, hoy: string): string {
  const n = enDias(dia, hoy);
  if (n === 0) return "Hoy";
  if (n === 1) return "Mañana";
  const [a, b, c] = dia.split("-").map(Number);
  return `${DIAS[new Date(a, b - 1, c).getDay()]} ${fecha(dia)}`;
}

function eventosDe(datos: Proximos): Evento[] {
  const cobros = datos.por_liquidar.map<Evento>((c) => ({
    clave: `cobro-${c.id}`,
    dia: c.fecha_limite_pago.slice(0, 10),
    tipo: "cobro",
    cliente: c.cliente_nombre,
    destino: c.destino,
    detalle: `Falta ${dinero(Math.max((c.precio_venta ?? 0) - (c.abonado ?? 0), 0), c.moneda)}`,
  }));
  const salidas = datos.por_salir.map<Evento>((s) => ({
    clave: `salida-${s.id}`,
    dia: s.fecha_ida.slice(0, 10),
    tipo: "salida",
    cliente: s.cliente_nombre,
    destino: s.destino,
    detalle: "Sale de viaje",
  }));
  return [...cobros, ...salidas].sort((a, b) => a.dia.localeCompare(b.dia) || a.tipo.localeCompare(b.tipo));
}

function Fila({ e, vencido }: { e: Evento; vencido: boolean }) {
  const Icono = e.tipo === "cobro" ? RiHandCoinLine : RiPlaneLine;
  return (
    <li className="flex min-h-14 items-center gap-3 px-3.5 py-2.5">
      <span className={cx("flex size-9 shrink-0 items-center justify-center rounded-full", e.tipo === "cobro" ? (vencido ? "bg-red-50 text-red-700" : "bg-amber-50 text-amber-700") : "bg-sky-50 text-sky-700")}>
        <Icono className="size-4" aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-slate-950">{e.cliente}</p>
        <p className="truncate text-xs text-slate-500">{e.destino}</p>
      </div>
      <p className={cx("shrink-0 text-right text-xs", vencido ? "font-medium text-red-700" : "text-slate-600")}>{e.detalle}</p>
    </li>
  );
}

export default function CalendarioPage() {
  const { datos, cargando, error, recargar } = useDatos<Proximos>(async () => {
    const respuesta = await getProximos();
    return { por_liquidar: respuesta?.por_liquidar ?? [], por_salir: respuesta?.por_salir ?? [] };
  }, { por_liquidar: [], por_salir: [] });
  // La fecha de hoy es de quien mira: en el servidor no existe (`null`), y así la cuadrícula no se pinta con el día de otra zona horaria.
  const hoy = useSyncExternalStore(sinSuscripcion, hoyLocal, () => null);
  const [eleccion, setEleccion] = useState<string | null>(null);
  const elegido = eleccion ?? hoy;
  const { vencidos, dias, marcas, delDia } = useMemo(() => {
    const marcas = new Map<string, Marcas>();
    if (!hoy) return { vencidos: [] as Evento[], dias: [] as [string, Evento[]][], marcas, delDia: [] as Evento[] };
    const todos = eventosDe(datos);
    for (const e of todos) {
      const m = marcas.get(e.dia) ?? { cobros: 0, vencidos: 0, salidas: 0 };
      if (e.tipo === "salida") m.salidas += 1;
      else if (e.dia < hoy) m.vencidos += 1;
      else m.cobros += 1;
      marcas.set(e.dia, m);
    }
    const pasados = todos.filter((e) => e.tipo === "cobro" && e.dia < hoy);
    const futuros = todos.filter((e) => e.dia >= hoy);
    const porDia = new Map<string, Evento[]>();
    for (const e of futuros) porDia.set(e.dia, [...(porDia.get(e.dia) ?? []), e]);
    return { vencidos: pasados, dias: [...porDia.entries()], marcas, delDia: todos.filter((e) => e.dia === (eleccion ?? hoy)) };
  }, [datos, hoy, eleccion]);
  const cobros = datos.por_liquidar.length;
  const salidas = datos.por_salir.length;

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          eyebrow="Gestión"
          titulo="Calendario"
          detalle={cargando ? "Cargando…" : `${cobros} cobro${cobros !== 1 ? "s" : ""} por recibir · ${salidas} viaje${salidas !== 1 ? "s" : ""} por salir`}
        />
        <div className="space-y-5">
          {hoy && elegido ? (
            <>
              <CalendarioMes hoy={hoy} elegido={elegido} marcas={marcas} alElegir={setEleccion} />
              <section aria-label={`Qué hay ${tituloDelDia(elegido, hoy).toLowerCase()}`}>
                <h2 className="mb-2 px-1 font-mono text-[11px] uppercase tracking-wider text-slate-500">{tituloDelDia(elegido, hoy)}</h2>
                {delDia.length > 0 ? (
                  <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200/80 bg-white shadow-sm">
                    {delDia.map((e) => (
                      <Fila key={e.clave} e={e} vencido={e.tipo === "cobro" && e.dia < hoy} />
                    ))}
                  </ul>
                ) : (
                  <p className="rounded-xl border border-dashed border-slate-200 bg-white/60 px-4 py-5 text-center text-sm text-slate-500">
                    {cargando ? "Cargando…" : "No hay cobros ni salidas este día."}
                  </p>
                )}
              </section>
            </>
          ) : null}

          {cargando ? (
            <EsqueletoTabla />
          ) : error ? (
            <AvisoError fallos={["el calendario"]} alReintentar={recargar} />
          ) : (
            <>
              {vencidos.length > 0 ? (
                <section aria-label="Cobros vencidos">
                  <h2 className="mb-2 px-1 font-mono text-[11px] uppercase tracking-wider text-red-700">Vencidos</h2>
                  <ul className="divide-y divide-slate-100 rounded-xl border border-red-200 bg-white shadow-sm">
                    {vencidos.map((e) => (
                      <Fila key={e.clave} e={{ ...e, detalle: `${e.detalle} · venció ${fecha(e.dia)}` }} vencido />
                    ))}
                  </ul>
                </section>
              ) : null}
              {hoy && dias.length > 0 ? (
                <section aria-label="Lo que viene" className="space-y-5">
                  <h2 className="px-1 text-sm font-semibold text-slate-950">Lo que viene</h2>
                  {dias.map(([dia, eventos]) => (
                    <section key={dia} aria-label={tituloDelDia(dia, hoy)}>
                      <h3 className="mb-2 px-1 font-mono text-[11px] uppercase tracking-wider text-slate-500">{tituloDelDia(dia, hoy)}</h3>
                      <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200/80 bg-white shadow-sm">
                        {eventos.map((e) => (
                          <Fila key={e.clave} e={e} vencido={false} />
                        ))}
                      </ul>
                    </section>
                  ))}
                </section>
              ) : null}
            </>
          )}
        </div>
      </Fondo>
    </PageTransition>
  );
}
