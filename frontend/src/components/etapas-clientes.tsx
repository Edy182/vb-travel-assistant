"use client";

/**
 * Los clientes de la franquicia, ya armados por etapa, en la portada.
 *
 * Arriba, hasta tres frases con lo que los números dicen (quién trae el dinero, cuántos vuelven, cuánto está sin cerrar);
 * abajo, una tarjeta por etapa (prospecto, primera compra, recurrente, inactivo): cuántos son, qué parte de lo vendido es
 * suya, una línea con lo que distingue al grupo y los primeros clientes de cada uno. Es el patrón de los paneles de
 * segmentos de RFM (cuántos clientes y qué parte de los ingresos aporta cada segmento: Dotdigital, DenGage, Headset), sin
 * inventar nombres: las etapas son el ciclo de vida de las guías de CRM de agencias de viajes.
 *
 * Toda frase sale de cuentas sobre `/api/crm/clientes`; ninguna es una recomendación inventada ni lleva un umbral que
 * nadie midió: dice lo que hay.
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

const pesos = (n: number) => dinero(n, "MXN", true);
const suma = (xs: Cliente[], f: (c: Cliente) => number | null | undefined) => xs.reduce((s, c) => s + (f(c) ?? 0), 0);
const porciento = (parte: number, todo: number) => (todo > 0 ? Math.round((parte / todo) * 100) : 0);

/** Lo que se dice de cada cliente según su etapa: lo que de verdad lo distingue. */
function detalle(c: Cliente): string {
  switch (c.etapa) {
    case "prospecto":
      return `cotizó ${haceCuanto(c.ultimo)}${c.viajes > 1 ? ` · ${c.viajes} viajes` : ""}`;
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

/** La línea que distingue a cada grupo, con sus cuentas; vacía si no hay de qué hablar. */
function lineas(etapa: Etapa, grupo: Cliente[]): string[] {
  if (grupo.length === 0) return [];
  const sinPesos = grupo.some((c) => c.vendidos > 0 && c.vendido_mxn_estimado === null);   // sin tipo de cambio no se promedia: sería un número falso
  const vendido = suma(grupo, (c) => c.vendido_mxn_estimado);
  switch (etapa) {
    case "prospecto": {
      const abierto = grupo.some((c) => c.cotizaciones_abiertas > 0 && c.cotizado_abierto_mxn_estimado === null) ? 0 : suma(grupo, (c) => c.cotizado_abierto_mxn_estimado);
      const repetidos = grupo.filter((c) => c.viajes > 1).length;
      return [
        ...(abierto > 0 ? [`${pesos(abierto)} cotizados sin cerrar`] : []),
        ...(repetidos > 0 ? [`${repetidos === 1 ? "1 ya cotizó" : `${repetidos} ya cotizaron`} más de una vez sin comprar`] : []),
      ];
    }
    case "primera_compra":
      return vendido > 0 && !sinPesos ? [`Compra promedio: ${pesos(vendido / grupo.length)}`] : [];
    case "recurrente": {
      const compras = suma(grupo, (c) => c.vendidos);
      return [`${(compras / grupo.length).toFixed(1).replace(/\.0$/, "")} compras por cliente` + (vendido > 0 && !sinPesos ? ` · ${pesos(vendido / grupo.length)} cada uno` : "")];
    }
    case "inactivo":
      return vendido > 0 && !sinPesos ? [`Cada uno compró ${pesos(vendido / grupo.length)} en promedio`] : [];
  }
}

/** Las frases de arriba: lo que sale de juntar todos los clientes. */
function frases(clientes: Cliente[]): { texto: string; punto: string }[] {
  const out: { texto: string; punto: string }[] = [];
  const totalVendido = suma(clientes, (c) => c.vendido_mxn_estimado);
  const recurrentes = clientes.filter((c) => c.etapa === "recurrente");
  if (recurrentes.length > 0 && totalVendido > 0) {
    const n = recurrentes.length;
    out.push({
      texto: `${n === 1 ? "Tu cliente recurrente es" : `Tus ${n} clientes recurrentes son`} el ${porciento(n, clientes.length)} % de tus clientes y ${n === 1 ? "trae" : "traen"} el ${porciento(suma(recurrentes, (c) => c.vendido_mxn_estimado), totalVendido)} % de lo vendido.`,
      punto: ETAPAS.recurrente.punto,
    });
  }
  const compradores = clientes.filter((c) => c.vendidos > 0);
  if (compradores.length > 0) {
    const volvieron = compradores.filter((c) => c.vendidos > 1).length;
    out.push({
      texto: `${volvieron} de ${compradores.length} clientes que ya compraron volvieron a comprar (${porciento(volvieron, compradores.length)} %).`,
      punto: ETAPAS.primera_compra.punto,
    });
  }
  const conAbiertas = clientes.filter((c) => c.cotizaciones_abiertas > 0);
  if (conAbiertas.length > 0) {
    const n = suma(conAbiertas, (c) => c.cotizaciones_abiertas);
    const faltaCambio = conAbiertas.some((c) => c.cotizado_abierto_mxn_estimado === null);
    const prospectos = clientes.filter((c) => c.etapa === "prospecto" && c.ultimo).sort((a, b) => (a.ultimo ?? "").localeCompare(b.ultimo ?? ""));
    out.push({
      texto:
        `Hay ${faltaCambio ? "" : `${pesos(suma(conAbiertas, (c) => c.cotizado_abierto_mxn_estimado))} en `}${n} ${n === 1 ? "cotización abierta" : "cotizaciones abiertas"} esperando respuesta.` +
        (prospectos.length > 0 ? ` La más vieja de un prospecto es de ${haceCuanto(prospectos[0].ultimo)}.` : ""),
      punto: ETAPAS.prospecto.punto,
    });
  }
  return out;
}

export function EtapasClientes({ clientes }: { clientes: Cliente[] }) {
  if (clientes.length === 0) return null;
  const totalVendido = suma(clientes, (c) => c.vendido_mxn_estimado);
  const resumen = frases(clientes);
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
      {resumen.length > 0 ? (
        <div className="mb-4 grid gap-3 lg:grid-cols-3">
          {resumen.map((f) => (
            <div
              key={f.texto}
              className="flex gap-3 rounded-xl bg-gray-50 px-4 py-3 text-sm leading-snug text-gray-700 dark:bg-gray-900 dark:text-gray-300"
            >
              <span className={`mt-1.5 size-2 shrink-0 rounded-full ${f.punto}`} />
              <p>{f.texto}</p>
            </div>
          ))}
        </div>
      ) : null}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {ORDEN.map((etapa) => {
          const info = ETAPAS[etapa];
          const grupo = clientes.filter((c) => c.etapa === etapa).sort(ORDENAR[etapa]);
          const vendido = suma(grupo, (c) => c.vendido_mxn_estimado);
          const parte = totalVendido > 0 ? porciento(vendido, totalVendido) : null;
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
                {clientes.length > 0 ? (
                  <span className="ml-2 text-sm font-normal text-gray-400">· {porciento(grupo.length, clientes.length)} %</span>
                ) : null}
              </p>
              {lineas(etapa, grupo).map((l) => (
                <p key={l} className="mt-1.5 text-sm text-gray-700 dark:text-gray-300">{l}</p>
              ))}
              {parte !== null && vendido > 0 ? (
                <div className="mt-2">
                  <div className="h-1.5 overflow-hidden rounded-full bg-gray-100 dark:bg-gray-800">
                    <div className={`h-full rounded-full ${info.punto}`} style={{ width: `${Math.max(parte, 3)}%` }} />
                  </div>
                  <p className="mt-1 text-xs text-gray-500">
                    {parte} % de lo vendido · {pesos(vendido)}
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
