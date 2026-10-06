"use client";

/**
 * Las piezas que comparten las pantallas del panel.
 *
 * Existe porque son cinco tablas con el mismo encabezado, las mismas
 * tarjetas de número y el mismo formato de dinero. Copiarlas cinco veces es
 * cómo terminan cuatro pantallas con un estilo y la quinta con otro.
 */

import { cn } from "@/lib/utils";

const MESES = ["", "ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

/** Día y mes, sin año: en una agencia todo pasa este año o el siguiente. */
export function fecha(d: string | null) {
  if (!d) return "";
  const [y, m, dia] = d.slice(0, 10).split("-").map(Number);
  if (!y || !m || !dia) return d;
  return `${dia} ${MESES[m]}`;
}

/** "2026-09" → "sep 2026". */
export function mes(ym: string) {
  if (!ym) return "";
  const [y, m] = ym.split("-").map(Number);
  return m ? `${MESES[m]} ${y}` : ym;
}

/**
 * Sin decimales: los precios de un paquete son miles de pesos y los
 * centavos solo hacen la columna más difícil de leer de un vistazo.
 */
export function dinero(
  n: number | null | undefined,
  moneda = "MXN",
  conMoneda = false
) {
  if (n === null || n === undefined) return "—";
  const v = Math.round(n).toLocaleString("es-MX");
  // Los pesos van sin sufijo salvo que se pida (un total junto a dólares);
  // cualquier otra moneda dice siempre cuál es.
  return moneda === "MXN" && !conMoneda ? `$${v}` : `$${v} ${moneda}`;
}

export interface Monto {
  moneda: string;
  total: number;
}

/**
 * Nunca se suma entre monedas: un total es una lista con un monto por moneda
 * (pesos primero). Sin filas, un solo cero en pesos.
 */
export function sumarPorMoneda<T>(
  filas: T[],
  monto: (f: T) => number | null | undefined,
  moneda: (f: T) => string
): Monto[] {
  const por = new Map<string, number>();
  for (const f of filas) {
    const n = monto(f);
    if (!n) continue;
    por.set(moneda(f), (por.get(moneda(f)) ?? 0) + n);
  }
  return ordenar(por);
}

/** El objeto `{ USD: 15988 }` que manda la API, como lista de montos. */
export function montosDe(porMoneda: Record<string, number> | null | undefined): Monto[] {
  return ordenar(new Map(Object.entries(porMoneda ?? {}).filter(([, n]) => n)));
}

function ordenar(por: Map<string, number>): Monto[] {
  const lista = [...por.entries()].map(([moneda, total]) => ({ moneda, total }));
  return lista.length
    ? lista.sort((a, b) => (a.moneda === "MXN" ? -1 : b.moneda === "MXN" ? 1 : a.moneda.localeCompare(b.moneda)))
    : [{ moneda: "MXN", total: 0 }];
}

/**
 * Por ahora solo pesos (Edgar, 2026-10-06: «quitar los dólares, es mucho lío»):
 * sin equivalentes «est.», sin total estimado en pesos y, por eso, sin el botón
 * MXN/USD de las tarjetas. Regresarlos es poner esto en `false`.
 */
export const SOLO_PESOS = true;

/**
 * Lo que valdría en pesos, ESTIMADO con el tipo de cambio de referencia del
 * Banco Central Europeo del día de la venta (no el del mayorista, que no se
 * registra, ni el de hoy). Solo con una tasa y solo si la moneda no es pesos;
 * siempre termina en «est.».
 */
export function equivalente(
  n: number | null | undefined,
  moneda: string | undefined,
  tc: number | null | undefined
): string | null {
  if (SOLO_PESOS) return null;
  if (n === null || n === undefined || !tc || !moneda || moneda === "MXN") return null;
  return `${dinero(n * tc, "MXN", true)} est.`;
}

/**
 * El precio de una venta en pesos, contando los pesos que de verdad se pagaron:
 * esa parte es exacta ("pagados") y solo lo que falta por pagar se estima
 * ("est."). Sin pesos pagados es el estimado de siempre.
 */
export function equivalentePrecio(
  precio: number | null | undefined,
  moneda: string | undefined,
  tc: number | null | undefined,
  pesosPagados = 0,
  cubierto = 0
): string | null {
  if (SOLO_PESOS) return null;
  if (precio === null || precio === undefined || !moneda || moneda === "MXN") return null;
  const resto = Math.max(precio - cubierto, 0);
  if (resto > 0 && !tc) {
    return pesosPagados > 0 ? `${dinero(pesosPagados, "MXN", true)} pagados` : null;
  }
  const total = pesosPagados + resto * (tc ?? 0);
  return `${dinero(total, "MXN", true)}${resto > 0 ? " est." : " pagados"}`;
}

/** El equivalente como renglón chico bajo el monto (nada si no hay tasa). */
export function Equivalente({
  monto,
  moneda,
  tc,
  pesosPagados,
  cubierto,
  hoy,
}: {
  monto: number | null | undefined;
  moneda: string | undefined;
  tc: number | null | undefined;
  // Lo que falta por pagar se estima con la tasa de HOY (así se pagaría), no con
  // la del día de la venta; el texto al pasar el cursor lo dice.
  hoy?: boolean;
  // Solo para el precio de una venta: los pesos que de verdad se pagaron y lo
  // que esos pagos cubrieron en la moneda de la venta.
  pesosPagados?: number;
  cubierto?: number;
}) {
  const texto =
    pesosPagados !== undefined
      ? equivalentePrecio(monto, moneda, tc, pesosPagados, cubierto)
      : equivalente(monto, moneda, tc);
  return texto ? (
    <span
      className="block text-xs text-gray-400"
      title={hoy ? "Con la tasa de referencia de hoy (así se pagaría ahora)" : undefined}
    >
      {texto}
    </span>
  ) : null;
}

/**
 * Las líneas de una tarjeta de total: un renglón por moneda y, si hay otra
 * moneda además de pesos y el servidor pudo estimar TODO el total, el total
 * estimado en pesos. Un total que no se puede estimar entero no se estima.
 */
export function lineasConEstimado(
  montos: Monto[],
  estimado: number | null | undefined,
  exacto?: number | null
): string[] {
  const lineas = lineasDeDinero(montos);
  const hayOtra = montos.some((m) => m.moneda !== "MXN" && m.total);
  if (SOLO_PESOS || !hayOtra || estimado === null || estimado === undefined) return lineas;
  // Todo pagado en pesos: la cifra es exacta, no estimada.
  const todoExacto = exacto !== null && exacto !== undefined && estimado - exacto < 1;
  return [...lineas, `${dinero(estimado, "MXN", true)}${todoExacto ? " pagados" : " est."}`];
}

/**
 * De qué se compone un total estimado en pesos: lo que ya estaba en pesos
 * (exacto) y lo que se convirtió de otras monedas (estimado). Se ve al pasar el
 * cursor sobre el total, para saber cuánto de la cifra es seguro.
 */
export function desgloseDe(
  montos: Monto[],
  estimado: number | null | undefined,
  exacto?: number | null
): string | undefined {
  const otras = montos.filter((m) => m.moneda !== "MXN" && m.total);
  if (estimado === null || estimado === undefined || !otras.length) return undefined;
  // Lo exacto: lo que ya estaba en pesos y, si el servidor lo dice, los pesos
  // que de verdad se pagaron de ventas en otra moneda.
  const exactos = exacto ?? montos.find((m) => m.moneda === "MXN")?.total ?? 0;
  const resto = estimado - exactos;
  const partes = [];
  if (exactos) partes.push(`${dinero(exactos, "MXN", true)} exactos`);
  if (resto >= 1) {
    partes.push(
      `${dinero(resto, "MXN", true)} estimados${
        exacto ? "" : ` de ${otras.map((m) => dinero(m.total, m.moneda, true)).join(" + ")}`
      }`
    );
  }
  return partes.join(" + ");
}

/** Las props de una tarjeta de total: los renglones, y el desglose si hay estimado. */
export function conEstimado(
  montos: Monto[],
  estimado: number | null | undefined,
  exacto?: number | null
) {
  return {
    valor: lineasConEstimado(montos, estimado, exacto),
    desglose: desgloseDe(montos, estimado, exacto),
  };
}

/** La suma de un estimado por fila; sin estimado si falta en alguna. */
export function sumarEstimado<T>(filas: T[], valor: (f: T) => number | null | undefined): number | null {
  let total = 0;
  for (const f of filas) {
    const n = valor(f);
    if (n === null || n === undefined) return null;
    total += n;
  }
  return total;
}

/** Un renglón por moneda: `$15,988 USD`, `$20,500 MXN`. */
export function lineasDeDinero(montos: Monto[]): string[] {
  return montos.map((m) => dinero(m.total, m.moneda, true));
}

export function Encabezado({ titulo, detalle }: { titulo: string; detalle: string }) {
  return (
    <div className="sticky top-14 z-30 border-b border-[#eee] bg-white px-4 py-5 md:top-0 md:px-8 md:py-6">
      <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">{titulo}</h1>
      <p className="mt-0.5 text-[14px] text-[#888]">{detalle}</p>
    </div>
  );
}

export function Th({ children, oculta }: { children: React.ReactNode; oculta?: boolean }) {
  return (
    <th
      scope="col"
      className={cn(
        "px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]",
        oculta && "hidden md:table-cell"
      )}
    >
      {children}
    </th>
  );
}

export function Tarjeta({
  etiqueta,
  valor,
  pie,
}: {
  etiqueta: string;
  valor: string | string[];
  pie?: string;
}) {
  const lineas = Array.isArray(valor) ? valor : [valor];
  return (
    <div
      className="rounded-lg border border-[#e5e7eb] bg-white px-4 py-3"
      style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
    >
      <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">
        {etiqueta}
      </p>
      {lineas.map((l) => (
        <p
          key={l}
          className={`mt-1 font-bold tabular-nums tracking-[-0.02em] text-[#0a0a0a] ${
            lineas.length > 1 ? "text-[16px]" : "text-[20px]"
          }`}
        >
          {l}
        </p>
      ))}
      {pie ? <p className="mt-0.5 text-[12px] text-[#aaa]">{pie}</p> : null}
    </div>
  );
}

/** La caja blanca con borde que envuelve cada tabla. */
export function Caja({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="overflow-hidden rounded-lg border border-[#e5e7eb] bg-white"
      style={{
        boxShadow: "0 2px 8px rgba(0,0,0,0.03), inset 0 1px 0 rgba(255,255,255,0.5)",
      }}
    >
      {children}
    </div>
  );
}

export function Vacio({ texto, pie }: { texto: string; pie?: string }) {
  return (
    <div className="py-16 text-center">
      <p className="text-[14px] text-[#999]">{texto}</p>
      {pie ? <p className="mt-1 text-[13px] text-[#bbb]">{pie}</p> : null}
    </div>
  );
}

/**
 * Cuántos días faltan, dicho como lo diría una persona.
 *
 * "en 3 días" y no "2026-11-15": la fecha exacta obliga a restar mentalmente
 * y lo que importa es la urgencia, no el día.
 */
export function cuando(iso: string | null) {
  if (!iso) return { texto: "", urgente: false, vencido: false };
  const hoy = new Date();
  hoy.setHours(0, 0, 0, 0);
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  const dia = new Date(y, (m || 1) - 1, d || 1);
  const dias = Math.round((dia.getTime() - hoy.getTime()) / 86400000);
  if (dias < 0) return { texto: `venció hace ${-dias} d`, urgente: true, vencido: true };
  if (dias === 0) return { texto: "hoy", urgente: true, vencido: false };
  if (dias === 1) return { texto: "mañana", urgente: true, vencido: false };
  return { texto: `en ${dias} d`, urgente: dias <= 7, vencido: false };
}


/** Las etiquetas de estatus, con los mismos colores que las barras. */
export const COLOR_ESTATUS: Record<string, string> = {
  vendida: "bg-emerald-500/10 text-emerald-700",
  cotizada: "bg-amber-400/15 text-amber-700",
  perdida: "bg-rose-400/15 text-rose-600",
  cancelada: "bg-rose-400/15 text-rose-600",
};
