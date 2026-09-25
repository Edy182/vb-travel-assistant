// El sistema de Tremor: utilidades compartidas por todos sus componentes.
//
// Vienen de `tremorlabs/template-dashboard-oss`, la plantilla oficial. Lo
// único que se cambió es el color de acento: la plantilla viene en índigo y
// aquí va en rosa, el de la marca. Ese cambio se hace UNA vez y aquí; los
// componentes lo heredan. Cambiarlo componente por componente es cómo se
// termina con cinco tonos distintos en cinco pantallas.

import clsx, { type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"

export function cx(...args: ClassValue[]) {
  return twMerge(clsx(...args))
}

export const focusInput = [
  "focus:ring-2",
  "focus:ring-rose-200 focus:dark:ring-rose-700/30",
  "focus:border-rose-500 focus:dark:border-rose-700",
]

export const focusRing = [
  "outline outline-offset-2 outline-0 focus-visible:outline-2",
  "outline-rose-500 dark:outline-rose-500",
]

export const hasErrorInput = [
  "ring-2",
  "border-red-500 dark:border-red-700",
  "ring-red-200 dark:ring-red-700/30",
]

/**
 * Los formateadores que usan los componentes de la plantilla.
 *
 * En la suya son dólares y porcentajes de Estados Unidos; aquí son pesos
 * mexicanos y sin centavos, que es como se escriben los precios de un
 * paquete.
 */
export const formatters: { [key: string]: (v: number) => string } = {
  currency: (v: number) =>
    `$${Math.round(v).toLocaleString("es-MX")}`,
  unit: (v: number) => v.toLocaleString("es-MX"),
  percentage: (v: number) => `${Math.round(v * 100)}%`,
}
