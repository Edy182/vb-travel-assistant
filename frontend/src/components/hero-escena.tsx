"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Check, FileText, Mic, Volume2, VolumeX } from "lucide-react";
import { VoyageLogo } from "@/components/logo";

/** El clip del hero (un archivo de `frontend/public/landing/`): una agente en la playa revisa su teléfono. Dura 10 s y se reproduce en bucle y sin sonido. */
const VIDEO = "/landing/hero_playa.mp4";
const POSTER = "/landing/hero_playa_poster.jpg";   // el primer fotograma: lo que se ve mientras carga y con «reducir movimiento»
const DURACION = 10;                                // segundos del clip: el reloj de respaldo da la vuelta aquí

/** El color de las burbujas de la persona y del botón Confirmar: el color de la marca (`cyan`, que el tema rosa cambia por rosa; Edgar, 2026-10-23). Para cambiarlo: estas dos líneas. */
const TONO_BURBUJA = "bg-cyan-600/95";
const TONO_BOTON = "bg-cyan-600";

/** Cuándo (en segundos del clip) entra y sale cada pieza de la conversación. Las burbujas salen en la misma escena, como en las películas: no hay una maqueta aparte. */
const MOMENTO = { archivo: 0.7, nota: 1.5, leyendo: 2.5, tarjeta: 4.0, confirmar: 5.6, guardada: 6.0, panel: 6.9, fila: 7.6, fin: 9.6 } as const;

/** El tiempo del clip. Si el video corre, es su `currentTime` (las burbujas siguen al clip aunque se atasque o dé la vuelta); si no corre (ahorro de batería, autoplay bloqueado) un reloj propio da la vuelta cada 10 s, para que la escena no se quede muda. Se actualiza 10 veces por segundo. */
function useTiempoDelClip(video: React.RefObject<HTMLVideoElement | null>, quieto: boolean): number {
  const [t, setT] = useState(0);
  useEffect(() => {
    if (quieto) return;
    const inicio = performance.now();
    let cuadro = 0;
    const paso = () => {
      const v = video.current;
      const corre = v !== null && !v.paused && v.readyState >= 2;
      const segundos = corre ? v.currentTime : ((performance.now() - inicio) / 1000) % DURACION;
      const decima = Math.floor(segundos * 10) / 10;
      setT((anterior) => (anterior === decima ? anterior : decima));
      cuadro = requestAnimationFrame(paso);
    };
    cuadro = requestAnimationFrame(paso);
    return () => cancelAnimationFrame(cuadro);
  }, [video, quieto]);
  return quieto ? MOMENTO.fila + 1 : t;   // con «reducir movimiento»: la escena queda en su último cuadro, el panel con la fila nueva
}

/** Una pieza que entra con un desplazamiento corto y sale con un fundido. */
function Pieza({ visible, className = "", children }: { visible: boolean; className?: string; children: React.ReactNode }) {
  return (
    <div data-visible={visible} className={`translate-y-3 opacity-0 transition duration-500 ease-out data-[visible=true]:translate-y-0 data-[visible=true]:opacity-100 ${className}`}>
      {children}
    </div>
  );
}

/** Una fila de «Viajes recientes» del panel, compacta. La nueva entra desde arriba y se resalta: es la cotización que acaba de confirmarse. */
function FilaPanel({ nombre, destino, monto, estado, visible, nueva = false }: { nombre: string; destino: string; monto: string; estado: "cotizacion" | "pagado" | "pendiente"; visible: boolean; nueva?: boolean }) {
  const insignia = { cotizacion: "bg-cyan-100 text-cyan-800", pagado: "bg-emerald-100 text-emerald-800", pendiente: "bg-amber-100 text-amber-800" }[estado];
  const texto = { cotizacion: "Cotización", pagado: "Pagado", pendiente: "Pendiente" }[estado];
  const iniciales = nombre.split(" ").map((parte) => parte[0]).slice(0, 2).join("");
  return (
    <li
      data-visible={visible}
      className={`flex -translate-y-3 items-center gap-2 rounded-lg border px-2 py-1.5 opacity-0 transition duration-500 ease-out data-[visible=true]:translate-y-0 data-[visible=true]:opacity-100 ${nueva ? "border-cyan-300 bg-cyan-50/70 ring-1 ring-cyan-200" : "border-slate-200/80 bg-white/90"}`}
    >
      <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[10px] font-medium text-slate-600">{iniciales}</span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[12px] font-medium text-slate-900">{nombre}</span>
        <span className="block truncate text-[10px] text-slate-500">{destino}</span>
      </span>
      <span className="text-right">
        <span className="block text-[11px] font-medium text-slate-900">{monto}</span>
        <span className={`inline-block rounded-full px-1.5 py-px text-[9px] font-medium ${insignia}`}>{texto}</span>
      </span>
    </li>
  );
}

