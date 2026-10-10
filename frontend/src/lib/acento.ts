/**
 * El acento del panel sale del tono dominante de la foto del día y lo gobierna todo lo que es «de la marca» en pantalla: el logo, los botones, el menú
 * activo, el periodo elegido, los enlaces y los colores de las gráficas. Lo único que NO sigue a la foto es lo que significa algo por sí mismo: los
 * colores de estado (vendida en verde, vencido en rojo, esta semana en ámbar).
 *
 * Se calcula aquí y se publica de dos maneras:
 *   · variables de CSS en la raíz (`--acento`, `--acento-texto`, `--acento-2`, `--acento-contraste`), que usan las clases de Tailwind y el logo;
 *   · `useAcento()`, para lo que necesita el color como valor (las gráficas de recharts).
 *
 * Los cuatro colores:
 *   relleno     un botón, el periodo elegido: lleva texto blanco, así que se oscurece hasta que el contraste con blanco sea ≥ 4.5;
 *   texto       un texto, un ícono, el logo o una línea de gráfica sobre el vidrio: oscuro sobre vidrio claro, claro sobre vidrio oscuro (contraste ≥ 5 y ≥ 7);
 *   segundo     la segunda serie de una gráfica: el tono vecino (+40°), para que dos series se distingan sin salirse de la foto;
 *   contraste   el tono opuesto (+180°): lo que debe resaltar contra el acento (lo perdido en la barra de Reportes).
 * Una foto sin color (niebla, noche) no tiene tono: ahí el acento es el rosa de la marca. El tono lo mide `scripts/build_atmospheres.py`.
 */

import { useSyncExternalStore } from "react";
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

export interface Acento {
  relleno: string;
  texto: string;
  segundo: string;
  contraste: string;
}

/** Los colores del acento para un tono (0-359, o sin tono) y un vidrio. */
export function acentoDe(tono: number | null | undefined, tema: Tema): Acento {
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
  return {
    relleno: css(relleno),
    texto: css(texto),
    segundo: css(hslARgb((h + 40) % 360, s * 0.85, lt)),
    contraste: css(hslARgb((h + 180) % 360, 0.7, tema === "oscuro" ? 0.62 : 0.5)),
  };
}

// ---- lo que se publica ----

const DEFECTO: Acento = acentoDe(null, "oscuro");
let actual: Acento = DEFECTO;
const oyentes = new Set<() => void>();

function suscribir(avisar: () => void) {
  oyentes.add(avisar);
  return () => {
    oyentes.delete(avisar);
  };
}

/** El acento de ahora, como valores (para las gráficas); se actualiza cuando cambia la foto o el vidrio. */
export function useAcento(): Acento {
  return useSyncExternalStore(suscribir, () => actual, () => DEFECTO);
}

export function aplicarAcento(tono: number | null | undefined, tema: Tema) {
  const nuevo = acentoDe(tono, tema);
  const raiz = document.documentElement.style;
  raiz.setProperty("--acento", nuevo.relleno);
  raiz.setProperty("--acento-texto", nuevo.texto);
  raiz.setProperty("--acento-2", nuevo.segundo);
  raiz.setProperty("--acento-contraste", nuevo.contraste);
  actual = nuevo;
  oyentes.forEach((avisar) => avisar());
}

/** Al salir del panel, la raíz vuelve al acento de la marca (el de `globals.css`). */
export function quitarAcento() {
  const raiz = document.documentElement.style;
  for (const nombre of ["--acento", "--acento-texto", "--acento-2", "--acento-contraste"]) raiz.removeProperty(nombre);
  actual = DEFECTO;
  oyentes.forEach((avisar) => avisar());
}
