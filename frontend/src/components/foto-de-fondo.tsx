"use client";

/**
 * La foto que va detrás de todo el Resumen, y que cambia sola cada `INTERVALO_MS`.
 *
 * Es una capa pegajosa del alto de la pantalla (`sticky` + `h-screen`, y un margen negativo del mismo alto para que no empuje el contenido):
 * la foto se queda quieta mientras el contenido se desplaza encima, y solo cubre la columna de contenido, no el menú. El contenido va en
 * tarjetas blancas con su propio fondo, así que lo que se lee no depende de la foto.
 *
 * Las tres fotos están montadas a la vez y el cambio es un cruce de opacidad (sin parpadeo ni espera de carga). Con «reducir movimiento»
 * activado en el sistema no rota: se queda con la del día. Se carga con `ssr: false` porque la foto del día depende de la fecha de quien mira.
 */

import Image from "next/image";
import { useEffect, useState } from "react";
import { ATMOSFERAS, INTERVALO_MS, indiceDe } from "@/lib/atmosferas";
import { cx } from "@/lib/tremor";

export default function FotoDeFondo() {
  const [actual, setActual] = useState(() => indiceDe(new Date()));

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const reloj = window.setInterval(() => setActual((i) => (i + 1) % ATMOSFERAS.length), INTERVALO_MS);
    return () => window.clearInterval(reloj);
  }, []);

  return (
    <div aria-hidden="true" className="pointer-events-none sticky top-0 z-0 -mb-[100vh] h-screen overflow-hidden bg-slate-900">
      {ATMOSFERAS.map((a, i) => (
        <Image
          key={a.id}
          src={a.imagen}
          alt=""
          fill
          sizes="100vw"
          loading="eager"
          className={cx("object-cover transition-opacity duration-[2500ms] ease-in-out motion-reduce:transition-none", i === actual ? "opacity-100" : "opacity-0")}
        />
      ))}
      <div className="absolute inset-0 bg-gradient-to-b from-black/45 via-black/35 to-black/55" />
    </div>
  );
}
