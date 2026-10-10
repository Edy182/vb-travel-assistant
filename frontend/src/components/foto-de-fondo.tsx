"use client";

/**
 * La foto que va detrás de todo el panel: una por día (`fotoDelDia`), a la resolución real de la pantalla. Se pone una vez, en `dashboard-shell.tsx`
 * (y en el login), para que no se reinicie al cambiar de pantalla.
 *
 * Es una capa fija del tamaño de la ventana, por debajo del menú y del contenido. La foto entra con un fundido cuando termina de cargar, así que
 * nunca se ve a medias; mientras carga se ve su color dominante. Si la lista larga no carga, vale una de las tres propias.
 *
 * También publica el acento (logo, botones, menú activo, gráficas) según el tono de la foto del día: `lib/acento.ts`. El velo de encima cambia con
 * el vidrio: oscuro para el vidrio oscuro, blanco lechoso para el claro. Los créditos del fotógrafo van abajo a la derecha: los términos de
 * Unsplash piden mostrarlos.
 *
 * Se carga con `ssr: false`: qué día es depende de quien mira.
 */

import { useEffect, useState } from "react";
import { aplicarAcento, quitarAcento } from "@/lib/acento";
import { RESPALDO, cargarFotos, fotoDelDia, srcDe, type Foto } from "@/lib/atmosferas";
import { useTema } from "@/lib/tema";
import { cx } from "@/lib/tremor";

const TOPE_PIXELES = 3840;

/** Los píxeles reales de esta pantalla (hasta densidad 3, con tope por lado): ni uno de menos, para que se vea nítida. */
function medidas() {
  const densidad = Math.min(window.devicePixelRatio || 1, 3);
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
  const [foto, setFoto] = useState<Foto>(() => fotoDelDia(RESPALDO, new Date()));
  const [cargada, setCargada] = useState(false);

  // La lista larga, cuando llega, elige la foto de hoy (si es otra que la de respaldo, vuelve a entrar con su fundido).
  useEffect(() => {
    let vivo = true;
    cargarFotos().then((fotos) => {
      if (!vivo || fotos === RESPALDO) return;
      setFoto(fotoDelDia(fotos, new Date()));
      setCargada(false);
    });
    return () => {
      vivo = false;
    };
  }, []);

  // El acento sigue a la foto (y al vidrio); al salir del panel vuelve el rosa de la marca.
  useEffect(() => {
    aplicarAcento(foto.tono, tema);
  }, [foto, tema]);
  useEffect(() => quitarAcento, []);

  return (
    <>
      <div aria-hidden="true" className="pointer-events-none fixed inset-0 z-0 overflow-hidden" style={{ background: foto.color }}>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          key={foto.id}
          src={srcDe(foto, medida.ancho, medida.alto)}
          alt=""
          decoding="async"
          onLoad={() => setCargada(true)}
          className={cx("absolute inset-0 h-full w-full object-cover transition-opacity duration-[1200ms] ease-out motion-reduce:transition-none", cargada ? "opacity-100" : "opacity-0")}
        />
        <div
          className={cx(
            "absolute inset-0 bg-gradient-to-b",
            tema === "oscuro" ? "from-black/50 via-black/40 to-black/60" : "from-white/55 via-white/45 to-white/65"
          )}
        />
      </div>
      {foto.autor ? (
        <p
          className={cx(
            "fixed bottom-2 right-3 z-20 text-[11px] max-md:rounded-md max-md:px-2 max-md:py-0.5",   // en el celular va en una pastilla: si no, se pierde sobre el contenido
            tema === "oscuro" ? "text-white/70 [text-shadow:0_1px_3px_rgba(0,0,0,0.6)] max-md:bg-black/75 max-md:backdrop-blur-sm" : "text-gray-800 max-md:bg-white/85 max-md:backdrop-blur-sm"
          )}
        >
          Foto:{" "}
          <a href={`${foto.enlace}?utm_source=voyage&utm_medium=referral`} target="_blank" rel="noopener noreferrer" className="underline hover:opacity-80">
            {foto.autor}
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
