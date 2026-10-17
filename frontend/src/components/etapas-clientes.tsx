"use client";

/**
 * Los clientes de la franquicia, ya armados por etapa, en la portada.
 *
 * Cuatro tarjetas, una por etapa (prospecto, primera compra, recurrente, inactivo): cuántos son, qué parte de lo vendido
 * es suya y quiénes son los primeros de cada grupo, con lo que importa de cada uno (cuándo cotizó, cuándo compró). Es el
 * patrón de los paneles de segmentos de RFM (cuántos clientes y qué parte de los ingresos aporta cada segmento: Dotdigital,
 * DenGage, Headset), sin inventar nombres: las etapas son el ciclo de vida de las guías de CRM de agencias de viajes.
 *
 * Todo sale de `/api/crm/clientes`, que ya trae la etapa; aquí solo se agrupa y se cuenta.
 */

import Link from "next/link";
import { RiArrowRightLine } from "@remixicon/react";
import { dinero } from "@/components/panel";
import { ETAPAS, type Cliente, type Etapa } from "@/components/tabla/columnas-clientes";

const ORDEN: Etapa[] = ["prospecto", "primera_compra", "recurrente", "inactivo"];
const MUESTRA = 3;   // los primeros de cada grupo; los demás están en Clientes

function dias(iso: string | null): number | null {
  if (!iso) return null;
  const d = new Date(iso + "T00:00:00");
  const hoy = new Date();
  hoy.setHours(0, 0, 0, 0);   // días de calendario: a mediodía, «hace 3 días» no debe salir como 4
  return Math.max(0, Math.round((hoy.getTime() - d.getTime()) / 86_400_000));
}

function haceCuanto(iso: string | null): string {
  const n = dias(iso);
  if (n === null) return "";
  if (n === 0) return "hoy";
  if (n === 1) return "ayer";
  if (n < 60) return `hace ${n} días`;
  return `hace ${Math.round(n / 30)} meses`;
}

/** Lo que se dice de cada cliente según su etapa: lo que de verdad lo distingue. */
function detalle(c: Cliente): string {
  switch (c.etapa) {
    case "prospecto":
      return `cotizó ${haceCuanto(c.ultimo)}`;
    case "primera_compra":
      return `compró ${haceCuanto(c.ultima_compra)}`;
    case "recurrente":
      return `${c.vendidos} compras`;
    case "inactivo":
      return `última compra ${haceCuanto(c.ultima_compra)}`;
  }
}

/** Cómo se ordena cada grupo: a quién mirar primero. */
const ORDENAR: Record<Etapa, (a: Cliente, b: Cliente) => number> = {
  prospecto: (a, b) => (b.ultimo ?? "").localeCompare(a.ultimo ?? ""),                 // el que cotizó más reciente: aún está tibio
  primera_compra: (a, b) => (b.ultima_compra ?? "").localeCompare(a.ultima_compra ?? ""),
  recurrente: (a, b) => b.vendidos - a.vendidos || (b.vendido_mxn_estimado ?? 0) - (a.vendido_mxn_estimado ?? 0),
  inactivo: (a, b) => (b.vendido_mxn_estimado ?? 0) - (a.vendido_mxn_estimado ?? 0),    // los que más compraron: los que vale la pena recuperar
};

export function EtapasClientes({ clientes }: { clientes: Cliente[] }) {
  if (clientes.length === 0) return null;
  const totalVendido = clientes.reduce((s, c) => s + (c.vendido_mxn_estimado ?? 0), 0);
  return (
    <section>
      <div className="mb-3 flex items-baseline justify-between">
        <h2 className="text-base font-semibold text-gray-900 dark:text-gray-50">Tus clientes</h2>
        <Link
          href="/dashboard/clientes"
          className="flex items-center gap-1 text-sm text-rose-600 transition-opacity hover:opacity-70 dark:text-rose-500"
        >
          Ver todos <RiArrowRightLine className="size-4" />
        </Link>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {ORDEN.map((etapa) => {
          const info = ETAPAS[etapa];
          const grupo = clientes.filter((c) => c.etapa === etapa).sort(ORDENAR[etapa]);
          const vendido = grupo.reduce((s, c) => s + (c.vendido_mxn_estimado ?? 0), 0);
          const parte = totalVendido > 0 ? Math.round((vendido / totalVendido) * 100) : null;
          return (
            <div
              key={etapa}
              className="flex flex-col rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-gray-800 dark:bg-gray-950"
            >
              <div className="flex items-center gap-2">
                <span className={`size-2.5 rounded-full ${info.punto}`} />
                <h3 className="text-sm font-medium text-gray-900 dark:text-gray-50">{info.etiqueta}</h3>
              </div>
              <p className="mt-0.5 text-xs text-gray-400">{info.regla}</p>
              <p className="mt-3 text-3xl font-semibold tabular-nums text-gray-900 dark:text-gray-50">
                {grupo.length}
                <span className="ml-1.5 text-sm font-normal text-gray-400">
                  {grupo.length === 1 ? "cliente" : "clientes"}
                </span>
              </p>
              {parte !== null && vendido > 0 ? (
                <div className="mt-2">
                  <div className="h-1.5 overflow-hidden rounded-full bg-gray-100 dark:bg-gray-800">
                    <div className={`h-full rounded-full ${info.punto}`} style={{ width: `${Math.max(parte, 3)}%` }} />
                  </div>
                  <p className="mt-1 text-xs text-gray-500">
                    {parte} % de lo vendido · {dinero(vendido, "MXN", true)}
                  </p>
                </div>
              ) : (
                <p className="mt-2 text-xs text-gray-400">
                  {etapa === "prospecto" ? "Aún no compran" : "Sin ventas registradas"}
                </p>
              )}
              <ul className="mt-3 flex-1 space-y-1.5 border-t border-gray-100 pt-3 dark:border-gray-800">
                {grupo.length === 0 ? (
                  <li className="text-sm text-gray-400">Nadie por ahora</li>
                ) : (
                  grupo.slice(0, MUESTRA).map((c) => (
                    <li key={c.id} className="flex items-baseline justify-between gap-2 text-sm">
                      <span className="truncate text-gray-900 dark:text-gray-50">{c.nombre}</span>
                      <span className="shrink-0 text-xs text-gray-400">{detalle(c)}</span>
                    </li>
                  ))
                )}
              </ul>
              {grupo.length > MUESTRA ? (
                <p className="mt-2 text-xs text-gray-400">y {grupo.length - MUESTRA} más</p>
              ) : null}
            </div>
          );
        })}
      </div>
    </section>
  );
}
