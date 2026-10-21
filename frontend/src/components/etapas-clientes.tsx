"use client";

/**
 * Los clientes de la franquicia, ya armados por etapa, en la portada.
 *
 * Arriba, dos barras que se comparan (cómo se reparten los clientes y cómo se reparte la comisión entre las etapas) y hasta
 * tres frases con lo que dicen los números (quién trae la comisión, cuántos vuelven, cuánto está sin cerrar); abajo, una
 * tarjeta por etapa (prospecto, primera compra, recurrente, inactivo): cuántos son, qué parte de lo vendido es
 * suya, una línea con lo que distingue al grupo y los primeros clientes de cada uno. Es el patrón de los paneles de
 * segmentos de RFM (cuántos clientes y qué parte de los ingresos aporta cada segmento: Dotdigital, DenGage, Headset), sin
 * inventar nombres: las etapas son el ciclo de vida de las guías de CRM de agencias de viajes.
 *
 * El dinero que se cuenta es la COMISIÓN, no lo vendido: lo vendido no es de la franquicia (Edgar, 2026-10-17). Lo de las
 * cotizaciones abiertas es un estimado con la comisión promedio de la franquicia, y el servidor lo da solo con ventas
 * suficientes para sacar un promedio.
 *
 * Toda frase sale de cuentas sobre `/api/crm/clientes`; ninguna es una recomendación inventada ni lleva un umbral que
 * nadie midió: dice lo que hay.
 */

import Link from "next/link";
import { RiArrowRightLine } from "@remixicon/react";
import { dinero } from "@/components/panel";
import { ETAPAS, type Cliente, type Etapa } from "@/components/tabla/columnas-clientes";

const ORDEN: Etapa[] = ["prospecto", "prospecto_perdido", "primera_compra", "recurrente", "inactivo"];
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

/** Un punto por viaje del cliente: lleno si se vendió, hueco si no. Se ve de un vistazo quién cierra y quién solo cotiza. */
function Puntos({ vendidos, viajes, color }: { vendidos: number; viajes: number; color: string }) {
  const total = Math.min(viajes, 6);
  const llenos = Math.min(vendidos, total);
  return (
    <span className="flex shrink-0 items-center gap-0.5" title={`${vendidos} de ${viajes} viajes vendidos`}>
      {Array.from({ length: total }, (_, i) => (
        <span key={i} className={`size-1.5 rounded-full ${i < llenos ? color : "border border-gray-300 dark:border-gray-600"}`} />
      ))}
      {viajes > 6 ? <span className="ml-0.5 text-[10px] text-slate-500">+{viajes - 6}</span> : null}
    </span>
  );
}

