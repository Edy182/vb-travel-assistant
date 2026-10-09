/**
 * Las atmósferas de la franja de arriba del Resumen: una foto de paisaje con un velo oscuro, de la que sale el saludo y el número del periodo.
 *
 * Cada día toca una, siempre la misma ese día (no se elige al azar al recargar): el día cuenta desde la fecha local de quien mira, así que
 * a las nueve de la noche en México no pasa a la del día siguiente por la hora del servidor. Agregar una foto es agregar un renglón aquí
 * y el archivo en `public/atmosferas/`.
 *
 * Las fotos son de Unsplash (licencia libre, sin atribución obligatoria) y se sirven desde el propio panel, no desde su CDN.
 */

export interface Atmosfera {
  id: string;
  nombre: string;
  imagen: string;
  respaldo: string;   // el degradado que se ve mientras la foto carga
}

export const ATMOSFERAS: Atmosfera[] = [
  { id: "cumbre", nombre: "Cumbre", imagen: "/atmosferas/cumbre.jpg", respaldo: "linear-gradient(160deg, #1b1340 0%, #7a4636 70%, #c87a3e 100%)" },
  { id: "costa", nombre: "Costa", imagen: "/atmosferas/costa.jpg", respaldo: "linear-gradient(160deg, #3a1d2e 0%, #9a4a36 65%, #d98a4a 100%)" },
  { id: "bosque", nombre: "Bosque", imagen: "/atmosferas/bosque.jpg", respaldo: "linear-gradient(160deg, #1f2a26 0%, #3a4a42 60%, #6a8a7a 100%)" },
];

/** La atmósfera de un día: los días van seguidos por la lista, así que no se repite dos días de corrido. */
export function atmosferaDe(dia: Date): Atmosfera {
  const numero = Math.floor(Date.UTC(dia.getFullYear(), dia.getMonth(), dia.getDate()) / 86400000);
  return ATMOSFERAS[numero % ATMOSFERAS.length];
}

/** El saludo según la hora de quien mira. */
export function saludoDe(dia: Date): string {
  const hora = dia.getHours();
  return hora < 12 ? "Buenos días" : hora < 19 ? "Buenas tardes" : "Buenas noches";
}
