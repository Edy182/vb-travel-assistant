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
export function dinero(n: number | null | undefined, moneda = "MXN") {
  if (n === null || n === undefined) return "—";
  const v = Math.round(n).toLocaleString("es-MX");
  return moneda === "USD" ? `$${v} USD` : `$${v}`;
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
  valor: string;
  pie?: string;
}) {
  return (
    <div
      className="rounded-lg border border-[#e5e7eb] bg-white px-4 py-3"
      style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
    >
      <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">
        {etiqueta}
      </p>
      <p className="mt-1 text-[20px] font-bold tabular-nums tracking-[-0.02em] text-[#0a0a0a]">
        {valor}
      </p>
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
  cancelada: "bg-rose-400/15 text-rose-600",
};
