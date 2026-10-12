"use client";

/**
 * La franja de arriba del Resumen: la foto del día (una por día, de la lista de 174 en `public/atmosferas.json`), el saludo y el número del periodo, grande.
 *
 * Se carga con `ssr: false` (como las gráficas) a propósito: el saludo y la foto dependen de la fecha y la hora de quien mira, y el servidor
 * tiene otra (UTC). Renderizarla en el servidor daría una pantalla que cambia al hidratarse.
 *
 * El número viene ya armado por la pantalla (un renglón por moneda, nunca sumadas): aquí solo se muestra. El primer renglón va grande;
 * si la franquicia vendió en otra moneda, esos renglones van debajo, más chicos.
 */

import { useEffect, useRef, useState } from "react";
import { RiArrowLeftSLine, RiArrowRightDownLine, RiArrowRightSLine, RiArrowRightUpLine } from "@remixicon/react";
import { RESPALDO, cargarFotos, indiceDelDia, ordenDeFotos, saludoDe, srcDe, type Foto } from "@/lib/atmosferas";

const ALTO_DE_LA_FRANJA = 400;
const TOPE_PIXELES = 3840;

/** Los píxeles reales de esta franja (hasta densidad 3, con tope por lado): ni uno de menos, para que se vea nítida. */
function medidas() {
  const densidad = Math.min(window.devicePixelRatio || 1, 3);
  const ancho = Math.min(Math.round(window.innerWidth * densidad), TOPE_PIXELES);
  return { ancho, alto: Math.round(ALTO_DE_LA_FRANJA * densidad) };
}

