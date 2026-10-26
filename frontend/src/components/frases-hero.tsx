"use client";

import { useEffect, useState, useSyncExternalStore } from "react";

/**
 * La línea que se escribe sola debajo del título del hero (Edgar, 2026-10-23, con el efecto de funnelchat.com/prueba-gratis: la frase se teclea letra por letra con un cursor,
 * se borra y entra la siguiente). Cada frase es una oración completa.
 *
 * - Empieza con la primera frase ya escrita (el servidor la dibuja entera, y sin JavaScript se lee igual), la sostiene, la borra y sigue con las demás.
 * - El alto no salta: todas las frases ocupan la misma celda de una cuadrícula, invisibles, y la que se teclea va encima, así que la celda mide lo de la frase más larga.
 * - Para quien lee con lector de pantalla el párrafo lleva todas las frases como texto fijo (`sr-only`) y lo animado se esconde (`aria-hidden`).
 * - Con «reducir movimiento» no se teclea ni parpadea: se queda en la primera frase.
 */
const ESCRIBE_MS = 55;
const BORRA_MS = 28;
const SOSTIENE_MS = 1700;
const ENTRE_MS = 250;

const REDUCIR_MOVIMIENTO = "(prefers-reduced-motion: reduce)";

function useMovimientoReducido(): boolean {
  return useSyncExternalStore(
    (alCambiar) => {
      const consulta = window.matchMedia(REDUCIR_MOVIMIENTO);
      consulta.addEventListener("change", alCambiar);
      return () => consulta.removeEventListener("change", alCambiar);
    },
    () => window.matchMedia(REDUCIR_MOVIMIENTO).matches,
    () => false,
  );
}

export function FrasesHero({ frases }: { frases: string[] }) {
  const reducido = useMovimientoReducido();
  const [frase, setFrase] = useState(0);
  const [letras, setLetras] = useState(frases[0].length);
  const [borrando, setBorrando] = useState(false);

  useEffect(() => {
    if (reducido) return;
    const texto = frases[frase];
    let espera: number;
    if (!borrando && letras < texto.length) espera = window.setTimeout(() => setLetras(letras + 1), ESCRIBE_MS);
    else if (!borrando) espera = window.setTimeout(() => setBorrando(true), SOSTIENE_MS);
    else if (letras > 0) espera = window.setTimeout(() => setLetras(letras - 1), BORRA_MS);
    else
      espera = window.setTimeout(() => {
        setBorrando(false);
        setFrase((frase + 1) % frases.length);
      }, ENTRE_MS);
    return () => window.clearTimeout(espera);
  }, [reducido, frases, frase, letras, borrando]);

  const visible = reducido ? frases[0] : frases[frase].slice(0, letras);

  return (
    <>
      <span className="grid text-slate-900" aria-hidden>
        {frases.map((f) => (
          <span key={f} className="invisible col-start-1 row-start-1">
            {f}
          </span>
        ))}
        <span className="col-start-1 row-start-1 justify-self-start px-[0.15em]" style={{ background: "linear-gradient(transparent 74%, var(--color-cyan-300) 74%, var(--color-cyan-300) 94%, transparent 94%)" }}>
          {visible}
          {reducido ? null : <span className="ml-0.5 inline-block h-[0.95em] w-[2px] translate-y-[0.12em] animate-[pulse_1s_steps(2,start)_infinite] bg-cyan-600" />}
        </span>
      </span>
      <span className="sr-only">{frases.join(", ")}</span>
    </>
  );
}
