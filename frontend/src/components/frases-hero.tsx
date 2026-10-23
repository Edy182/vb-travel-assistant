"use client";

import { useEffect, useState } from "react";

/**
 * Las frases que cambian en el título del hero (Edgar, 2026-10-23): «El asistente inteligente que, desde WhatsApp y en segundos, …» y la frase de turno.
 *
 * Todas las frases ocupan la misma celda de una cuadrícula y solo cambia cuál se ve, así que el título mide siempre lo de la frase más larga y la página no salta.
 * Para quien lee con lector de pantalla el título lleva todas las frases como texto fijo (`sr-only`) y las animadas se esconden (`aria-hidden`).
 * Con «reducir movimiento» no gira: se queda en la primera.
 */
export function FrasesHero({ frases, cadaMs = 3200 }: { frases: string[]; cadaMs?: number }) {
  const [indice, setIndice] = useState(0);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const reloj = window.setInterval(() => setIndice((i) => (i + 1) % frases.length), cadaMs);
    return () => window.clearInterval(reloj);
  }, [frases.length, cadaMs]);

  return (
    <>
      <span className="grid text-indigo-400" aria-hidden>
        {frases.map((frase, i) => (
          <span key={frase} className={`col-start-1 row-start-1 transition duration-500 ease-out ${i === indice ? "translate-y-0 opacity-100" : "translate-y-2 opacity-0"}`}>
            {frase}
          </span>
        ))}
      </span>
      <span className="sr-only">{frases.join(", ")}</span>
    </>
  );
}
