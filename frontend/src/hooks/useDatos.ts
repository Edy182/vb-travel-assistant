"use client";

/**
 * Carga datos y los vuelve a pedir cuando regresas a la pestaña.
 *
 * No es un temporizador a propósito. Un refresco cada 60 segundos con el
 * panel abierto tres horas son 180 consultas que nadie está mirando; volver
 * a pedirlos cuando la pestaña recupera el foco da el dato fresco justo en
 * el momento en que lo vas a ver. Es lo que hacen SWR y React Query por
 * omisión, y la razón es ésta.
 *
 * `visibilitychange` y no `focus`: cambiar de ventana sin cambiar de
 * pestaña no tiene por qué recargar nada, y en el móvil `focus` no se
 * dispara al volver de otra app.
 *
 * Mientras se recarga se conserva lo anterior en pantalla. Vaciar la tabla
 * para poner un esqueleto que en 200 ms vuelve a ser la misma tabla es
 * parpadeo, no información.
 */

import { useCallback, useEffect, useRef, useState } from "react";

// Si vuelves a la pestaña a los diez segundos, el dato sigue siendo el
// mismo. Pedirlo otra vez solo gasta.
const FRESCO_MS = 30_000;

export function useDatos<T>(cargar: () => Promise<T>, inicial: T) {
  const [datos, setDatos] = useState<T>(inicial);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState(false);   // la última carga falló: la pantalla puede avisar y ofrecer reintentar
  const ultima = useRef(0);
  // La función llega nueva en cada render; guardarla en una ref evita
  // reinstalar el listener y volver a disparar la carga en bucle.
  const fn = useRef(cargar);
  fn.current = cargar;

  const recargar = useCallback(() => {
    ultima.current = Date.now();
    return fn
      .current()
      .then((d) => {
        setDatos(d);
        setError(false);
      })
      .catch((e) => {
        console.error(e);
        setError(true);
      })
      .finally(() => setCargando(false));
  }, []);

  useEffect(() => {
    recargar();
    function alVolver() {
      if (document.visibilityState !== "visible") return;
      if (Date.now() - ultima.current < FRESCO_MS) return;
      recargar();
    }
    document.addEventListener("visibilitychange", alVolver);
    return () => document.removeEventListener("visibilitychange", alVolver);
  }, [recargar]);

  return { datos, cargando, error, recargar };
}
