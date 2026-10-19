/**
 * Los colores de los visuales del panel (gráficas, barras, embudo, anillo, línea de salidas), en un solo lugar.
 *
 * Cambiar de paleta es cambiar `ACTIVA`: ninguna pantalla tiene un color de gráfica escrito a mano. Quedan fuera a propósito los
 * colores que SIGNIFICAN algo y no son decoración (verde de «vendida», rojo de un vencido, ámbar de «esta semana»): una alerta
 * no cambia de color con la paleta.
 *
 * Las clases de Tailwind van completas y literales (no armadas con texto) para que el compilador las encuentre.
 */

export interface Paleta {
  nombre: string;
  hex: { principal: string; secundario: string };   // las líneas y áreas (recharts pide un color, no una clase)
  barraSuave: string;                               // el fondo de las barras de un ranking
  embudo: string;                                   // la barra del embudo (cada paso es más tenue)
  punto: string;                                    // el punto de una salida en la línea de tiempo
  anillo: string;                                   // el trazo del anillo de conversión
  saldos: { vencido: string; semana: string; mes: string; despues: string };
  tramos: { vendidas: string; abiertas: string; perdidas: string; canceladas: string };
}

export const PALETAS: Record<string, Paleta> = {
  // La rosa de la marca, en un tono más suave que el rojo del menú, con grises azulados para lo secundario.
  rosa: {
    nombre: "Rosa",
    hex: { principal: "#f43f5e", secundario: "#94a3b8" },
    barraSuave: "bg-rose-100 dark:bg-rose-500/20",
    embudo: "bg-rose-500",
    punto: "bg-rose-500 ring-4 ring-rose-100 dark:ring-rose-500/20",
    anillo: "stroke-rose-500",
    saldos: { vencido: "bg-red-600", semana: "bg-amber-400", mes: "bg-rose-400", despues: "bg-slate-300 dark:bg-slate-700" },
    tramos: { vendidas: "bg-rose-500", abiertas: "bg-rose-200 dark:bg-rose-400/50", perdidas: "bg-slate-500", canceladas: "bg-slate-300" },
  },
  // Rosa con verde azulado, su complementario: la rosa lidera y el verde azulado contesta (la comisión, lo vendido).
  "rosa-teal": {
    nombre: "Rosa y verde azulado",
    hex: { principal: "#f43f5e", secundario: "#14b8a6" },
    barraSuave: "bg-rose-100 dark:bg-rose-500/20",
    embudo: "bg-rose-500",
    punto: "bg-rose-500 ring-4 ring-rose-100 dark:ring-rose-500/20",
    anillo: "stroke-rose-500",
    saldos: { vencido: "bg-red-600", semana: "bg-amber-400", mes: "bg-teal-400", despues: "bg-slate-300 dark:bg-slate-700" },
    tramos: { vendidas: "bg-teal-500", abiertas: "bg-rose-300 dark:bg-rose-400/60", perdidas: "bg-rose-500", canceladas: "bg-slate-400" },
  },
  // Rosa con ciruela (rosa mexicano y violeta, vecinos en el círculo de color): la más cálida y «de viaje de lujo».
  "rosa-ciruela": {
    nombre: "Rosa y ciruela",
    hex: { principal: "#db2777", secundario: "#8b5cf6" },
    barraSuave: "bg-pink-100 dark:bg-pink-500/20",
    embudo: "bg-pink-600",
    punto: "bg-pink-600 ring-4 ring-pink-100 dark:ring-pink-500/20",
    anillo: "stroke-pink-600",
    saldos: { vencido: "bg-red-600", semana: "bg-amber-400", mes: "bg-violet-400", despues: "bg-slate-300 dark:bg-slate-700" },
    tramos: { vendidas: "bg-pink-600", abiertas: "bg-violet-300 dark:bg-violet-400/60", perdidas: "bg-slate-500", canceladas: "bg-slate-300" },    // lo perdido en gris azulado: no se confunde con lo vendido, que también es rosa
  },
  // Verde azulado de mar: sereno y de viaje, con grises para lo secundario.
  mar: {
    nombre: "Mar",
    hex: { principal: "#0d9488", secundario: "#94a3b8" },
    barraSuave: "bg-teal-100 dark:bg-teal-500/20",
    embudo: "bg-teal-600",
    punto: "bg-teal-600 ring-4 ring-teal-100 dark:ring-teal-500/20",
    anillo: "stroke-teal-600",
    saldos: { vencido: "bg-red-600", semana: "bg-amber-400", mes: "bg-teal-400", despues: "bg-slate-300 dark:bg-slate-700" },
    tramos: { vendidas: "bg-teal-600", abiertas: "bg-teal-200 dark:bg-teal-400/50", perdidas: "bg-slate-500", canceladas: "bg-slate-300" },
  },
  // Azul marino con celeste: sobrio y confiable, de banca y seguros más que de turismo.
  marino: {
    nombre: "Marino",
    hex: { principal: "#1d4ed8", secundario: "#38bdf8" },
    barraSuave: "bg-blue-100 dark:bg-blue-500/20",
    embudo: "bg-blue-700",
    punto: "bg-blue-700 ring-4 ring-blue-100 dark:ring-blue-500/20",
    anillo: "stroke-blue-700",
    saldos: { vencido: "bg-red-600", semana: "bg-amber-400", mes: "bg-blue-400", despues: "bg-slate-300 dark:bg-slate-700" },
    tramos: { vendidas: "bg-blue-700", abiertas: "bg-sky-300 dark:bg-sky-500/60", perdidas: "bg-slate-500", canceladas: "bg-slate-300" },
  },
  // El cian del diseño nuevo (Altitude, v0, 2026-10-17): cian con azul de acompañante, sobrio y de viaje.
  altitude: {
    nombre: "Altitude",
    hex: { principal: "var(--color-cyan-600)", secundario: "var(--color-blue-600)" },   // las variables de la escala (cyan-600 y blue-600), no el hex: así siguen al tema rosa (components/tema.tsx)
    barraSuave: "bg-cyan-100 dark:bg-cyan-500/20",
    embudo: "bg-cyan-600",
    punto: "bg-cyan-600 ring-4 ring-cyan-100 dark:ring-cyan-500/20",
    anillo: "stroke-cyan-600",
    saldos: { vencido: "bg-red-600", semana: "bg-amber-400", mes: "bg-cyan-400", despues: "bg-slate-300 dark:bg-slate-700" },
    tramos: { vendidas: "bg-cyan-600", abiertas: "bg-cyan-200 dark:bg-cyan-400/50", perdidas: "bg-slate-500", canceladas: "bg-slate-300" },
  },
  // Grafito: casi monocromo y editorial; el rosa de la marca queda solo como acento (la segunda serie, lo perdido).
  grafito: {
    nombre: "Grafito",
    hex: { principal: "#334155", secundario: "#fb7185" },
    barraSuave: "bg-slate-200 dark:bg-slate-500/30",
    embudo: "bg-slate-700",
    punto: "bg-slate-700 ring-4 ring-slate-200 dark:ring-slate-500/30",
    anillo: "stroke-slate-700",
    saldos: { vencido: "bg-red-600", semana: "bg-amber-400", mes: "bg-slate-500", despues: "bg-slate-300 dark:bg-slate-700" },
    tramos: { vendidas: "bg-slate-700", abiertas: "bg-slate-300", perdidas: "bg-rose-400", canceladas: "bg-slate-200" },
  },
};

// Se elige al compilar (`NEXT_PUBLIC_PALETA=rosa-teal npm run build`); sin variable, la ACTIVA.
export const ACTIVA = "altitude";   // el diseño nuevo de v0 (2026-10-17); antes «marino», elegida por Edgar (2026-10-08) entre mar, marino y grafito
export const paleta: Paleta = PALETAS[process.env.NEXT_PUBLIC_PALETA ?? ACTIVA] ?? PALETAS[ACTIVA];
