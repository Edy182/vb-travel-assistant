"use client";

/**
 * Las piezas de la portada en el diseño nuevo (Altitude, de v0): la franja de lo que hay que atender, los destinos con más ventas, las cotizaciones por
 * seguir y la tabla de últimos movimientos con sus pestañas.
 *
 * Lo que el diseño traía de ejemplo y aquí NO está porque no es de nadie: el vuelo retrasado y «todos los sistemas funcionan», los «142 viajeros activos»,
 * la meta de conversión de 30 % y el «follow-up in 2 hours increases close rate by 40 %». Cada cifra y cada frase de aquí sale de los datos de la franquicia
 * que la pantalla ya traía; lo que no hay, no se pinta.
 */

import { useState } from "react";
import Link from "next/link";
import { ArrowUpRight, MessageCircle } from "lucide-react";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PilaDeAvatares } from "@/components/identidad";
import { paisDe } from "@/lib/destinos";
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

/** La franja de lo que hay que atender: saldos vencidos, lo que vence y sale pronto. Si no hay nada, lo dice en verde. */
export function PanelAtencion({ items }: { items: { texto: string; tono: "rojo" | "ambar" }[] }) {
  if (items.length === 0) {
    return (
      <div className="flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-[10px] font-medium text-emerald-700">
        <PuntoVivo /> Todo al corriente: sin saldos vencidos ni salidas esta semana.
      </div>
    );
  }
  return (
    <div className="flex items-center gap-2 overflow-x-auto rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-[10px] text-slate-500">
      <span className="flex shrink-0 items-center gap-1.5 font-medium uppercase text-amber-700">
        <PuntoVivo tono="bg-amber-500" /> Para atender
      </span>
      <span className="h-3 w-px shrink-0 bg-amber-200" />
      {items.map((i) => (
        <span
          key={i.texto}
          className={cx(
            "inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-1 font-medium",
            i.tono === "rojo" ? "border-red-200 bg-red-50 text-red-700" : "border-amber-200 bg-white text-amber-800"
          )}
        >
          <PuntoVivo tono={i.tono === "rojo" ? "bg-red-500" : "bg-amber-500"} />
          {i.texto}
        </span>
      ))}
    </div>
  );
}

/** Los destinos con más viajes vendidos, con la gente que los compró. */
export function TarjetaDestinos({ destinos }: { destinos: { nombre: string; valor: number; gente: string[] }[] }) {
  return (
    <Card className="border-slate-200 bg-white shadow-sm">
      <CardHeader className="flex flex-row items-center justify-between p-4 pb-2">
        <div>
          <CardTitle className="text-sm">Destinos con más ventas</CardTitle>
          <p className="mt-1 text-[11px] text-slate-500">Lo que más se ha vendido, y a quién</p>
        </div>
        {destinos.length > 0 ? (
          <Badge variant="outline" className="gap-1 text-[9px] text-slate-600">
            {destinos.reduce((s, d) => s + d.valor, 0)} viajes
          </Badge>
        ) : null}
      </CardHeader>
      <CardContent className="flex flex-col gap-2 p-4 pt-2">
        {destinos.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-200 p-6 text-center text-xs text-slate-400">Aún no hay viajes vendidos.</p>
        ) : (
          destinos.map((d) => (
            <div key={d.nombre} className="flex items-center gap-3 rounded-lg border border-slate-100 bg-slate-50 p-3">
              <span className={cx("flex size-9 shrink-0 items-center justify-center rounded-full font-mono text-[9px] font-bold text-slate-700", TONOS_DESTINO[hash(d.nombre) % TONOS_DESTINO.length])}>
                {paisDe(d.nombre) ?? "··"}
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-semibold">{d.nombre}</p>
                <p className="text-[10px] text-slate-500">
                  {d.valor} {d.valor === 1 ? "viaje vendido" : "viajes vendidos"}
                </p>
              </div>
              <PilaDeAvatares nombres={d.gente} />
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
}

const haceDias = (n: number) => (n <= 0 ? "hoy" : n === 1 ? "hace 1 día" : n < 60 ? `hace ${n} días` : `hace ${Math.round(n / 30)} meses`);

/** Las cotizaciones abiertas que llevan más tiempo esperando respuesta, con el atajo para escribirle al cliente por WhatsApp. */
export function TarjetaSeguimiento({ cotizaciones, total }: { cotizaciones: CotizacionPorSeguir[]; total: number }) {
  return (
    <Card className="border-slate-200 bg-white shadow-sm">
      <CardHeader className="flex flex-row items-center justify-between p-4 pb-2">
        <div>
          <CardTitle className="text-sm">Cotizaciones por seguir</CardTitle>
          <p className="mt-1 text-[11px] text-slate-500">Las que llevan más tiempo esperando respuesta</p>
        </div>
        {total > 0 ? <Badge className="bg-amber-50 text-[9px] text-amber-700">{total} {total === 1 ? "espera" : "esperan"} respuesta</Badge> : null}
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
                    {c.destino} · cotizó {haceDias(c.dias)}
                  </p>
                </div>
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
                ) : null}
              </div>
            );
          })
        )}
      </CardContent>
    </Card>
  );
}