export default function Franja({
  nombre,
  franquicia,
  periodo,
  lineas,
  cambio,
  cargando,
}: {
  nombre: string;                                  // quien entró; vacío si entró con la puerta de la franquicia
  franquicia: string;
  periodo: string;                                 // «octubre», «2026»…
  lineas: string[];                                // `$284,500 MXN`, un renglón por moneda
  cambio?: { pct: number; contra: string };
  cargando: boolean;
}) {
  const hoy = new Date();
  const [medida] = useState(medidas);
  const [orden, setOrden] = useState<Foto[]>(() => ordenDeFotos(RESPALDO));
  const [desfase, setDesfase] = useState(0);   // cuántas fotos se movió quien mira respecto a la de hoy; al recargar vuelve a la de hoy
  const [cargada, setCargada] = useState(false);
  const inicio = useRef<{ x: number; y: number } | null>(null);
  const ultimoGiro = useRef(0);
  const foto = orden[(((indiceDelDia(orden.length, hoy) + desfase) % orden.length) + orden.length) % orden.length];

  /** Pasa a la siguiente foto (paso 1) o a la anterior (paso -1). */
  const mover = (paso: number) => {
    setDesfase((d) => d + paso);
    setCargada(false);
  };

  // La lista larga, cuando llega, elige la foto de hoy (una por día, siempre la misma ese día); si no carga, vale una de las tres propias.
  useEffect(() => {
    let vivo = true;
    cargarFotos().then((fotos) => {
      if (!vivo || fotos === RESPALDO) return;
      setOrden(ordenDeFotos(fotos));
      setCargada(false);
    });
    return () => {
      vivo = false;
    };
  }, []);

  // La siguiente y la anterior se piden de antemano, para que al deslizar ya estén en el caché.
  useEffect(() => {
    if (orden.length < 2) return;
    const base = indiceDelDia(orden.length, new Date()) + desfase;
    for (const paso of [-1, 1]) {
      new window.Image().src = srcDe(orden[(((base + paso) % orden.length) + orden.length) % orden.length], medida.ancho, medida.alto);
    }
  }, [orden, desfase, medida]);
  const primero = nombre.trim().split(/\s+/)[0];
  const redondo = cambio ? Math.round(cambio.pct) : 0;
  const Flecha = redondo < 0 ? RiArrowRightDownLine : RiArrowRightUpLine;

  return (
    <header
      className="relative h-[340px] w-full overflow-hidden sm:h-[400px]"
      style={{ background: foto.color, touchAction: "pan-y", overscrollBehaviorX: "contain" }}
      // Deslizar con el dedo a la izquierda: la siguiente foto; a la derecha: la anterior. Solo cuenta un gesto claramente horizontal, para no estorbar al scroll de la página.
      onPointerDown={(e) => {
        inicio.current = e.pointerType === "mouse" ? null : { x: e.clientX, y: e.clientY };
      }}
      onPointerUp={(e) => {
        const desde = inicio.current;
        inicio.current = null;
        if (!desde) return;
        const dx = e.clientX - desde.x;
        const dy = e.clientY - desde.y;
        if (Math.abs(dx) >= 50 && Math.abs(dx) > 1.5 * Math.abs(dy)) mover(dx < 0 ? 1 : -1);
      }}
      onPointerCancel={() => {
        inicio.current = null;
      }}
      // El scroll lateral del trackpad (dos dedos); un giro a la vez.
      onWheel={(e) => {
        if (Math.abs(e.deltaX) < 30 || Math.abs(e.deltaX) < 1.5 * Math.abs(e.deltaY) || Date.now() - ultimoGiro.current < 700) return;
        ultimoGiro.current = Date.now();
        mover(e.deltaX > 0 ? 1 : -1);
      }}
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        key={foto.id}
        src={srcDe(foto, medida.ancho, medida.alto)}
        alt=""
        decoding="async"
        onLoad={() => setCargada(true)}
        className={`absolute inset-0 h-full w-full object-cover transition-opacity duration-[1200ms] ease-out motion-reduce:transition-none ${cargada ? "opacity-100" : "opacity-0"}`}
      />
      <div className="absolute inset-0 bg-gradient-to-b from-black/35 via-black/25 to-black/50" />
      <div className="relative mx-auto flex h-full max-w-7xl flex-col items-center justify-center px-4 text-center sm:px-6">
        <p className="text-xs font-medium uppercase tracking-[0.25em] text-white/80">
          {[franquicia, periodo].filter(Boolean).join(" · ")}
        </p>
        <h1 className="mt-3 text-2xl font-light text-white sm:text-3xl" style={{ textShadow: "0 1px 12px rgba(0,0,0,0.35)" }}>
          {primero ? `${saludoDe(hoy)}, ${primero}` : saludoDe(hoy)}
        </h1>
        <p className="mt-6 text-xs font-medium uppercase tracking-[0.25em] text-white/80">Ventas · {periodo}</p>
        {cargando ? (
          <div className="mt-2 h-14 w-64 animate-pulse rounded-md bg-white/20 sm:h-16" />
        ) : lineas.length ? (
          <div className="mt-2 flex flex-col items-center">
            {lineas.map((linea, i) => (
              <p
                key={linea}
                className={`font-semibold tabular-nums tracking-tight text-white ${i === 0 ? "text-5xl sm:text-7xl" : "mt-1 text-2xl sm:text-3xl"}`}
                style={{ textShadow: "0 2px 24px rgba(0,0,0,0.45)" }}
              >
                {linea}
              </p>
            ))}
          </div>
        ) : (
          <p className="mt-2 text-5xl font-semibold text-white sm:text-7xl" style={{ textShadow: "0 2px 24px rgba(0,0,0,0.45)" }}>
            —
          </p>
        )}
        {!cargando && cambio ? (
          <span className="mt-5 inline-flex items-center gap-1.5 rounded-full bg-white/15 px-4 py-1.5 text-sm font-medium text-white backdrop-blur-md">
            <Flecha className="size-4" aria-hidden="true" />
            {redondo > 0 ? "+" : ""}
            {redondo}% · {cambio.contra.charAt(0).toLowerCase() + cambio.contra.slice(1)}
          </span>
        ) : null}
        {!cargando && !lineas.length ? <p className="mt-5 text-sm text-white/80">Todavía no hay ventas en este periodo.</p> : null}
      </div>
      {orden.length > 1 ? (
        <>
          <button
            type="button"
            onClick={() => mover(-1)}
            aria-label="Foto anterior"
            className="absolute left-3 top-1/2 z-10 hidden size-9 -translate-y-1/2 items-center justify-center rounded-full bg-black/25 text-white/90 backdrop-blur-sm transition-colors hover:bg-black/45 md:flex"
          >
            <RiArrowLeftSLine className="size-5" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => mover(1)}
            aria-label="Foto siguiente"
            className="absolute right-3 top-1/2 z-10 hidden size-9 -translate-y-1/2 items-center justify-center rounded-full bg-black/25 text-white/90 backdrop-blur-sm transition-colors hover:bg-black/45 md:flex"
          >
            <RiArrowRightSLine className="size-5" aria-hidden="true" />
          </button>
        </>
      ) : null}
      {foto.autor ? (
        <p className="absolute bottom-2 right-3 z-10 rounded-md bg-black/40 px-2 py-0.5 text-[11px] text-white/80 backdrop-blur-sm">
          Foto:{" "}
          <a href={`${foto.enlace}?utm_source=voyage&utm_medium=referral`} target="_blank" rel="noopener noreferrer" className="underline hover:text-white">
            {foto.autor}
          </a>{" "}
          ·{" "}
          <a href="https://unsplash.com/?utm_source=voyage&utm_medium=referral" target="_blank" rel="noopener noreferrer" className="underline hover:text-white">
            Unsplash
          </a>
        </p>
      ) : null}
    </header>
  );
}
