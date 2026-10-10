/**
 * Las fotos que van detrás del panel: una lista larga de paisajes (`public/atmosferas.json`, armada por `scripts/build_atmospheres.py` desde
 * Unsplash) y tres fotos propias que valen de respaldo si la lista no carga.
 *
 * La lista guarda enlaces, no archivos: las fotos se piden a la red de Unsplash, como sus términos piden, y la pantalla muestra el crédito
 * del fotógrafo. El orden se baraja con la fecha local de quien mira como semilla: cada día es otro orden, pero siempre el mismo ese día (no se
 * elige al azar al recargar), y a las nueve de la noche en México no pasa al del día siguiente por la hora del servidor. Mientras la pantalla
 * está abierta, pasa a la siguiente foto cada `INTERVALO_MS`.
 */

export interface Foto {
  id: string;
  src: string;           // la dirección tal cual (las tres de respaldo)
  raw?: string;         // la dirección de Unsplash sin tamaño: el tamaño lo pide `srcDe`, según la pantalla
  color: string;       // el color dominante: se ve mientras la foto carga
  autor?: string;
  enlace?: string;     // el perfil del fotógrafo en Unsplash
  tono?: number | null; // el tono dominante (0-359) de lo colorido de la foto; sin tono si es niebla o noche: de ahí sale el acento
}

/** Cada cuánto cambia la foto mientras la pantalla está abierta. */
export const INTERVALO_MS = 5_000;

export const RESPALDO: Foto[] = [
  { id: "cumbre", src: "/atmosferas/cumbre.jpg", color: "#7a4636", tono: 25 },
  { id: "costa", src: "/atmosferas/costa.jpg", color: "#9a4a36", tono: 30 },
  { id: "bosque", src: "/atmosferas/bosque.jpg", color: "#3a4a42", tono: null },
];

interface FotoEnLista {
  i: string;
  u: string;           // la dirección de la foto sin tamaño
  a: string;           // el fotógrafo
  l: string;           // su perfil
  c: string;
  h?: number | null;   // el tono dominante
}

/** La lista de `atmosferas.json`; si no carga o viene vacía, las tres de respaldo. */
export async function cargarFotos(): Promise<Foto[]> {
  try {
    const respuesta = await fetch("/atmosferas.json");
    if (!respuesta.ok) return RESPALDO;
    const lista = (await respuesta.json()) as FotoEnLista[];
    if (!Array.isArray(lista) || !lista.length) return RESPALDO;
    return lista.map((f) => ({
      id: f.i,
      src: "",
      raw: f.u,
      color: f.c,
      autor: f.a,
      enlace: f.l,
      tono: f.h ?? null,
    }));
  } catch {
    return RESPALDO;
  }
}

/**
 * La dirección de una foto al tamaño de esta pantalla (sus píxeles reales, con tope de 2560 por lado): Unsplash recorta y comprime en su
 * servidor, así que no se manda ni un píxel de más y no se ve borrosa en una pantalla grande. `crop=entropy` recorta por lo más interesante
 * de la foto y no por el centro.
 */
export function srcDe(foto: Foto, ancho: number, alto: number): string {
  if (!foto.raw) return foto.src;
  return `${foto.raw}${foto.raw.includes("?") ? "&" : "?"}w=${ancho}&h=${alto}&q=80&auto=format&fit=crop&crop=entropy`;
}

/** La foto que toca ahora según el reloj: cada recarga cae en otro punto de la lista, y dos pestañas abiertas muestran la misma. */
export function posicionDelReloj(total: number): number {
  return Math.floor(Date.now() / INTERVALO_MS) % total;
}

/** El número del día de quien mira (su fecha local). */
function numeroDeDia(dia: Date): number {
  return Math.floor(Date.UTC(dia.getFullYear(), dia.getMonth(), dia.getDate()) / 86400000);
}

/** Baraja con una semilla (mulberry32): el mismo día da siempre el mismo orden. */
export function ordenDelDia<T>(lista: T[], dia: Date): T[] {
  let semilla = numeroDeDia(dia) >>> 0;
  const azar = () => {
    semilla = (semilla + 0x6d2b79f5) >>> 0;
    let t = semilla;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const copia = [...lista];
  for (let i = copia.length - 1; i > 0; i--) {
    const j = Math.floor(azar() * (i + 1));
    [copia[i], copia[j]] = [copia[j], copia[i]];
  }
  return copia;
}

/** El saludo según la hora de quien mira. */
export function saludoDe(dia: Date): string {
  const hora = dia.getHours();
  return hora < 12 ? "Buenos días" : hora < 19 ? "Buenas tardes" : "Buenas noches";
}