/** Lo que se dice de cada cliente según su etapa: lo que de verdad lo distingue. */
function detalle(c: Cliente): string {
  switch (c.etapa) {
    case "prospecto":
      return `cotizó ${haceCuanto(c.ultimo)}`;
    case "prospecto_perdido":
      return `su última cotización fue ${haceCuanto(c.ultimo)}`;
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
  prospecto_perdido: (a, b) => (b.ultimo ?? "").localeCompare(a.ultimo ?? ""),         // el que se perdió más reciente: el más fácil de retomar
  primera_compra: (a, b) => (b.ultima_compra ?? "").localeCompare(a.ultima_compra ?? ""),
  recurrente: (a, b) => b.vendidos - a.vendidos || (b.comision_mxn_estimado ?? 0) - (a.comision_mxn_estimado ?? 0),
  inactivo: (a, b) => (b.comision_mxn_estimado ?? 0) - (a.comision_mxn_estimado ?? 0),    // los que más comisión dejaron: los que vale la pena recuperar
};

/** La línea que distingue a cada grupo, con sus cuentas; vacía si no hay de qué hablar. */
function lineas(etapa: Etapa, grupo: Cliente[]): string[] {
  if (grupo.length === 0) return [];
  const conComision = grupo.filter((c) => c.vendidos > 0 && c.comision_mxn_estimado !== null);   // sin tipo de cambio no se promedia: sería un número falso
  const comision = suma(conComision, (c) => c.comision_mxn_estimado);
  const faltan = suma(grupo, (c) => c.ventas_sin_comision);
  const aviso = faltan > 0 ? [`${faltan} ${faltan === 1 ? "venta sin comisión registrada" : "ventas sin comisión registrada"}`] : [];
  switch (etapa) {
    case "prospecto": {
      const enJuego = enJuegoDe(grupo);
      const repetidos = grupo.filter((c) => c.viajes > 1).length;
      return [
        ...(enJuego !== null && enJuego > 0 ? [`~${pesos(enJuego)} de comisión en juego`] : []),
        ...(repetidos > 0 ? [`${repetidos === 1 ? "1 ya cotizó" : `${repetidos} ya cotizaron`} más de una vez sin comprar`] : []),
      ];
    }
    case "prospecto_perdido":
      return [];   // sin cuentas propias: no hay comisión ni cotización abierta de qué hablar
    case "primera_compra":
      return [...(conComision.length > 0 ? [`Comisión promedio: ${pesos(comision / conComision.length)}`] : []), ...aviso];
    case "recurrente": {
      const compras = suma(grupo, (c) => c.vendidos);
      return [
        `${(compras / grupo.length).toFixed(1).replace(/\.0$/, "")} compras por cliente` + (conComision.length > 0 ? ` · ${pesos(comision / conComision.length)} de comisión cada uno` : ""),
        ...aviso,
      ];
    }
    case "inactivo":
      return [...(conComision.length > 0 ? [`Cada uno dejó ${pesos(comision / conComision.length)} de comisión`] : []), ...aviso];
  }
}

/** La comisión que traerían las cotizaciones abiertas de estos clientes, a la comisión promedio de la franquicia; null si el servidor no la pudo estimar (pocas ventas o sin tipo de cambio). */
function enJuegoDe(clientes: Cliente[]): number | null {
  const con = clientes.filter((c) => c.cotizaciones_abiertas > 0);
  if (con.length === 0) return 0;
  return con.some((c) => c.comision_abierta_mxn_estimada === null) ? null : suma(con, (c) => c.comision_abierta_mxn_estimada);
}

/** Las frases de arriba: lo que sale de juntar todos los clientes. */
function frases(clientes: Cliente[]): { texto: string; punto: string }[] {
  const out: { texto: string; punto: string }[] = [];
  const total = suma(clientes, (c) => c.comision_mxn_estimado);
  const recurrentes = clientes.filter((c) => c.etapa === "recurrente");
  if (recurrentes.length > 0 && total > 0) {
    const n = recurrentes.length;
    out.push({
      texto: `${n === 1 ? "Tu cliente recurrente es" : `Tus ${n} clientes recurrentes son`} el ${porciento(n, clientes.length)} % de tus clientes y ${n === 1 ? "trae" : "traen"} el ${porciento(suma(recurrentes, (c) => c.comision_mxn_estimado), total)} % de tu comisión.`,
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
    const enJuego = enJuegoDe(clientes);
    const tasa = clientes.find((c) => c.tasa_comision !== null)?.tasa_comision ?? null;
    const prospectos = clientes.filter((c) => c.etapa === "prospecto" && c.ultimo).sort((a, b) => (a.ultimo ?? "").localeCompare(b.ultimo ?? ""));
    out.push({
      texto:
        `Hay ${n} ${n === 1 ? "cotización abierta" : "cotizaciones abiertas"} esperando respuesta.` +
        (enJuego !== null && enJuego > 0 && tasa !== null ? ` Con tu comisión promedio de ${(tasa * 100).toFixed(1).replace(/\.0$/, "")} %, serían unos ${pesos(enJuego)} de comisión (estimado).` : "") +
        (prospectos.length > 0 ? ` La más vieja de un prospecto es de ${haceCuanto(prospectos[0].ultimo)}.` : ""),
      punto: ETAPAS.prospecto.punto,
    });
  }
  return out;
}

/** Una barra partida por etapa: se pone una sobre otra (clientes y comisión) para ver de un vistazo si el dinero está donde están los clientes. */
function Reparto({ titulo, partes }: { titulo: string; partes: { etapa: Etapa; valor: number; texto: string }[] }) {
  const total = partes.reduce((s, p) => s + p.valor, 0);
  if (total <= 0) return null;
  return (
    <div className="flex items-center gap-3">
      <span className="w-20 shrink-0 text-xs font-medium text-gray-500 dark:text-slate-500">{titulo}</span>
      <div className="flex h-6 flex-1 gap-0.5 overflow-hidden rounded-md">
        {partes.filter((p) => p.valor > 0).map((p) => {
          const pct = porciento(p.valor, total);
          return (
            <div
              key={p.etapa}
              title={`${ETAPAS[p.etapa].etiqueta}: ${p.texto} (${pct} %)`}
              className={`flex items-center justify-center text-[11px] font-semibold text-slate-900 ${ETAPAS[p.etapa].relleno}`}
              style={{ width: `${(p.valor / total) * 100}%`, minWidth: "4px" }}
            >
              {pct >= 12 ? `${pct} %` : ""}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export const frasesDeClientes = (clientes: Cliente[]) => frases(clientes);

/** El reparto de los clientes y de la comisión entre las etapas, con las frases que salen de juntarlos: lo que se mira de vez en cuando, no cada día (va en el desplegable de análisis). */
export function ResumenClientes({ clientes }: { clientes: Cliente[] }) {
  if (clientes.length === 0) return null;
  const resumen = frases(clientes);
  const porEtapa = ORDEN.map((etapa) => ({ etapa, grupo: clientes.filter((c) => c.etapa === etapa) }));
  return (
    <section>
      <div className="mb-4 space-y-2 rounded-xl border border-slate-200/80 bg-white p-4 dark:border-gray-800 dark:bg-gray-950">
        <Reparto
          titulo="Clientes"
          partes={porEtapa.map(({ etapa, grupo }) => ({ etapa, valor: grupo.length, texto: `${grupo.length} ${grupo.length === 1 ? "cliente" : "clientes"}` }))}
        />
        <Reparto
          titulo="Comisión"
          partes={porEtapa.map(({ etapa, grupo }) => ({ etapa, valor: suma(grupo, (c) => c.comision_mxn_estimado), texto: pesos(suma(grupo, (c) => c.comision_mxn_estimado)) }))}
        />
      </div>
      {resumen.length > 0 ? (
        <div className="mb-4 grid gap-3 lg:grid-cols-3">
          {resumen.map((f) => (
            <div
              key={f.texto}
              className="flex gap-3 rounded-xl border border-slate-200/80 bg-white px-4 py-3 text-sm leading-snug text-gray-700 shadow-card dark:border-gray-800 dark:bg-gray-900 dark:text-gray-300"
            >
              <span className={`mt-1.5 size-2 shrink-0 rounded-full ${f.punto}`} />
              <p>{f.texto}</p>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}

/** Las cuatro etapas. `compacto`: solo lo que se mira cada día (cuántos y una línea por etapa), sin el reparto, las frases, las barras ni la lista de nombres: los nombres están en Clientes. */
export function EtapasClientes({ clientes, sinEncabezado, compacto }: { clientes: Cliente[]; sinEncabezado?: boolean; compacto?: boolean }) {
  if (clientes.length === 0) return null;
  const totalComision = suma(clientes, (c) => c.comision_mxn_estimado);
  const resumen = frases(clientes);
  const porEtapa = ORDEN.map((etapa) => ({ etapa, grupo: clientes.filter((c) => c.etapa === etapa) }));
  return (
    <section>
      {sinEncabezado ? null : (
        <div className="mb-3 flex items-baseline justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Tus clientes</h2>
          <Link
            href="/dashboard/clientes"
            className="flex items-center gap-1 text-sm text-cyan-700 transition-opacity hover:opacity-70 dark:text-cyan-400"
          >
            Ver todos <RiArrowRightLine className="size-4" />
          </Link>
        </div>
      )}
      {compacto ? null : (
        <>
      <div className="mb-4 space-y-2 rounded-xl border border-gray-200 bg-white p-4 dark:border-gray-800 dark:bg-gray-950">
        <Reparto
          titulo="Clientes"
          partes={porEtapa.map(({ etapa, grupo }) => ({ etapa, valor: grupo.length, texto: `${grupo.length} ${grupo.length === 1 ? "cliente" : "clientes"}` }))}
        />
        <Reparto
          titulo="Comisión"
          partes={porEtapa.map(({ etapa, grupo }) => ({ etapa, valor: suma(grupo, (c) => c.comision_mxn_estimado), texto: pesos(suma(grupo, (c) => c.comision_mxn_estimado)) }))}
        />
      </div>
      {resumen.length > 0 ? (
        <div className="mb-4 grid gap-3 lg:grid-cols-3">
          {resumen.map((f) => (
            <div
              key={f.texto}
              className="flex gap-3 rounded-xl border border-slate-200/80 bg-white px-4 py-3 text-sm leading-snug text-gray-700 shadow-card dark:border-gray-800 dark:bg-gray-900 dark:text-gray-300"
            >
              <span className={`mt-1.5 size-2 shrink-0 rounded-full ${f.punto}`} />
              <p>{f.texto}</p>
            </div>
          ))}
        </div>
      ) : null}
        </>
      )}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {ORDEN.map((etapa) => {
          const info = ETAPAS[etapa];
          const grupo = clientes.filter((c) => c.etapa === etapa).sort(ORDENAR[etapa]);
          const comision = suma(grupo, (c) => c.comision_mxn_estimado);
          const parte = totalComision > 0 ? porciento(comision, totalComision) : null;
          return (
            <div
              key={etapa}
              className="flex flex-col rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-gray-800 dark:bg-gray-950"
            >
              <div className="flex items-center gap-2">
                <span className={`size-2.5 rounded-full ${info.punto}`} />
                <h3 className="text-sm font-medium text-gray-900 dark:text-gray-50">{info.etiqueta}</h3>
              </div>
              {compacto ? null : <p className="mt-0.5 text-xs text-slate-500">{info.regla}</p>}
              <p className={compacto ? "mt-3 text-2xl font-medium tabular-nums text-slate-950 dark:text-gray-50" : "mt-3 text-3xl font-semibold tabular-nums text-slate-950 dark:text-gray-50"}>
                {grupo.length}
                <span className="ml-1.5 text-sm font-normal text-slate-500">
                  {grupo.length === 1 ? "cliente" : "clientes"}
                </span>
                {clientes.length > 0 ? (
                  <span className="ml-2 text-sm font-normal text-slate-500">· {porciento(grupo.length, clientes.length)} %</span>
                ) : null}
              </p>
              {lineas(etapa, grupo).slice(0, compacto ? 1 : undefined).map((l) => (
                <p key={l} className="mt-1.5 text-sm text-gray-700 dark:text-gray-300">{l}</p>
              ))}
              {compacto ? null : parte !== null && comision > 0 ? (
                <div className="mt-2">
                  <div className="h-1.5 overflow-hidden rounded-full bg-gray-100 dark:bg-gray-800">
                    <div className={`h-full rounded-full ${info.punto}`} style={{ width: `${Math.max(parte, 3)}%` }} />
                  </div>
                  <p className="mt-1 text-xs text-gray-500">
                    {parte} % de tu comisión · {pesos(comision)}
                  </p>
                </div>
              ) : (
                <p className="mt-2 text-xs text-slate-500">
                  {etapa === "prospecto" ? "Aún no compran" : "Sin comisión registrada"}
                </p>
              )}
              {compacto ? null : (
                <>
                  <ul className="mt-3 flex-1 space-y-1.5 border-t border-gray-100 pt-3 dark:border-gray-800">
                    {grupo.length === 0 ? (
                      <li className="text-sm text-slate-500">Nadie por ahora</li>
                    ) : (
                      grupo.slice(0, MUESTRA).map((c) => (
                        <li key={c.id} className="flex items-baseline justify-between gap-2 text-sm">
                          <span className="flex min-w-0 items-center gap-1.5">
                            <span className="truncate text-slate-950 dark:text-gray-50">{c.nombre}</span>
                            <Puntos vendidos={c.vendidos} viajes={c.viajes} color={info.punto} />
                          </span>
                          <span className="shrink-0 text-xs text-slate-500">{detalle(c)}</span>
                        </li>
                      ))
                    )}
                  </ul>
                  {grupo.length > MUESTRA ? (
                    <p className="mt-2 text-xs text-slate-500">y {grupo.length - MUESTRA} más</p>
                  ) : null}
                </>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

/**
 * Los clientes por etapa en el Resumen, como lo presentan los paneles de CRM y de segmentos: una fila por etapa con su nombre, cuántos son, qué parte de la base es y una barra; nada de frases.
 * Cada fila lleva a Clientes ya filtrado por esa etapa, y la regla de la etapa se lee al pasar el cursor. Las filas son las de «Destinos con más ventas»: un círculo a la izquierda (aquí con la cifra), el nombre
 * y el dato a la derecha.
 */
export function EtapasEnLista({ clientes }: { clientes: Cliente[] }) {
  const total = clientes.length;
  const cuantos = (e: Etapa) => clientes.filter((c) => c.etapa === e).length;
  return (
    <ul className="grid gap-x-10 sm:grid-cols-2">
      {ORDEN.map((e) => {
        const info = ETAPAS[e];
        const n = cuantos(e);
        const parte = porciento(n, total);
        return (
          <li key={e} className="border-b border-slate-100 last:border-0 sm:[&:nth-last-child(2):nth-child(odd)]:border-0">
            <Link href={`/dashboard/clientes?etapa=${e}`} title={info.regla} className="-mx-2 flex items-center gap-3 rounded-md px-2 py-3 transition hover:bg-slate-50">
              <span className={`flex size-9 shrink-0 items-center justify-center rounded-full font-mono text-xs font-bold tabular-nums ${info.color}`}>{n}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-xs font-medium text-slate-950">{info.etiqueta}</span>
                <span className="mt-1.5 block h-1 overflow-hidden rounded-full bg-slate-100">
                  <span className={`block h-full rounded-full ${info.punto}`} style={{ width: `${n > 0 ? Math.max(parte, 4) : 0}%` }} />
                </span>
              </span>
              <span className="shrink-0 text-xs tabular-nums text-slate-500">{parte} %</span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
