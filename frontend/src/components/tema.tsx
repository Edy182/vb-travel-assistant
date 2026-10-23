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

/** El ícono de la pestaña sigue al tema: la ficha cian, o la brújula rosa sobre transparente. */
function ponerIcono(tema: Tema) {
  const enlace = document.querySelector<HTMLLinkElement>('link[rel~="icon"]');
  if (!enlace) return;
  if (iconoOriginal === null) iconoOriginal = enlace.getAttribute("href");
  enlace.setAttribute("href", tema === "rosa" ? ICONO_ROSA : iconoOriginal ?? enlace.href);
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
  useEffect(() => ponerIcono(temaActual()), []);
  return null;
}

/**
 * La página pública (`/`) es siempre rosa (Edgar, 2026-10-23): un solo color de marca y sin selector. Se pone al montar y, al salir hacia el
 * panel, se devuelve el color que la persona tenía guardado: sin tocar su elección. El guion del `<head>` hace lo mismo antes de pintar.
 */
export function TemaLanding() {
  useEffect(() => {
    document.documentElement.setAttribute("data-tema", "rosa");
    return () => {
      let guardado: string | null = null;
      try {
        guardado = window.localStorage.getItem(CLAVE_TEMA);
      } catch {}
      document.documentElement.setAttribute("data-tema", guardado === "rosa" ? "rosa" : "cian");
    };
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
