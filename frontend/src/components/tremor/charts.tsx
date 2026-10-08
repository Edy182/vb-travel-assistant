"use client";

/**
 * Las gráficas del panel, en el lenguaje de Tremor (las mismas piezas que ofrece:
 * AreaChart, SparkChart, BarList y CategoryBar) sobre `recharts`.
 *
 * Son cuatro piezas chicas y no la librería entera a propósito: `@tremor/react`
 * trae su propio Tailwind v3 y este panel usa el v4; las que importan aquí son
 * unas cien líneas cada una y heredan el color de la marca (rosa) y los grises
 * de los demás componentes, no los suyos.
 *
 * Reglas que se repiten en todas: nunca se inventan datos (si no hay para
 * dibujar, `SinDatos` lo dice), el color rosa es lo principal y el gris lo demás,
 * y los números salen con el mismo formato de dinero del resto del panel.
 */

import { useId } from "react";
import { Area, AreaChart as GraficaArea, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { SinDatos } from "@/components/tremor/shell";
import { cx } from "@/lib/tremor";

export const COLORES = { principal: "#e11d48", secundario: "#94a3b8", bueno: "#10b981" } as const;

type Punto = Record<string, string | number | null>;

/** Una o dos series en el tiempo, con relleno suave. Sin ejes pesados: la cuadrícula es solo horizontal. */
export function AreaChart({
  data,
  indice,
  series,
  formato,
  alto = 240,
}: {
  data: Punto[];
  indice: string;
  series: { clave: string; nombre: string; color?: string }[];
  formato: (n: number) => string;
  alto?: number;
}) {
  const id = useId().replace(/:/g, "");
  return (
    <div style={{ height: alto }} className="w-full">
      <ResponsiveContainer width="100%" height="100%">
        <GraficaArea data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <defs>
            {series.map((s, i) => (
              <linearGradient key={s.clave} id={`${id}-${s.clave}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={s.color ?? (i === 0 ? COLORES.principal : COLORES.secundario)} stopOpacity={0.28} />
                <stop offset="100%" stopColor={s.color ?? (i === 0 ? COLORES.principal : COLORES.secundario)} stopOpacity={0} />
              </linearGradient>
            ))}
          </defs>
          <CartesianGrid vertical={false} stroke="currentColor" className="text-gray-200 dark:text-gray-800" />
          <XAxis dataKey={indice} tickLine={false} axisLine={false} tick={{ fontSize: 12, fill: "#6b7280" }} padding={{ left: 8, right: 8 }} />
          <YAxis tickLine={false} axisLine={false} tick={{ fontSize: 12, fill: "#6b7280" }} width={56} tickFormatter={(n: number) => (n >= 1000 ? `${Math.round(n / 1000)} mil` : String(n))} />
          <Tooltip
            cursor={{ stroke: "#d1d5db", strokeDasharray: "4 4" }}
            content={({ active, payload, label }) =>
              active && payload?.length ? (
                <div className="rounded-md border border-gray-200 bg-white px-3 py-2 text-sm shadow-md dark:border-gray-800 dark:bg-gray-950">
                  <p className="font-medium text-gray-900 dark:text-gray-50">{label}</p>
                  {payload.map((p) => (
                    <p key={String(p.dataKey)} className="mt-1 flex items-center gap-2 tabular-nums text-gray-700 dark:text-gray-300">
                      <span className="inline-block size-2 rounded-full" style={{ background: p.color }} />
                      {series.find((s) => s.clave === p.dataKey)?.nombre}: {formato(Number(p.value ?? 0))}
                    </p>
                  ))}
                </div>
              ) : null
            }
          />
          {series.map((s, i) => (
            <Area
              key={s.clave}
              type="monotone"
              dataKey={s.clave}
              stroke={s.color ?? (i === 0 ? COLORES.principal : COLORES.secundario)}
              strokeWidth={2}
              fill={`url(#${id}-${s.clave})`}
              dot={false}
              activeDot={{ r: 4 }}
              isAnimationActive
              animationDuration={600}
            />
          ))}
        </GraficaArea>
      </ResponsiveContainer>
    </div>
  );
}

/** La miniatura de una tarjeta: una línea con relleno, sin ejes ni texto. Con menos de dos puntos no dibuja nada. */
export function Spark({ serie, className }: { serie: number[]; className?: string }) {
  const id = useId().replace(/:/g, "");
  if (serie.length < 2) return null;
  const data = serie.map((v, i) => ({ i, v }));
  return (
    <div className={cx("h-10 w-24", className)} aria-hidden>
      <ResponsiveContainer width="100%" height="100%">
        <GraficaArea data={data} margin={{ top: 4, right: 0, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={COLORES.principal} stopOpacity={0.3} />
              <stop offset="100%" stopColor={COLORES.principal} stopOpacity={0} />
            </linearGradient>
          </defs>
          <YAxis hide domain={["dataMin", "dataMax"]} />
          <Area type="monotone" dataKey="v" stroke={COLORES.principal} strokeWidth={1.75} fill={`url(#${id})`} dot={false} isAnimationActive={false} />
        </GraficaArea>
      </ResponsiveContainer>
    </div>
  );
}

/** Un ranking: la barra más larga es la mayor y las demás se miden contra ella. */
export function BarList({
  items,
  formato,
  className,
}: {
  items: { nombre: string; valor: number; nota?: string }[];
  formato: (n: number) => string;
  className?: string;
}) {
  const mayor = Math.max(...items.map((i) => i.valor), 1);
  return (
    <ul className={cx("space-y-2", className)}>
      {items.map((item) => (
        <li key={item.nombre} className="flex items-center justify-between gap-4">
          <div className="relative flex min-w-0 flex-1 items-center">
            <div className="absolute inset-y-0 left-0 rounded bg-rose-100 dark:bg-rose-500/20" style={{ width: `${Math.max((item.valor / mayor) * 100, 2)}%` }} />
            <span className="relative truncate px-2 py-1.5 text-sm text-gray-900 dark:text-gray-50">{item.nombre}</span>
          </div>
          <span className="shrink-0 text-sm tabular-nums text-gray-900 dark:text-gray-50">
            {formato(item.valor)}
            {item.nota && <span className="ml-1 text-gray-500">{item.nota}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Una barra partida en tramos, y debajo cuánto es cada uno. Los tramos en cero no se dibujan. `formato` da el texto de cada valor (por omisión, el número). */
export function CategoryBar({
  tramos,
  formato = String,
  vacio = "Aún no hay operaciones cerradas para comparar.",
}: {
  tramos: { etiqueta: string; valor: number; color: string }[];
  formato?: (n: number) => string;
  vacio?: string;
}) {
  const total = tramos.reduce((s, t) => s + t.valor, 0);
  if (!total) return <SinDatos texto={vacio} className="py-6" />;
  return (
    <div>
      <div className="flex h-2.5 w-full gap-0.5 overflow-hidden rounded-full" role="img" aria-label={tramos.map((t) => `${t.etiqueta}: ${formato(t.valor)}`).join(", ")}>
        {tramos.filter((t) => t.valor > 0).map((t) => (
          <div key={t.etiqueta} className={cx("h-full transition-all", t.color)} style={{ width: `${(t.valor / total) * 100}%` }} />
        ))}
      </div>
      <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm">
        {tramos.map((t) => (
          <div key={t.etiqueta} className="flex items-center gap-2">
            <span className={cx("inline-block size-2 rounded-full", t.color)} />
            <dt className="text-gray-600 dark:text-gray-400">{t.etiqueta}</dt>
            <dd className="font-medium tabular-nums text-gray-900 dark:text-gray-50">{formato(t.valor)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** Un embudo: cada paso es una barra centrada, más angosta que la anterior, y dice qué parte del paso previo llegó hasta ahí. Sin datos en el primer paso no dibuja nada. */
export function Embudo({ pasos }: { pasos: { etiqueta: string; valor: number }[] }) {
  const primero = pasos[0]?.valor ?? 0;
  if (!primero) return <SinDatos texto="Aún no hay cotizaciones para medir." className="py-8" />;
  return (
    <ol className="space-y-2">
      {pasos.map((p, i) => {
        const ancho = Math.max((p.valor / primero) * 100, 6);
        const previo = i > 0 ? pasos[i - 1].valor : 0;
        return (
          <li key={p.etiqueta}>
            <div className="mb-1 flex items-baseline justify-between text-sm">
              <span className="text-gray-600 dark:text-gray-400">{p.etiqueta}</span>
              <span className="tabular-nums text-gray-900 dark:text-gray-50">
                {p.valor}
                {i > 0 && previo > 0 && <span className="ml-1.5 text-gray-500">{Math.round((p.valor / previo) * 100)}%</span>}
              </span>
            </div>
            <div className="flex justify-center">
              <div className="h-7 rounded-md bg-rose-500 transition-all" style={{ width: `${ancho}%`, opacity: 1 - i * 0.28 }} />
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** Los viajes que salen, uno por renglón, sobre un eje de semanas que se ajusta al más lejano. `dias` es cuántos faltan (0 = hoy); `nota` va junto a la fecha (la comisión, por ejemplo). */
export function LineaDeSalidas({ salidas }: { salidas: { id: number; nombre: string; destino: string; dias: number; fecha: string; nota?: string }[] }) {
  const lejano = Math.max(...salidas.map((s) => s.dias), 0);
  const paso = Math.max(7, Math.ceil(lejano / 4 / 7) * 7);
  const rango = paso * 4;
  const marcas = [0, 1, 2, 3, 4].map((i) => i * paso);
  const hoy = new Date();
  const etiqueta = (d: number) => {
    if (d === 0) return "hoy";
    const f = new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate() + d);
    return f.toLocaleDateString("es-MX", { day: "numeric", month: "short" }).replace(".", "");
  };
  return (
    <div className="text-sm">
      <div className="grid grid-cols-[9rem_1fr] gap-x-3 sm:grid-cols-[15rem_1fr]">
        <div />
        <div className="relative h-5 text-xs text-gray-400">
          {marcas.map((d, i) => (
            <span key={d} className={cx("absolute whitespace-nowrap", i === 0 ? "" : i === 4 ? "-translate-x-full" : "-translate-x-1/2")} style={{ left: `${(d / rango) * 100}%` }}>{etiqueta(d)}</span>
          ))}
        </div>
        {salidas.map((s) => {
          const x = Math.min(Math.max((s.dias / rango) * 100, 0), 100);
          return (
            <div key={s.id} className="contents">
              <div className="py-2 leading-tight text-gray-900 dark:text-gray-50">
                <span className="block truncate text-xs sm:text-sm">{s.nombre}</span>
                <span className="block truncate text-xs text-gray-500">{s.destino}</span>
              </div>
              <div className="relative border-t border-gray-100 dark:border-gray-800">
                {marcas.map((d) => (
                  <span key={d} className="absolute inset-y-0 border-l border-gray-100 dark:border-gray-800" style={{ left: `${(d / rango) * 100}%` }} />
                ))}
                <span className="absolute top-1/2 size-3 -translate-x-1/2 -translate-y-1/2 rounded-full bg-rose-500 ring-4 ring-rose-100 dark:ring-rose-500/20" style={{ left: `${x}%` }} />
                <span className={cx("absolute top-1/2 -translate-y-1/2 whitespace-nowrap text-xs text-gray-500", x > 60 ? "-translate-x-full pr-4" : "pl-4")} style={{ left: `${x}%` }}>
                  {s.fecha}
                  {s.nota && <span className="ml-1.5 tabular-nums text-gray-900 dark:text-gray-50">{s.nota}</span>}
                </span>
                <span className="invisible block py-4">.</span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