export interface Movimiento {
  id: number;
  cliente: string;
  telefono: string;
  destino: string;
  salida: string;
  estatus: string;
  precio: string;
}

const PESTANAS: { id: string; etiqueta: string; coincide: (estatus: string) => boolean }[] = [
  { id: "todas", etiqueta: "Todos", coincide: () => true },
  { id: "vendidas", etiqueta: "Vendidos", coincide: (e) => e === "vendida" },
  { id: "cotizadas", etiqueta: "Cotizados", coincide: (e) => e === "cotizada" },
  { id: "cerradas", etiqueta: "Perdidos y cancelados", coincide: (e) => e === "perdida" || e === "cancelada" },
];

const PUNTO_ESTATUS: Record<string, string> = {
  vendida: "bg-emerald-500",
  cotizada: "bg-amber-500",
  perdida: "bg-red-500",
  cancelada: "bg-red-500",
};

/** Los últimos movimientos, con pestañas por estatus. */
export function TablaMovimientos({ movimientos, vacio }: { movimientos: Movimiento[]; vacio?: React.ReactNode }) {
  const [pestana, setPestana] = useState("todas");
  const actual = PESTANAS.find((p) => p.id === pestana) ?? PESTANAS[0];
  const filas = movimientos.filter((m) => actual.coincide(m.estatus)).slice(0, 8);
  return (
    <Card className="overflow-hidden border-slate-200 bg-white p-0 shadow-sm">
      <CardHeader className="flex flex-col gap-4 border-b border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <CardTitle className="text-sm">Últimos movimientos</CardTitle>
          <p className="mt-1 text-[11px] text-slate-500">Los viajes más recientes, de cualquier estatus</p>
        </div>
        <Link href="/dashboard/viajes" className="inline-flex w-fit items-center gap-1 rounded-md px-2 py-1 text-[10px] font-medium text-cyan-700 transition hover:bg-cyan-50">
          Ver todos <ArrowUpRight className="size-3" />
        </Link>
      </CardHeader>
      <div className="flex items-center gap-1 overflow-x-auto border-b border-slate-200 px-4 pt-2" role="tablist">
        {PESTANAS.map((p) => {
          const n = movimientos.filter((m) => p.coincide(m.estatus)).length;
          return (
            <button
              key={p.id}
              type="button"
              role="tab"
              aria-selected={pestana === p.id}
              onClick={() => setPestana(p.id)}
              className={cx(
                "shrink-0 border-b-2 px-3 py-2 text-[11px] font-medium transition",
                pestana === p.id ? "border-cyan-600 text-cyan-700" : "border-transparent text-slate-500 hover:text-slate-900"
              )}
            >
              {p.etiqueta}
              <span className="ml-1.5 rounded bg-slate-100 px-1 font-mono text-[9px] text-slate-500">{n}</span>
            </button>
          );
        })}
      </div>
      <CardContent className="overflow-x-auto p-0">
        {filas.length === 0 ? (
          vacio ?? <p className="p-8 text-center text-xs text-slate-400">Nada en esta pestaña.</p>
        ) : (
          <table className="w-full min-w-[640px] text-left">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 font-mono text-[9px] uppercase tracking-wider text-slate-400">
                <th className="px-4 py-3 font-normal">Cliente</th>
                <th className="px-3 py-3 font-normal">Destino</th>
                <th className="px-3 py-3 font-normal">Salida</th>
                <th className="px-3 py-3 font-normal">Estatus</th>
                <th className="px-3 py-3 text-right font-normal">Precio</th>
              </tr>
            </thead>
            <tbody>
              {filas.map((m) => (
                <tr key={m.id} className="border-b border-slate-100 transition hover:bg-cyan-50/40">
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <Avatar className="size-7">
                        <AvatarFallback className="bg-slate-100 text-[9px]">{iniciales(m.cliente)}</AvatarFallback>
                      </Avatar>
                      <p className="text-xs font-medium">{m.cliente}</p>
                    </div>
                  </td>
                  <td className="px-3 py-3 text-xs text-slate-600">
                    <span className="inline-flex items-center gap-1.5">
                      {paisDe(m.destino) ? <span className="rounded bg-slate-100 px-1 font-mono text-[9px] font-semibold text-slate-500">{paisDe(m.destino)}</span> : null}
                      {m.destino}
                    </span>
                  </td>
                  <td className="px-3 py-3 font-mono text-[10px] text-slate-600">{m.salida}</td>
                  <td className="px-3 py-3">
                    <Badge variant="outline" className="gap-1.5 border-slate-200 text-[9px]">
                      <PuntoVivo tono={PUNTO_ESTATUS[m.estatus] ?? "bg-slate-400"} />
                      {m.estatus}
                    </Badge>
                  </td>
                  <td className="px-3 py-3 text-right font-mono text-xs font-semibold">{m.precio}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  );
}
