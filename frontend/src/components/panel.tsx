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

/**
 * Una barra de proporción: cuánto de cada cosa, en una línea.
 *
 * Reemplazó a una gráfica de barras apiladas que con un solo mes de datos
 * era un rectángulo de colores sin información. Ésta funciona igual con un
 * mes que con doce, cabe dentro de un renglón de tabla y no necesita
 * librería — una gráfica que solo se ve bien cuando hay muchos datos es una
 * gráfica que no sirve el primer año, que es justo cuando más se mira.
 */
export function Proporcion({
  partes,
}: {
  partes: { valor: number; color: string; nombre: string }[];
}) {
  const total = partes.reduce((s, p) => s + p.valor, 0);
  if (!total) return null;
  return (
    <div
      className="flex h-2 w-full overflow-hidden rounded-full bg-[#f0f0f0]"
      role="img"
      aria-label={partes.map((p) => `${p.nombre}: ${p.valor}`).join(", ")}
    >
      {partes.map((p) =>
        p.valor > 0 ? (
          <div
            key={p.nombre}
            style={{ width: `${(p.valor / total) * 100}%`, background: p.color }}
            title={`${p.nombre}: ${p.valor}`}
          />
        ) : null
      )}
    </div>
  );
}

// La paleta del panel, en un solo lugar y con una regla detrás: el color
// solo se gasta en lo que hay que mirar.
//
// Vendida es lo único en verde, porque es lo único que celebras. Abierta va
// en gris azulado y no en ámbar: "todavía no cierra" no es una advertencia,
// y pintarla de ámbar le gritaba al ojo algo que no está pasando. Cancelada
// en rosa apagado — ya pasó, no hay nada que hacer, no tiene por qué ser lo
// más brillante de la pantalla.
export const COLOR_BARRA = {
  vendidas: "#10b981",
  cotizadas: "#cbd5e1",
  canceladas: "#fb7185",
};

/** Las etiquetas de estatus, con los mismos colores que las barras. */
export const COLOR_ESTATUS: Record<string, string> = {
  vendida: "bg-emerald-500/10 text-emerald-700",
  cotizada: "bg-slate-400/15 text-slate-600",
  cancelada: "bg-rose-400/15 text-rose-600",
};
