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

// Cómo se reparten las operaciones (la barra de Reportes): cuatro tonos que contrastan entre sí. Azul lo vendido (el de la paleta de los visuales), celeste
// claro lo que sigue abierto (misma familia, más claro: va camino a vendida), rosa lo perdido (contrasta con el azul y no es ni verde ni rojo ni naranja
// de una bandera) y gris lo cancelado. Sin verde ni rojo juntos: parecían la bandera de México.
const TRAMOS = {
  vendidas: "bg-blue-500",
  abiertas: "bg-sky-300 dark:bg-sky-400",
  perdidas: "bg-rose-400",
  canceladas: "bg-slate-400 dark:bg-slate-500",
};

export const PALETAS: Record<string, Paleta> = {
  // La paleta de la foto del día: todo lo que no significa nada por sí mismo toma el acento (`lib/acento.ts`, variables de CSS `--acento*`); lo perdido, el tono
  // opuesto, que contrasta con él; y lo que significa algo (vencido en rojo, esta semana en ámbar) no se mueve. Las líneas de las gráficas leen el acento con
  // `useAcento()` (recharts pide un color, no una clase), así que `hex` queda sin uso aquí.
  acento: {
    nombre: "Acento de la foto",
    hex: { principal: "var(--acento-texto)", secundario: "var(--acento-2)" },
    barraSuave: "bg-[color-mix(in_oklab,var(--acento)_24%,transparent)]",
    embudo: "bg-[var(--acento)]",
    punto: "bg-[var(--acento)] ring-4 ring-[color-mix(in_oklab,var(--acento)_28%,transparent)]",
    anillo: "stroke-[color:var(--acento-texto)]",
    saldos: { vencido: "bg-red-600", semana: "bg-amber-400", mes: "bg-[var(--acento)]", despues: "bg-slate-300 dark:bg-slate-700" },
    tramos: { vendidas: "bg-[var(--acento)]", abiertas: "bg-[color-mix(in_oklab,var(--acento)_42%,white)]", perdidas: "bg-[var(--acento-contraste)]", canceladas: "bg-slate-400 dark:bg-slate-500" },
  },
  // La rosa de la marca, en un tono más suave que el rojo del menú, con grises azulados para lo secundario.
  rosa: {
    nombre: "Rosa",
    hex: { principal: "#f43f5e", secundario: "#94a3b8" },
    barraSuave: "bg-rose-100 dark:bg-rose-500/20",
    embudo: "bg-rose-500",
    punto: "bg-rose-500 ring-4 ring-rose-100 dark:ring-rose-500/20",
    anillo: "stroke-rose-500",
    saldos: { vencido: "bg-red-600", semana: "bg-amber-400", mes: "bg-rose-400", despues: "bg-slate-300 dark:bg-slate-700" },
    tramos: TRAMOS,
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
    tramos: TRAMOS,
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
    tramos: TRAMOS,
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
    tramos: TRAMOS,
  },
  // Azul marino con celeste: sobrio y confiable, de banca y seguros más que de turismo.
  marino: {
    nombre: "Marino",
    hex: { principal: "#3b82f6", secundario: "#38bdf8" },    // un tono más claro que el azul marino de antes: se lee igual sobre vidrio claro y oscuro
    barraSuave: "bg-blue-100 dark:bg-blue-500/20",
    embudo: "bg-blue-500",
    punto: "bg-blue-500 ring-4 ring-blue-100 dark:ring-blue-500/20",
    anillo: "stroke-blue-500",
    saldos: { vencido: "bg-red-600", semana: "bg-amber-400", mes: "bg-blue-400", despues: "bg-slate-300 dark:bg-slate-700" },
    tramos: TRAMOS,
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
    tramos: TRAMOS,
  },
};

// Se elige al compilar (`NEXT_PUBLIC_PALETA=rosa-teal npm run build`); sin variable, la ACTIVA.
export const ACTIVA = "acento";   // Edgar (2026-10-10): el logo y los visuales siguen el color de la foto del día
export const paleta: Paleta = PALETAS[process.env.NEXT_PUBLIC_PALETA ?? ACTIVA] ?? PALETAS[ACTIVA];
