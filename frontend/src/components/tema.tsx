"use client";

/**
 * El color del panel: cian (el de siempre) o rosa (Edgar, 2026-10-18: probar las dos marcas y quedarse con la que se vea mejor).
 *
 * Se guarda en el navegador de cada persona (`localStorage`) y se pone como `data-tema` en `<html>`; los colores salen de `globals.css`, que
 * cambia las variables de la escala cian y azul por la rosa. Un guion en el `<head>` (`layout.tsx`) lo aplica antes de pintar, para que
 * no haya un parpadeo de un color a otro. La marca es la brújula sin ficha: cian, o rosa en este tema (`.marca-brujula` de `globals.css`).
 */

import { useEffect, useSyncExternalStore } from "react";
import { cn } from "@/lib/utils";

export type Tema = "cian" | "rosa";
export const CLAVE_TEMA = "voyage:tema";
const ICONO_ROSA = "/icon-rosa.svg";
let iconoOriginal: string | null = null;

/** El ícono de la pestaña sigue al tema: la ficha cian, o la brújula rosa sobre transparente. Se pone en TODOS los `<link rel="icon">`: Next vuelve a agregar el suyo (el cian) al cargar y al navegar, y con dos
 * íconos el navegador puede quedarse con el equivocado (visto 2026-10-25: tras recargar con rosa guardado la pestaña tenía los dos). */
function ponerIcono(tema: Tema) {
  const enlaces = document.querySelectorAll<HTMLLinkElement>('link[rel~="icon"]');
  if (enlaces.length === 0) return;
  if (iconoOriginal === null) {
    const deNext = [...enlaces].find((e) => e.getAttribute("href") !== ICONO_ROSA);
    iconoOriginal = deNext?.getAttribute("href") ?? null;
  }
  const destino = tema === "rosa" ? ICONO_ROSA : iconoOriginal;
  if (destino === null) return;
  enlaces.forEach((e) => {
    if (e.getAttribute("href") !== destino) e.setAttribute("href", destino);   // solo si cambia: el observador de abajo no entra en ciclo
  });
}

export function aplicarTema(tema: Tema) {
  document.documentElement.setAttribute("data-tema", tema);
  try {
    window.localStorage.setItem(CLAVE_TEMA, tema);
  } catch {}
  ponerIcono(tema);
}

function temaActual(): Tema {
  return document.documentElement.getAttribute("data-tema") === "rosa" ? "rosa" : "cian";
}

/** Quien mire `data-tema` se entera cuando cambia (el selector de otra pantalla, o el guion del `<head>` al cargar). */
function suscribir(aviso: () => void) {
  const observador = new MutationObserver(aviso);
  observador.observe(document.documentElement, { attributes: true, attributeFilter: ["data-tema"] });
  return () => observador.disconnect();
}

/** Se monta una vez en el diseño raíz: pone el ícono de la pestaña del tema guardado (el color ya lo puso el guion del `<head>`). */
export function TemaInicial() {
  useEffect(() => {
    ponerIcono(temaActual());
    // Si Next agrega o cambia un ícono después (al navegar), se vuelve a poner el del tema.
    const observador = new MutationObserver(() => ponerIcono(temaActual()));
    observador.observe(document.head, { childList: true, subtree: true, attributes: true, attributeFilter: ["href"] });
    return () => observador.disconnect();
  }, []);
  return null;
}

/** Los dos círculos que cambian el color. Cada uno mide al menos 44 × 44 px de toque. */
export function SelectorDeTema({ className }: { className?: string }) {
  const tema = useSyncExternalStore(suscribir, temaActual, () => "cian" as Tema);
  const elegir = (t: Tema) => aplicarTema(t);
  const opcion = (t: Tema, nombre: string, relleno: string) => (
    <button
      type="button"
      onClick={() => elegir(t)}
      aria-pressed={tema === t}
      aria-label={`Color ${nombre}`}
      className="flex size-11 items-center justify-center rounded-full transition active:scale-95 md:size-8"
    >
      <span className={cn("size-5 rounded-full ring-offset-2 transition md:size-4", relleno, tema === t ? "ring-2 ring-slate-900" : "ring-1 ring-slate-300")} />
    </button>
  );
  return (
    <div role="group" aria-label="Color del panel" className={cn("flex items-center", className)}>
      {opcion("cian", "cian", "bg-gradient-to-br from-[#06b6d4] to-[#2563eb]")}
      {opcion("rosa", "rosa", "bg-[#e11d48]")}
    </div>
  );
}
