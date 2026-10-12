/**
 * Las fotos que van detrás del panel: una lista larga de paisajes (`public/atmosferas.json`, armada por `scripts/build_atmospheres.py` desde
 * Unsplash) y tres fotos propias que valen de respaldo si la lista no carga.
 *
 * Una foto por día: la lista se baraja UNA vez con una semilla fija y el día (la fecha local de quien mira, no la del servidor) elige el renglón
 * que le toca. Así cada día es otra foto, ninguna se repite hasta recorrer toda la lista, y todo el día —y todas las pantallas, y todas las pestañas— muestran
 * la misma. Quitar fotos de la lista corre el orden, pero nada más.
 *
 * La lista guarda enlaces, no archivos: la foto se pide a la red de Unsplash, como sus términos piden, y la franja muestra el crédito del fotógrafo.
 * La lista tiene las 200 de la colección menos las 26 que Edgar descartó (2026-10-09); `tono` y `color` salen de `scripts/build_atmospheres.py`.
 */

export interface Foto {
  id: string;
  src: string;           // la dirección tal cual (las tres de respaldo)
  raw?: string;         // la dirección de Unsplash sin tamaño: el tamaño lo pide `srcDe`, según la pantalla
  color: string;       // el color dominante: se ve mientras la foto carga
  autor?: string;
  enlace?: string;     // el perfil del fotógrafo en Unsplash
  tono?: number | null; // el tono dominante (0-359) de lo colorido de la foto; hoy no se usa
}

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
 * La dirección de una foto a la resolución real de esta pantalla (con tope de 3840 por lado) y calidad 90: Unsplash recorta y comprime en su servidor, así
 * que no se manda un píxel de más y no se ve borrosa ni en una pantalla grande. `crop=entropy` recorta por lo más interesante de la foto y no por el centro.
 */
export function srcDe(foto: Foto, ancho: number, alto: number): string {
  if (!foto.raw) return foto.src;
  return `${foto.raw}${foto.raw.includes("?") ? "&" : "?"}w=${ancho}&h=${alto}&q=90&auto=format&fit=crop&crop=entropy`;
}

/** El número del día de quien mira (su fecha local). */
function numeroDeDia(dia: Date): number {
  return Math.floor(Date.UTC(dia.getFullYear(), dia.getMonth(), dia.getDate()) / 86400000);
}

/** Baraja con una semilla (mulberry32): la misma semilla da siempre el mismo orden. */
function barajar<T>(lista: T[], semilla: number): T[] {
  let estado = semilla >>> 0;
  const azar = () => {
    estado = (estado + 0x6d2b79f5) >>> 0;
    let t = estado;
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

const SEMILLA_DEL_ORDEN = 20261009;   // fija: cambiarla es cambiar el orden de todas las fotos

/** La lista en el orden fijo en que se muestran las fotos (la misma para todos, siempre). */
export function ordenDeFotos(fotos: Foto[]): Foto[] {
  return barajar(fotos, SEMILLA_DEL_ORDEN);
}

/** El renglón del orden que le toca a un día. */
export function indiceDelDia(cuantas: number, dia: Date): number {
  return numeroDeDia(dia) % cuantas;
}

/** La foto de un día. */
export function fotoDelDia(fotos: Foto[], dia: Date): Foto {
  return ordenDeFotos(fotos)[indiceDelDia(fotos.length, dia)];
}

/** El saludo según la hora de quien mira. */
export function saludoDe(dia: Date): string {
  const hora = dia.getHours();
  return hora < 12 ? "Buenos días" : hora < 19 ? "Buenas tardes" : "Buenas noches";
}
