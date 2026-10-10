/**
 * El vidrio del panel puede ser oscuro (el de siempre) o claro. Es una preferencia de quien mira: se guarda en el navegador y vale para todas
 * las pantallas. `useTema` la lee con `useSyncExternalStore`, así que el cambio llega a todo el panel a la vez y el servidor (que no la
 * conoce) empieza en oscuro sin que haya diferencia al hidratar.
 */

import { useSyncExternalStore } from "react";

export type Tema = "oscuro" | "claro";

const CLAVE = "voyage.vidrio";
const oyentes = new Set<() => void>();

function leer(): Tema {
  try {
    return window.localStorage.getItem(CLAVE) === "claro" ? "claro" : "oscuro";
  } catch {
    return "oscuro";   // navegación privada o almacenamiento bloqueado: sin preferencia
  }
}

function suscribir(avisar: () => void) {
  oyentes.add(avisar);
  window.addEventListener("storage", avisar);   // otra pestaña lo cambió
  return () => {
    oyentes.delete(avisar);
    window.removeEventListener("storage", avisar);
  };
}

export function guardarTema(tema: Tema) {
  try {
    window.localStorage.setItem(CLAVE, tema);
  } catch {
    // sin almacenamiento: vale solo mientras la página siga abierta
  }
  oyentes.forEach((avisar) => avisar());
}

export function useTema(): Tema {
  return useSyncExternalStore(suscribir, leer, () => "oscuro");
}
