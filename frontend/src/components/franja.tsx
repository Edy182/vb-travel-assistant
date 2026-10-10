"use client";

/**
 * La franja de arriba del Resumen: el saludo y el número del periodo, grande, sobre la foto que cubre toda la pantalla (`foto-de-fondo.tsx`).
 *
 * Se carga con `ssr: false` (como las gráficas) a propósito: el saludo depende de la hora de quien mira, y el servidor tiene otra (UTC).
 * Renderizarla en el servidor daría una pantalla que cambia al hidratarse.
 *
 * El número viene ya armado por la pantalla (un renglón por moneda, nunca sumadas): aquí solo se muestra. El primer renglón va grande;
 * si la franquicia vendió en otra moneda, esos renglones van debajo, más chicos.
 */

import { RiArrowRightDownLine, RiArrowRightUpLine } from "@remixicon/react";
import { saludoDe } from "@/lib/atmosferas";

export default function Franja({
  nombre,
  franquicia,
  periodo,
  lineas,
  cambio,
  cargando,
}: {
  nombre: string;                                  // quien entró; vacío si entró con la puerta de la franquicia
  franquicia: string;
  periodo: string;                                 // «octubre», «2026»…
  lineas: string[];                                // `$284,500 MXN`, un renglón por moneda
  cambio?: { pct: number; contra: string };
  cargando: boolean;
}) {
  const hoy = new Date();
  const primero = nombre.trim().split(/\s+/)[0];
  const redondo = cambio ? Math.round(cambio.pct) : 0;
  const Flecha = redondo < 0 ? RiArrowRightDownLine : RiArrowRightUpLine;

  return (
    <header className="relative h-[260px] w-full sm:h-[320px]">
      <div className="mx-auto flex h-full max-w-7xl flex-col items-center justify-center px-4 text-center sm:px-6">
        <p className="text-xs font-medium uppercase tracking-[0.25em] text-gray-700 dark:text-white/80">
          {[franquicia, periodo].filter(Boolean).join(" · ")}
        </p>
        <h1 className="mt-3 text-2xl font-light text-gray-900 sm:text-3xl dark:text-white dark:[text-shadow:0_1px_12px_rgba(0,0,0,0.35)]">
          {primero ? `${saludoDe(hoy)}, ${primero}` : saludoDe(hoy)}
        </h1>
        <p className="mt-6 text-xs font-medium uppercase tracking-[0.25em] text-gray-700 dark:text-white/80">Ventas · {periodo}</p>
        {cargando ? (
          <div className="mt-2 h-14 w-64 animate-pulse rounded-md bg-black/10 sm:h-16 dark:bg-white/20" />
        ) : lineas.length ? (
          <div className="mt-2 flex flex-col items-center">
            {lineas.map((linea, i) => (
              <p
                key={linea}
                className={`font-semibold tabular-nums tracking-tight text-gray-900 dark:text-white dark:[text-shadow:0_2px_24px_rgba(0,0,0,0.45)] ${i === 0 ? "text-5xl sm:text-7xl" : "mt-1 text-2xl sm:text-3xl"}`}
              >
                {linea}
              </p>
            ))}
          </div>
        ) : (
          <p className="mt-2 text-5xl font-semibold text-gray-900 sm:text-7xl dark:text-white dark:[text-shadow:0_2px_24px_rgba(0,0,0,0.45)]">
            —
          </p>
        )}
        {!cargando && cambio ? (
          <span className="cristal mt-5 inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-sm font-medium text-gray-900 dark:text-white">
            <Flecha className="size-4" aria-hidden="true" />
            {redondo > 0 ? "+" : ""}
            {redondo}% · {cambio.contra.charAt(0).toLowerCase() + cambio.contra.slice(1)}
          </span>
        ) : null}
        {!cargando && !lineas.length ? <p className="mt-5 text-sm text-gray-700 dark:text-white/80">Todavía no hay ventas en este periodo.</p> : null}
      </div>
    </header>
  );
}
