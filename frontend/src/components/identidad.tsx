"use client";

/**
 * Las dos marcas pequeñas que acompañan un nombre en las tablas: las iniciales del cliente en un círculo y el país del destino en una etiqueta.
 * Sirven para encontrar un renglón de un vistazo en una tabla larga; no llevan datos nuevos.
 */

import { paisDe } from "@/lib/destinos";
import { cx } from "@/lib/tremor";

// Una escala corta y sobria (azules y grises): el color sale del nombre, para que un mismo cliente sea siempre del mismo color.
const TONOS = [
  "bg-blue-100 text-blue-700 dark:bg-blue-500/15 dark:text-blue-300",
  "bg-sky-100 text-sky-700 dark:bg-sky-500/15 dark:text-sky-300",
  "bg-indigo-100 text-indigo-700 dark:bg-indigo-500/15 dark:text-indigo-300",
  "bg-slate-200 text-slate-700 dark:bg-slate-500/20 dark:text-slate-300",
  "bg-teal-100 text-teal-700 dark:bg-teal-500/15 dark:text-teal-300",
];

function iniciales(nombre: string) {
  const palabras = nombre.trim().split(/\s+/).filter(Boolean);
  if (palabras.length === 0) return "?";
  if (palabras.length === 1) return palabras[0].slice(0, 2).toUpperCase();
  return (palabras[0][0] + palabras[1][0]).toUpperCase();
}

function tonoDe(nombre: string) {
  let h = 0;
  for (const c of nombre) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return TONOS[h % TONOS.length];
}

export function Avatar({ nombre, className }: { nombre: string; className?: string }) {
  return (
    <span
      aria-hidden
      className={cx("inline-flex size-7 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold", tonoDe(nombre), className)}
    >
      {iniciales(nombre)}
    </span>
  );
}

/** Varios clientes en una pila de círculos que se traslapan, con «+n» si hay más de los que caben. */
export function PilaDeAvatares({ nombres, max = 3 }: { nombres: string[]; max?: number }) {
  const unicos = [...new Set(nombres)];
  const vistos = unicos.slice(0, max);
  const resto = unicos.length - vistos.length;
  return (
    <span className="inline-flex items-center" title={unicos.join(", ")}>
      {vistos.map((n, i) => (
        <Avatar key={n} nombre={n} className={cx("size-6 text-[10px] ring-2 ring-white dark:ring-gray-950", i > 0 && "-ml-2")} />
      ))}
      {resto > 0 ? (
        <span className="-ml-2 inline-flex size-6 items-center justify-center rounded-full bg-gray-100 text-[10px] font-semibold text-gray-500 ring-2 ring-white dark:bg-gray-800 dark:ring-gray-950">
          +{resto}
        </span>
      ) : null}
    </span>
  );
}

const PUNTO_ESTATUS: Record<string, string> = { vendida: "bg-emerald-500", cotizada: "bg-amber-500", perdida: "bg-red-500", cancelada: "bg-red-500" };

/** El estatus de un viaje como lo dibuja el inicio: pastilla con borde y un punto del color del estatus. */
export function PastillaEstatus({ estatus, punto }: { estatus: string; punto?: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200/80 bg-white px-2 py-0.5 text-[10px] font-medium text-slate-700">
      <span aria-hidden className={cx("size-1.5 rounded-full", punto ?? PUNTO_ESTATUS[estatus] ?? "bg-slate-400")} />
      {estatus}
    </span>
  );
}

/** El país del destino en dos letras; nada si el destino no está en la lista. */
export function PaisDestino({ destino }: { destino: string }) {
  const pais = paisDe(destino);
  if (!pais) return null;
  return (
    <span
      title={pais}
      className="inline-flex h-4 shrink-0 items-center rounded bg-gray-100 px-1 text-[10px] font-semibold tracking-wide text-gray-500 dark:bg-gray-800 dark:text-gray-400"
    >
      {pais}
    </span>
  );
}
