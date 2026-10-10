/**
 * El acento del panel (botones, menú activo, enlaces) sale del tono dominante de la foto que se ve: cambia con ella, con el mismo cruce suave.
 * Lo único que NO cambia es lo que significa algo: el logo, los colores de las gráficas y los de estado (vendida, vencido, esta semana).
 *
 * Se calcula en pesos y se publica como dos variables de CSS en la raíz del documento:
 *   --acento        el relleno (un botón, el periodo elegido): lleva texto blanco, así que se oscurece hasta que el contraste con blanco sea ≥ 4.5;
 *   --acento-texto  el color de un texto o ícono sobre el vidrio: oscuro sobre vidrio claro, claro sobre vidrio oscuro, con contraste ≥ 5 y ≥ 7.
 * Una foto sin color (niebla, noche) no tiene tono: ahí el acento es el rosa de la marca. El tono lo mide `scripts/build_atmospheres.py`.
 */

import type { Tema } from "@/lib/tema";

const TONO_DE_LA_MARCA = 347;   // el rosa de Voyage

type Rgb = [number, number, number];

function hslARgb(h: number, s: number, l: number): Rgb {
  const k = (n: number) => (n + h / 30) % 12;
  const a = s * Math.min(l, 1 - l);
  const f = (n: number) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return [Math.round(f(0) * 255), Math.round(f(8) * 255), Math.round(f(4) * 255)];
}

function luminancia([r, g, b]: Rgb): number {
  const canal = (v: number) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * canal(r) + 0.7152 * canal(g) + 0.0722 * canal(b);
}

function contraste(a: Rgb, b: Rgb): number {
  const [claro, oscuro] = [luminancia(a), luminancia(b)].sort((x, y) => y - x);
  return (claro + 0.05) / (oscuro + 0.05);
}

const BLANCO: Rgb = [255, 255, 255];
const FONDO_OSCURO: Rgb = [10, 12, 18];

const css = ([r, g, b]: Rgb) => `rgb(${r} ${g} ${b})`;

/** Los dos colores del acento para un tono (0-359, o sin tono) y un vidrio. */
export function acentoDe(tono: number | null | undefined, tema: Tema) {
  const h = tono ?? TONO_DE_LA_MARCA;
  const s = tono == null ? 0.78 : 0.66;

  let l = 0.5;
  let relleno = hslARgb(h, s, l);
  while (contraste(relleno, BLANCO) < 4.5 && l > 0.2) {
    l -= 0.02;
    relleno = hslARgb(h, s, l);
  }

  let lt = tema === "oscuro" ? 0.72 : 0.4;
  let texto = hslARgb(h, s, lt);
  if (tema === "oscuro") {
    while (contraste(texto, FONDO_OSCURO) < 7 && lt < 0.92) {
      lt += 0.02;
      texto = hslARgb(h, s, lt);
    }
  } else {
    while (contraste(texto, BLANCO) < 5 && lt > 0.2) {
      lt -= 0.02;
      texto = hslARgb(h, s, lt);
    }
  }
  return { relleno: css(relleno), texto: css(texto) };
}

export function aplicarAcento(tono: number | null | undefined, tema: Tema) {
  const { relleno, texto } = acentoDe(tono, tema);
  const raiz = document.documentElement.style;
  raiz.setProperty("--acento", relleno);
  raiz.setProperty("--acento-texto", texto);
}

/** Al salir del panel, la raíz vuelve al acento de la marca (el de `globals.css`). */
export function quitarAcento() {
  const raiz = document.documentElement.style;
  raiz.removeProperty("--acento");
  raiz.removeProperty("--acento-texto");
}