const REDUCIR_MOVIMIENTO = "(prefers-reduced-motion: reduce)";

/** Si la persona pidió «reducir movimiento»: sin video ni burbujas que se muevan. En el servidor no se sabe, y se dibuja con movimiento. */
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

export function HeroEscena() {
  const video = useRef<HTMLVideoElement | null>(null);
  const escena = useRef<HTMLDivElement | null>(null);
  const [escala, setEscala] = useState(1);   // en un celular la escena se achica para que quepa entera sin bajar: lo que va encima se achica en la misma proporción (se diseñó para 350 px de ancho)
  const reducido = useMovimientoReducido();

  const [sonido, setSonido] = useState(false);
  const alternarSonido = () => {
    const v = video.current;
    if (!v) return;
    v.muted = !v.muted;   // el estado es el del propio video, no una copia: si estaba sonando se silencia y si no, suena (un toque de la persona es lo que el navegador exige para dejar sonar un video)
    v.volume = 0.7;
    setSonido(!v.muted);
    // En el teléfono el video puede no haber arrancado solo (ahorro de batería o de datos lo impiden): el toque que activa el sonido también lo arranca, y si el navegador no lo deja, el botón vuelve a mostrar que sigue en silencio.
    if (!v.muted && v.paused) v.play().catch(() => { v.muted = true; setSonido(false); });
  };

  useEffect(() => {
    const el = escena.current;
    if (!el) return;
    const medir = () => setEscala(el.clientWidth > 0 && el.clientWidth < 350 ? el.clientWidth / 350 : 1);
    medir();
    const observador = new ResizeObserver(medir);
    observador.observe(el);
    return () => observador.disconnect();
  }, []);

  const t = useTiempoDelClip(video, reducido);
  const chat = t >= MOMENTO.archivo && t < MOMENTO.tarjeta - 0.3;
  const tarjeta = t >= MOMENTO.tarjeta && t < MOMENTO.panel;
  const confirmada = t >= MOMENTO.confirmar && t < MOMENTO.panel;
  const panel = t >= MOMENTO.panel && t < MOMENTO.fin;
  const filaNueva = panel && t >= MOMENTO.fila;

  return (
    <div className="mx-auto w-full max-w-xl max-sm:w-[min(100%,max(14rem,calc(100svh-22rem)))] [--alto:min(calc(100svh-12rem),44rem)] lg:mx-0 lg:ml-auto lg:w-fit lg:max-w-none">
      <div
        ref={escena}
        className="relative aspect-square overflow-hidden rounded-[2rem] border border-slate-200/80 shadow-[0_30px_70px_rgba(0,0,0,0.12)] sm:rounded-[2.5rem] lg:aspect-auto lg:h-[var(--alto)] lg:w-[calc(var(--alto)*0.8)]"
        role="img"
        aria-label="Ejemplo: una agente de viajes en la playa reenvía un PDF y una nota de voz por WhatsApp; Voyage los lee, propone la cotización y ella la confirma."
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={POSTER} alt="" aria-hidden className={`absolute inset-0 size-full object-cover ${reducido ? "" : "hidden"}`} fetchPriority="high" />
        {reducido ? null : <video ref={video} src={VIDEO} poster={POSTER} autoPlay muted loop playsInline preload="auto" aria-hidden className="absolute inset-0 size-full object-cover" />}

        {reducido ? null : (
          <button
            type="button"
            onClick={alternarSonido}
            aria-pressed={sonido}
            aria-label={sonido ? "Silenciar el video" : "Activar el sonido del video"}
            className="absolute bottom-3 left-3 flex size-9 items-center justify-center rounded-full bg-black/45 text-white backdrop-blur-sm transition hover:bg-black/60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
          >
            {sonido ? <Volume2 className="size-4" aria-hidden /> : <VolumeX className="size-4" aria-hidden />}
          </button>
        )}

        {/* Las burbujas: a la derecha, sobre el mar, junto a la agente. */}
        <div
          className="pointer-events-none absolute right-3 top-[14%] w-[56%] max-w-[17rem] text-[13px] leading-tight sm:right-4 sm:w-[54%]"
          style={escala < 1 ? { width: 196, maxWidth: "none", right: 12 * escala, transform: `scale(${escala})`, transformOrigin: "top right" } : undefined}
          aria-hidden
        >
          <div className="relative">
            <div className={`flex flex-col items-end gap-2 transition-opacity duration-300 ${chat ? "opacity-100" : "opacity-0"}`}>
              <Pieza visible={chat && t >= MOMENTO.archivo} className={`flex w-fit items-center gap-2 rounded-2xl rounded-br-sm ${TONO_BURBUJA} px-3.5 py-2.5 text-white shadow-lg backdrop-blur-sm`}>
                <FileText className="size-4 shrink-0" />
                Cotizacion_Cancun.pdf
              </Pieza>
              <Pieza visible={chat && t >= MOMENTO.nota} className={`flex w-fit items-center gap-2.5 rounded-2xl rounded-br-sm ${TONO_BURBUJA} px-3.5 py-2.5 text-white shadow-lg backdrop-blur-sm`}>
                <Mic className="size-4 shrink-0" />
                <span className="flex items-center gap-0.5">
                  {[8, 14, 10, 18, 12, 20, 9, 16, 11, 7].map((alto, i) => (
                    <span key={i} className="w-0.5 rounded-full bg-white/80" style={{ height: alto }} />
                  ))}
                </span>
                <span className="text-xs">0:12</span>
              </Pieza>
              <Pieza visible={chat && t >= MOMENTO.leyendo} className="flex w-fit items-center gap-2 self-start rounded-2xl rounded-bl-sm bg-white/90 px-3.5 py-2.5 text-slate-700 shadow-lg backdrop-blur-sm">
                <span className="relative flex size-2">
                  <span className="absolute inline-flex size-full animate-ping rounded-full bg-cyan-500/60" />
                  <span className="relative inline-flex size-2 rounded-full bg-cyan-500" />
                </span>
                Voyage está leyendo…
              </Pieza>
            </div>

            <Pieza visible={tarjeta} className="absolute inset-x-0 top-0 rounded-2xl border border-white/60 bg-white/75 p-3.5 shadow-xl backdrop-blur-xl">
              <p className="text-[11px] font-medium text-slate-500">¿La registro así?</p>
              <p className="mt-2 font-mono text-[10px] uppercase tracking-[.16em] text-slate-500">Cotización</p>
              <dl className="mt-2 space-y-1.5">
                <div className="flex justify-between gap-3"><dt className="text-slate-500">Cliente</dt><dd className="font-medium text-slate-900">Abel Blanco</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-slate-500">Destino</dt><dd className="font-medium text-slate-900">Cancún</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-slate-500">Monto</dt><dd className="font-medium text-slate-900">$45,000 MXN</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-slate-500">Comisión</dt><dd className="font-medium text-slate-900">$4,500 MXN</dd></div>
              </dl>
              <div className="relative mt-3 h-9">
                <div className={`absolute inset-0 flex gap-2 transition-opacity duration-300 ${confirmada ? "opacity-0" : "opacity-100"}`}>
                  <span className={`flex flex-1 items-center justify-center rounded-lg ${TONO_BOTON} text-xs font-semibold text-white transition-transform duration-200 ${t >= MOMENTO.confirmar - 0.3 && !confirmada ? "scale-95" : ""}`}>Confirmar</span>
                  <span className="flex flex-1 items-center justify-center rounded-lg border border-slate-300 bg-white text-xs font-medium text-slate-700">Corregir</span>
                </div>
                <div className={`absolute inset-0 flex items-center justify-center gap-2 rounded-lg bg-emerald-100 text-xs font-semibold text-emerald-800 transition-opacity duration-300 ${confirmada ? "opacity-100" : "opacity-0"}`}>
                  <Check className="size-4" /> Guardada en el panel
                </div>
              </div>
            </Pieza>

            <Pieza visible={panel} className="absolute inset-x-0 top-0 rounded-2xl border border-white/60 bg-white/80 p-3 shadow-xl backdrop-blur-xl">
              <div className="flex items-center gap-2 border-b border-slate-200/70 pb-2">
                <VoyageLogo size={20} className="marca-brujula text-cyan-500" />
                <p className="text-[11px] font-semibold text-slate-900">Voyage · Panel</p>
              </div>
              <div className="mt-2 flex items-end justify-between gap-2">
                <div>
                  <p className="font-mono text-[9px] uppercase tracking-[.16em] text-slate-500">Comisión</p>
                  <p className="text-base font-semibold tracking-tight text-slate-950">$16,700</p>
                  <p className="text-[10px] text-emerald-700">↗ +18% vs mes pasado</p>
                </div>
                <svg viewBox="0 0 100 30" className="h-7 w-14 shrink-0" fill="none">
                  <polyline points="0,26 18,20 36,22 54,12 72,15 100,3" className="stroke-emerald-600" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </div>
              <p className="mb-1.5 mt-2.5 font-mono text-[9px] uppercase tracking-[.16em] text-slate-500">Viajes recientes</p>
              <ul className="space-y-1.5">
                <FilaPanel nombre="Abel Blanco" destino="Cancún" monto="$45,000" estado="cotizacion" visible={filaNueva} nueva />
                <FilaPanel nombre="Diego Ríos" destino="Los Cabos" monto="$62,000" estado="pagado" visible />
                <FilaPanel nombre="Carmen Ortega" destino="Mérida" monto="$31,000" estado="pendiente" visible />
              </ul>
            </Pieza>
          </div>
        </div>
      </div>
      <p className="mt-4 text-center text-xs text-slate-500">Ejemplo con datos ficticios</p>
    </div>
  );
}
