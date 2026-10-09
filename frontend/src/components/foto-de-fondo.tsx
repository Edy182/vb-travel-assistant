"use client";

/**
 * La foto que va detrás de todo el panel y que cambia sola cada `INTERVALO_MS`. Se pone una vez, en `dashboard-shell.tsx`, para que no se
 * reinicie al cambiar de pantalla.
 *
 * Es una capa fija del tamaño de la ventana, por debajo del menú y del contenido. Hay dos «casillas» de imagen: la que se ve y la que espera.
 * La siguiente foto se carga en la casilla que espera y solo cuando terminó de cargar se hace el cruce de opacidad, así que no hay parpadeo ni
 * foto a medias aunque la red sea lenta; si una foto no carga, se salta. Con «reducir movimiento» activado en el sistema no rota.
 *
 * Se carga con `ssr: false`: el orden de las fotos depende de la fecha de quien mira. Los créditos del fotógrafo van abajo a la derecha: los
 * términos de Unsplash piden mostrarlos.
 */

import { useEffect, useRef, useState } from "react";
import { INTERVALO_MS, RESPALDO, cargarFotos, ordenDelDia, type Foto } from "@/lib/atmosferas";
import { cx } from "@/lib/tremor";

export default function FotoDeFondo() {
  const [orden, setOrden] = useState<Foto[]>(() => ordenDelDia(RESPALDO, new Date()));
  const [casillas, setCasillas] = useState<[Foto, Foto]>(() => [orden[0], orden[1 % orden.length]]);
  const [visible, setVisible] = useState<0 | 1>(0);
  const posicion = useRef(0);          // la foto de `orden` que se ve
  const esperando = useRef<0 | 1 | null>(null);   // la casilla que está cargando la siguiente

  // La lista larga, cuando llega, reemplaza a las tres de respaldo (la foto que ya se ve no se toca).
  useEffect(() => {
    let vivo = true;
    cargarFotos().then((fotos) => {
      if (!vivo || fotos === RESPALDO) return;
      const nuevo = ordenDelDia(fotos, new Date());
      setOrden(nuevo);
      posicion.current = 0;
      setCasillas((c) => (visible === 0 ? [nuevo[0], c[1]] : [c[0], nuevo[0]]));
    });
    return () => {
      vivo = false;
    };
    // Solo al montar: la lista no cambia mientras la pantalla está abierta.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || orden.length < 2) return;
    const reloj = window.setInterval(() => {
      if (esperando.current !== null) return;   // la anterior todavía no termina de cargar
      const oculta: 0 | 1 = visible === 0 ? 1 : 0;
      posicion.current = (posicion.current + 1) % orden.length;
      esperando.current = oculta;
      setCasillas((c) => (oculta === 0 ? [orden[posicion.current], c[1]] : [c[0], orden[posicion.current]]));
    }, INTERVALO_MS);
    return () => window.clearInterval(reloj);
  }, [orden, visible]);

  const alCargar = (casilla: 0 | 1) => {
    if (esperando.current === casilla) {
      esperando.current = null;
      setVisible(casilla);
    }
  };
  const alFallar = (casilla: 0 | 1) => {
    if (esperando.current === casilla) esperando.current = null;   // se queda la foto que se ve; la siguiente vuelta prueba con otra
  };

  const enPantalla = casillas[visible];
  return (
    <>
      <div aria-hidden="true" className="pointer-events-none fixed inset-0 z-0 overflow-hidden" style={{ background: enPantalla.color }}>
        {casillas.map((foto, i) => (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            key={i}
            src={foto.src}
            alt=""
            decoding="async"
            onLoad={() => alCargar(i as 0 | 1)}
            onError={() => alFallar(i as 0 | 1)}
            className={cx("absolute inset-0 h-full w-full object-cover transition-opacity duration-[2500ms] ease-in-out motion-reduce:transition-none", i === visible ? "opacity-100" : "opacity-0")}
          />
        ))}
        <div className="absolute inset-0 bg-gradient-to-b from-black/45 via-black/35 to-black/55" />
      </div>
      {enPantalla.autor ? (
        <p className="fixed bottom-2 right-3 z-20 text-[11px] text-white/60 [text-shadow:0_1px_3px_rgba(0,0,0,0.6)]">
          Foto:{" "}
          <a href={`${enPantalla.enlace}?utm_source=voyage&utm_medium=referral`} target="_blank" rel="noopener noreferrer" className="underline hover:text-white">
            {enPantalla.autor}
          </a>{" "}
          ·{" "}
          <a href="https://unsplash.com/?utm_source=voyage&utm_medium=referral" target="_blank" rel="noopener noreferrer" className="underline hover:text-white">
            Unsplash
          </a>
        </p>
      ) : null}
    </>
  );
}
