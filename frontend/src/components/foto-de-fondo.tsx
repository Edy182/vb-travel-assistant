"use client";

/**
 * La foto que va detrás de todo el panel y que cambia sola cada `INTERVALO_MS`. Se pone una vez, en `dashboard-shell.tsx`, para que no se
 * reinicie al cambiar de pantalla.
 *
 * Es una capa fija del tamaño de la ventana, por debajo del menú y del contenido. Hay dos «casillas» de imagen: la que se ve y la que espera.
 * La siguiente foto se carga en la casilla que espera y solo cuando terminó de cargar se hace el cruce de opacidad, así que no hay parpadeo ni
 * foto a medias aunque la red sea lenta; si una foto no carga, se salta. Con «reducir movimiento» activado en el sistema no rota, y con la
 * pestaña oculta tampoco (no se gastan datos en fotos que nadie ve).
 *
 * Dónde empieza: la lista se baraja con la fecha (un orden distinto cada día) y se entra a ella por el reloj, no por el principio: cada
 * recarga cae en otro punto y no se ven siempre las mismas primeras fotos. Las fotos se piden al tamaño de esta pantalla (`srcDe`).
 *
 * También publica el acento (botones, menú activo) según el tono de la foto que se ve: `lib/acento.ts`.
 *
 * Se carga con `ssr: false`: el orden depende de la fecha de quien mira. Los créditos del fotógrafo van abajo a la derecha: los términos de
 * Unsplash piden mostrarlos. El velo de encima cambia con el vidrio: oscuro para el vidrio oscuro, blanco lechoso para el claro.
 */

import { useEffect, useRef, useState } from "react";
import { INTERVALO_MS, RESPALDO, cargarFotos, ordenDelDia, posicionDelReloj, srcDe, type Foto } from "@/lib/atmosferas";
import { aplicarAcento, quitarAcento } from "@/lib/acento";
import { useTema } from "@/lib/tema";
import { cx } from "@/lib/tremor";

const TOPE_PIXELES = 2560;

/** Los píxeles reales de esta pantalla (con tope, y con la densidad limitada a 2: a 3 no se nota y pesa el doble). */
function medidas() {
  const densidad = Math.min(window.devicePixelRatio || 1, 2);
  let ancho = Math.round(window.innerWidth * densidad);
  let alto = Math.round(window.innerHeight * densidad);
  const escala = TOPE_PIXELES / Math.max(ancho, alto);
  if (escala < 1) {
    ancho = Math.round(ancho * escala);
    alto = Math.round(alto * escala);
  }
  return { ancho, alto };
}

export default function FotoDeFondo() {
  const tema = useTema();
  const [medida] = useState(medidas);
  const [orden, setOrden] = useState<Foto[]>(() => ordenDelDia(RESPALDO, new Date()));
  const posicion = useRef(posicionDelReloj(orden.length));   // la foto de `orden` que se ve
  const [casillas, setCasillas] = useState<[Foto, Foto]>(() => [orden[posicion.current], orden[(posicion.current + 1) % orden.length]]);
  const [visible, setVisible] = useState<0 | 1>(0);
  const esperando = useRef<0 | 1 | null>(null);   // la casilla que está cargando la siguiente

  // La lista larga, cuando llega, reemplaza a las tres de respaldo (la foto que ya se ve no se toca).
  useEffect(() => {
    let vivo = true;
    cargarFotos().then((fotos) => {
      if (!vivo || fotos === RESPALDO) return;
      const nuevo = ordenDelDia(fotos, new Date());
      setOrden(nuevo);
      posicion.current = posicionDelReloj(nuevo.length);
      const foto = nuevo[posicion.current];
      setCasillas((c) => (visible === 0 ? [foto, c[1]] : [c[0], foto]));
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
      if (document.hidden || esperando.current !== null) return;   // pestaña oculta, o la anterior todavía no termina de cargar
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

  // El acento sigue a la foto que se ve (y al vidrio); al salir del panel vuelve el rosa de la marca.
  useEffect(() => {
    aplicarAcento(enPantalla.tono, tema);
  }, [enPantalla, tema]);
  useEffect(() => quitarAcento, []);

  return (
    <>
      <div aria-hidden="true" className="pointer-events-none fixed inset-0 z-0 overflow-hidden" style={{ background: enPantalla.color }}>
        {casillas.map((foto, i) => (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            key={i}
            src={srcDe(foto, medida.ancho, medida.alto)}
            alt=""
            decoding="async"
            onLoad={() => alCargar(i as 0 | 1)}
            onError={() => alFallar(i as 0 | 1)}
            className={cx("absolute inset-0 h-full w-full object-cover transition-opacity duration-[1500ms] ease-in-out motion-reduce:transition-none", i === visible ? "opacity-100" : "opacity-0")}
          />
        ))}
        <div
          className={cx(
            "absolute inset-0 bg-gradient-to-b",
            tema === "oscuro" ? "from-black/50 via-black/40 to-black/60" : "from-white/55 via-white/45 to-white/65"
          )}
        />
      </div>
      {enPantalla.autor ? (
        <p
          className={cx(
            "fixed bottom-2 right-3 z-20 text-[11px] max-md:rounded-md max-md:px-2 max-md:py-0.5",   // en el celular va en una pastilla: si no, se pierde sobre el contenido
            tema === "oscuro" ? "text-white/70 [text-shadow:0_1px_3px_rgba(0,0,0,0.6)] max-md:bg-black/75 max-md:backdrop-blur-sm" : "text-gray-800 max-md:bg-white/85 max-md:backdrop-blur-sm"
          )}
        >
          Foto:{" "}
          <a href={`${enPantalla.enlace}?utm_source=voyage&utm_medium=referral`} target="_blank" rel="noopener noreferrer" className="underline hover:opacity-80">
            {enPantalla.autor}
          </a>{" "}
          ·{" "}
          <a href="https://unsplash.com/?utm_source=voyage&utm_medium=referral" target="_blank" rel="noopener noreferrer" className="underline hover:opacity-80">
            Unsplash
          </a>
        </p>
      ) : null}
    </>
  );
}
