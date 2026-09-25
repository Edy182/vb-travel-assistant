"use client";

/**
 * Las piezas que repiten las cinco pantallas del panel, en el lenguaje de
 * Tremor.
 *
 * Existe por la misma razón que existía `components/panel.tsx`: cinco
 * tablas con el mismo encabezado y las mismas tarjetas de número. Copiarlas
 * cinco veces es cómo terminan cuatro pantallas con un estilo y la quinta
 * con otro — que es exactamente lo que había antes de Tremor.
 */

import type { RemixiconComponentType } from "@remixicon/react";
import { Card } from "@/components/tremor/Card";

export function Encabezado({
  titulo,
  detalle,
}: {
  titulo: string;
  detalle: string;
}) {
  return (
    <div className="sticky top-14 z-30 border-b border-gray-200 bg-white px-4 py-5 md:top-0 md:px-10 md:py-7 dark:border-gray-800 dark:bg-gray-950">
      <h1 className="text-xl font-semibold text-gray-900 dark:text-gray-50">
        {titulo}
      </h1>
      <p className="mt-0.5 text-sm text-gray-500 dark:text-gray-500">{detalle}</p>
    </div>
  );
}

/**
 * Un número grande con su etiqueta y su ícono.
 *
 * El ícono va en un cuadro con el acento de la marca —el mismo ámbar/rosa de
 * la píldora del menú— y no en cuatro colores distintos: el color en este
 * panel significa algo (verde vendida, ámbar abierta, rojo cancelada), y
 * gastarlo en decorar las tarjetas le quita fuerza a donde sí informa.
 */
export function Tarjeta({
  etiqueta,
  valor,
  pie,
  icono: Icono,
}: {
  etiqueta: string;
  valor: string;
  pie?: string;
  icono?: RemixiconComponentType;
}) {
  return (
    <Card>
      <div className="flex items-start gap-4">
        {Icono ? (
          <div className="shrink-0 rounded-lg bg-rose-50 p-2.5 dark:bg-rose-500/10">
            <Icono className="size-6 text-rose-600 dark:text-rose-500" />
          </div>
        ) : null}
        <div className="min-w-0">
          <p className="text-sm text-gray-500 dark:text-gray-500">{etiqueta}</p>
          <p className="mt-0.5 text-2xl font-semibold tracking-tight text-gray-900 dark:text-gray-50">
            {valor}
          </p>
          {pie ? (
            <p className="mt-0.5 text-sm text-gray-400 dark:text-gray-600">{pie}</p>
          ) : null}
        </div>
      </div>
    </Card>
  );
}

export function Vacio({ texto, pie }: { texto: string; pie?: string }) {
  return (
    <div className="py-16 text-center">
      <p className="text-base text-gray-500">{texto}</p>
      {pie ? <p className="mt-1 text-sm text-gray-400">{pie}</p> : null}
    </div>
  );
}

/**
 * El fondo de todas las pantallas del panel, y su paleta de grises.
 *
 * El tema de shadcn que importa `globals.css` redefine la escala de grises
 * con un tinte azul fuerte: `gray-900` sale con un componente azul de -12 en
 * el espacio lab, y los nombres de los clientes se ven celestes, como si
 * fueran enlaces. Se descubrió navegando la página, no leyendo el código.
 *
 * Aquí se restauran los valores de Tailwind, que son los que Tremor asume.
 * Va en este contenedor y no en `globals.css` porque el login, el admin y
 * las pantallas viejas fueron diseñadas con el gris azulado y repintarlas
 * sería un cambio que nadie pidió.
 */
/**
 * Y la escala de tamaños, que estaba al 62%.
 *
 * `globals.css` pone `html { font-size: 62.5% }` — la raíz en 10px en vez de
 * 16. Fue una decisión de densidad de un diseño viejo, y funcionaba porque
 * todo el panel anterior usaba medidas fijas en píxeles (`text-[14px]`), que
 * son inmunes. Al escribir con la escala de Tailwind, que va en `rem`, todo
 * salió al 62%: `text-base` daba 10px y el título de la pantalla 11.
 *
 * Eso no se ve leyendo el código ni compilando. Se vio midiendo la página.
 *
 * Se compensa aquí, dentro del panel, y no quitando el 62.5%: en Tailwind v4
 * los espaciados también son `rem`, así que quitarlo de raíz cambiaría el
 * espaciado de TODA la aplicación —login, admin, las pantallas viejas—. Ese
 * es el arreglo de verdad y hay que hacerlo algún día; hoy no, y no de paso.
 *
 * 1.6 es 16/10: devuelve cada medida a lo que Tailwind pretendía.
 */
const ESCALA_REAL = {
  "--spacing": "0.4rem",
  "--text-xs": "1.2rem",
  "--text-sm": "1.4rem",
  "--text-base": "1.6rem",
  "--text-lg": "1.8rem",
  "--text-xl": "2rem",
  "--text-2xl": "2.4rem",
  "--text-3xl": "3rem",
} as React.CSSProperties;

const GRIS_NEUTRO = {
  "--color-gray-50": "#f9fafb",
  "--color-gray-100": "#f3f4f6",
  "--color-gray-200": "#e5e7eb",
  "--color-gray-300": "#d1d5db",
  "--color-gray-400": "#9ca3af",
  "--color-gray-500": "#6b7280",
  "--color-gray-600": "#4b5563",
  "--color-gray-700": "#374151",
  "--color-gray-800": "#1f2937",
  "--color-gray-900": "#111827",
  "--color-gray-950": "#030712",
} as React.CSSProperties;

export function Fondo({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{ ...ESCALA_REAL, ...GRIS_NEUTRO }}
      className="min-h-screen bg-[#fbfaf9] dark:bg-gray-950"
    >
      {children}
    </div>
  );
}
