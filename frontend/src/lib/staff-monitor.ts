import { useSyncExternalStore } from "react";

/**
 * La fecha desde la que el monitor del Staff Bot cuenta los fallos del bot («Contar desde ahora»).
 *
 * Se guarda en el navegador de quien la elige, no en la base: es una forma de mirar, no un dato del bot,
 * y no borra nada (el chat sigue mostrando todo; solo el número de arriba empieza de nuevo). Si el
 * almacenamiento está bloqueado (ventana privada) simplemente no hay corte y se cuenta todo.
 * Misma técnica que el interruptor de pesos de las tarjetas (`tremor/shell.tsx`): una sola fuente que
 * leen la lista y el chat a la vez.
 */
const CLAVE = "voyage.staffMonitorDesde";
const oyentes = new Set<() => void>();

function leerDesde(): string | null {
  try {
    return window.localStorage.getItem(CLAVE);
  } catch {
    return null;
  }
}

function suscribir(avisar: () => void) {
  oyentes.add(avisar);
  window.addEventListener("storage", avisar); // otra pestaña lo cambió
  return () => {
    oyentes.delete(avisar);
    window.removeEventListener("storage", avisar);
  };
}

export function guardarDesde(valor: string | null): void {
  try {
    if (valor) window.localStorage.setItem(CLAVE, valor);
    else window.localStorage.removeItem(CLAVE);
  } catch {
    // sin almacenamiento: el corte vale solo mientras la pantalla siga abierta
  }
  oyentes.forEach((avisar) => avisar());
}

/** El corte elegido, o null si se cuenta todo. */
export function useDesde(): string | null {
  return useSyncExternalStore(suscribir, leerDesde, () => null);
}
