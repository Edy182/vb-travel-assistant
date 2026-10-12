"use client";

/**
 * La franja de arriba del Resumen: la foto del día, el saludo y el número del periodo, grande.
 *
 * Se carga con `ssr: false` (como las gráficas) a propósito: el saludo y la foto dependen de la fecha y la hora de quien mira, y el servidor
 * tiene otra (UTC). Renderizarla en el servidor daría una pantalla que cambia al hidratarse.
 *
 * El número viene ya armado por la pantalla (un renglón por moneda, nunca sumadas): aquí solo se muestra. El primer renglón va grande;
 * si la franquicia vendió en otra moneda, esos renglones van debajo, más chicos.
 */

import Image from "next/image";
import { RiArrowRightDownLine, RiArrowRightUpLine } from "@remixicon/react";
import { atmosferaDe, saludoDe } from "@/lib/atmosferas";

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
  const atmosfera = atmosferaDe(hoy);
  const primero = nombre.trim().split(/\s+/)[0];
  const redondo = cambio ? Math.round(cambio.pct) : 0;
  const Flecha = redondo < 0 ? RiArrowRightDownLine : RiArrowRightUpLine;

  return (
    <header className="relative h-[340px] w-full overflow-hidden sm:h-[400px]" style={{ background: atmosfera.respaldo }}>
      <Image src={atmosfera.imagen} alt="" fill sizes="100vw" loading="eager" className="object-cover" />
      <div className="absolute inset-0 bg-gradient-to-b from-black/35 via-black/25 to-black/50" />
      <div className="relative mx-auto flex h-full max-w-7xl flex-col items-center justify-center px-4 text-center sm:px-6">
        <p className="text-xs font-medium uppercase tracking-[0.25em] text-white/80">
          {[franquicia, periodo].filter(Boolean).join(" · ")}
        </p>
        <h1 className="mt-3 text-2xl font-light text-white sm:text-3xl" style={{ textShadow: "0 1px 12px rgba(0,0,0,0.35)" }}>
          {primero ? `${saludoDe(hoy)}, ${primero}` : saludoDe(hoy)}
        </h1>
        <p className="mt-6 text-xs font-medium uppercase tracking-[0.25em] text-white/80">Ventas · {periodo}</p>
        {cargando ? (
          <div className="mt-2 h-14 w-64 animate-pulse rounded-md bg-white/20 sm:h-16" />
        ) : lineas.length ? (
          <div className="mt-2 flex flex-col items-center">
            {lineas.map((linea, i) => (
              <p
                key={linea}
                className={`font-semibold tabular-nums tracking-tight text-white ${i === 0 ? "text-5xl sm:text-7xl" : "mt-1 text-2xl sm:text-3xl"}`}
                style={{ textShadow: "0 2px 24px rgba(0,0,0,0.45)" }}
              >
                {linea}
              </p>
            ))}
          </div>
        ) : (
          <p className="mt-2 text-5xl font-semibold text-white sm:text-7xl" style={{ textShadow: "0 2px 24px rgba(0,0,0,0.45)" }}>
            —
          </p>
        )}
        {!cargando && cambio ? (
          <span className="mt-5 inline-flex items-center gap-1.5 rounded-full bg-white/15 px-4 py-1.5 text-sm font-medium text-white backdrop-blur-md">
            <Flecha className="size-4" aria-hidden="true" />
            {redondo > 0 ? "+" : ""}
            {redondo}% · {cambio.contra.charAt(0).toLowerCase() + cambio.contra.slice(1)}
          </span>
        ) : null}
        {!cargando && !lineas.length ? <p className="mt-5 text-sm text-white/80">Todavía no hay ventas en este periodo.</p> : null}
      </div>
    </header>
  );
}
