/**
 * La página pública de Voyage (2026-10-18, Edgar: nombre «Voyage», sin precios por ahora, videos hechos con IA).
 *
 * La idea (Edgar, 2026-10-18): las agencias ya trabajan en WhatsApp y su CRM vive aparte, así que los datos quedan regados y las ventas se pierden enterradas en los chats. Voyage es el
 * CRM que se llena solo a partir de cómo ya trabajan: «El CRM que se llena solo, desde WhatsApp» y «Que nada se pierda en el chat». Antes registrar era llenar campo por campo en la
 * computadora; si no había tiempo, no había registro ni CRM.
 *
 * Voz: frases cortas y español natural, enfocadas en el alivio del agente, sin «capturar» ni «flujos de trabajo».
 * Cinco bloques (más el encabezado y el pie): hero, antes y ahora (con las formas de reenviar), cuadrícula del producto, control y cierre.
 *
 * Todo lo que dice sale de lo que el producto hace hoy. Por eso NO hay: cifras de uso o de ahorro de tiempo (no se han medido), «prueba gratis», precios
 * (no están decididos), PDFs de cotización (Voyage no los genera) ni avisos automáticos a clientes (los mensajes de WhatsApp del panel salen ya escritos
 * y los envía la persona). Los datos de las miniaturas son de ejemplo y la página lo dice.
 *
 * Dos cosas se llenan sin tocar el diseño, arriba en este archivo:
 * - `VIDEOS`: la ruta del video de la sección «Míralo en acción», un archivo en `frontend/public/landing/`. Sin ruta, esa sección no aparece (nunca un cuadro vacío que diga «próximamente»).
 *   El hero ya no lleva video: es una simulación hecha con código (vectorial y nítida), en bucle (`hero-*` en `globals.css`).
 * - `CONTACTO_HREF`: a dónde lleva «Solicitar demostración» (un enlace de WhatsApp o un `mailto:`). Sin él, el botón no se muestra.
 *
 * Es un componente de servidor. `globals.css` deja la raíz al 62.5% (la escala del panel); aquí la clase `landing-raiz` la devuelve al 100% para toda la
 * página, así que las medidas de Tailwind (letra, espacios, anchos) son las normales. Las animaciones son solo CSS.
 */

import Link from "next/link";
import {
  ArrowRight,
  Bell,
  Check,
  ClipboardPaste,
  FileText,
  Image as ImagenIcono,
  Link2,
  MessageCircle,
  Mic,
  Plane,
  Receipt,
  ShieldCheck,
  Users,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import { MarcaVoyage, VoyageLogo } from "@/components/logo";
import { SelectorDeTema } from "@/components/tema";

const VIDEOS: { demo: string | null } = { demo: null };
const CONTACTO_HREF: string | null = "https://wa.me/525518542255?text=" + encodeURIComponent("Hola, quiero ver una demostración de Voyage");   // el WhatsApp de Edgar (2026-10-18)

const FORMAS: { icono: LucideIcon; texto: string }[] = [
  { icono: ClipboardPaste, texto: "Mensaje de texto" },
  { icono: Mic, texto: "Nota de voz" },
  { icono: MessageCircle, texto: "Chat exportado" },
  { icono: FileText, texto: "PDF" },
  { icono: ImagenIcono, texto: "Captura" },
  { icono: Link2, texto: "Enlace" },
];

const SECCION = "mx-auto max-w-6xl px-5 py-20 md:py-32";
const TITULO = "max-w-2xl text-3xl font-semibold tracking-tight text-slate-900 sm:text-4xl";
const BOTON_PRIMARIO = "inline-flex min-h-12 items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-blue-600 px-6 text-base font-semibold text-white shadow-[0_10px_30px_rgba(6,182,212,0.28)] transition hover:brightness-110";
const BOTON_SECUNDARIO = "inline-flex min-h-12 items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-6 text-base font-semibold text-slate-800 transition hover:bg-slate-50";
const TARJETA = "rounded-3xl border border-slate-200/80 bg-white shadow-[0_20px_50px_rgba(0,0,0,0.07)]";

function Video({ src, className }: { src: string; className?: string }) {
  return <video src={src} autoPlay muted loop playsInline preload="metadata" className={className} />;
}

function BotonDemo({ className }: { className: string }) {
  if (!CONTACTO_HREF) return null;
  return (
    <a href={CONTACTO_HREF} className={className}>
      Solicitar demostración <ArrowRight className="size-4" aria-hidden />
    </a>
  );
}

/**
 * El hero: la simulación del flujo de Voyage, en bucle y hecha con código (nítida en cualquier pantalla, sin imágenes ni video).
 * 1) Llegan un PDF y una nota de voz reenviados. 2) Un barrido cian simula la lectura. 3) Aparece la propuesta con los datos y se confirma.
 * 4) La tarjeta entra a la lista de viajes del CRM, donde aparece como una fila nueva.
 * Los tiempos están en `globals.css` (`hero-*`, ciclo de 12 s); con «reducir movimiento» se ve solo la lista con la fila nueva. Los datos son ficticios y la maqueta lo dice.
 */
function CabeceraMaqueta({ subtitulo }: { subtitulo: string }) {
  return (
    <div className="mb-4 flex items-center gap-2.5 border-b border-slate-200/80 pb-3">
      <VoyageLogo size={30} className="marca-brujula text-cyan-500" />
      <div>
        <p className="text-sm font-semibold text-slate-900">Voyage</p>
        <p className="text-xs text-slate-500">{subtitulo}</p>
      </div>
    </div>
  );
}

function FilaViaje({ nombre, destino, monto, estado, nueva = false }: { nombre: string; destino: string; monto: string; estado: "cotizacion" | "pagado" | "pendiente"; nueva?: boolean }) {
  const insignia = {
    cotizacion: "bg-cyan-50 text-cyan-700",
    pagado: "bg-emerald-50 text-emerald-700",
    pendiente: "bg-amber-50 text-amber-700",
  }[estado];
  const texto = { cotizacion: "Cotización", pagado: "Pagado", pendiente: "Pendiente" }[estado];
  const iniciales = nombre.split(" ").map((p) => p[0]).slice(0, 2).join("");
  return (
    <li className={`${nueva ? "hero-fila-nueva border-cyan-300 bg-cyan-50/60 ring-1 ring-cyan-200" : "border-slate-200/80 bg-white"} flex items-center gap-3 rounded-xl border px-3 py-2.5 text-sm`}>
      <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-slate-100 text-xs font-medium text-slate-600">{iniciales}</span>
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium text-slate-900">{nombre}</span>
        <span className="block truncate text-xs text-slate-500">{destino}</span>
      </span>
      <span className="text-right">
        <span className="block text-xs font-medium text-slate-900">{monto}</span>
        <span className={`mt-0.5 inline-block rounded-full px-2 py-0.5 text-[11px] font-medium ${insignia}`}>{texto}</span>
      </span>
    </li>
  );
}

function MaquetaHero({ cristal = false }: { cristal?: boolean }) {
  const barras = [8, 14, 10, 18, 12, 20, 9, 16, 11, 7];
  return (
    <div className="hero-sim relative mx-auto w-full max-w-md">
      <div
        className={`rounded-[2.5rem] border p-3 shadow-[0_30px_70px_rgba(0,0,0,0.10)] ${cristal ? "border-white/60 bg-white/65 backdrop-blur-xl" : "border-slate-200/80 bg-white"}`}
        role="img"
        aria-label="Ejemplo: Voyage lee un PDF y una nota de voz reenviados por WhatsApp, propone la cotización, se confirma y queda como una fila nueva en la lista de viajes del CRM."
      >
        <div className={`relative overflow-hidden rounded-[2rem] ${cristal ? "h-[27rem] bg-white/40" : "h-[30rem] bg-slate-50"}`}>
          <div className="hero-etapa-chat absolute inset-0 p-4">
            <CabeceraMaqueta subtitulo="asistente de la agencia" />
            <div className="space-y-3 text-sm">
              <div className="hero-b1 ml-auto flex w-fit max-w-[85%] items-center gap-2 rounded-2xl rounded-br-sm bg-cyan-600 px-3.5 py-2.5 text-white">
                <FileText className="size-4 shrink-0" aria-hidden />
                Cotizacion_Cancun.pdf
              </div>
              <div className="hero-b2 ml-auto flex w-fit items-center gap-2.5 rounded-2xl rounded-br-sm bg-cyan-600 px-3.5 py-2.5 text-white">
                <Mic className="size-4 shrink-0" aria-hidden />
                <span className="flex items-center gap-0.5" aria-hidden>
                  {barras.map((alto, i) => (
                    <span key={i} className="w-0.5 rounded-full bg-white/80" style={{ height: alto }} />
                  ))}
                </span>
                <span className="text-xs">0:12</span>
              </div>
              <div className="hero-leyendo flex w-fit items-center gap-2 rounded-2xl rounded-bl-sm bg-white px-3.5 py-2.5 text-slate-700 shadow-sm">
                <span className="relative flex size-2">
                  <span className="absolute inline-flex size-full animate-ping rounded-full bg-cyan-500/60" />
                  <span className="relative inline-flex size-2 rounded-full bg-cyan-500" />
                </span>
                Voyage está leyendo…
              </div>
            </div>
            <div className="hero-barrido pointer-events-none absolute inset-x-0 top-0 h-24 bg-gradient-to-b from-transparent via-cyan-400/25 to-transparent" aria-hidden />
          </div>

          <div className="hero-etapa-tarjeta absolute inset-0 flex flex-col p-4 opacity-0">
            <CabeceraMaqueta subtitulo="¿La registro así?" />
            <div className="rounded-xl border border-slate-200/80 bg-white p-4 shadow-sm">
              <p className="font-mono text-[10px] uppercase tracking-[.16em] text-slate-500">Cotización</p>
              <dl className="mt-3 space-y-2.5 text-sm">
                <div className="flex justify-between gap-3"><dt className="text-slate-500">Cliente</dt><dd className="font-medium text-slate-900">Laura Mendoza</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-slate-500">Destino</dt><dd className="font-medium text-slate-900">Cancún</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-slate-500">Monto</dt><dd className="font-medium text-slate-900">$45,000 MXN</dd></div>
                <div className="flex justify-between gap-3"><dt className="text-slate-500">Comisión</dt><dd className="font-medium text-slate-900">$4,500 MXN</dd></div>
              </dl>
            </div>
            <div className="relative mt-4 h-11">
              <div className="hero-boton absolute inset-0 flex gap-2">
                <span className="flex flex-1 items-center justify-center rounded-lg bg-cyan-600 text-sm font-semibold text-white">Confirmar</span>
                <span className="flex flex-1 items-center justify-center rounded-lg border border-slate-300 bg-white text-sm font-medium text-slate-700">Corregir</span>
              </div>
              <div className="hero-ok absolute inset-0 flex items-center justify-center gap-2 rounded-lg bg-emerald-50 text-sm font-semibold text-emerald-700 opacity-0">
                <Check className="size-4" aria-hidden /> Guardada en el panel
              </div>
            </div>
          </div>

          <div className="hero-etapa-lista absolute inset-0 flex flex-col p-4 opacity-0">
            <CabeceraMaqueta subtitulo="Panel · Resumen" />
            <div className="hero-kpi grid grid-cols-2 gap-2.5">
              <div className="rounded-xl border border-slate-200/80 bg-white p-3">
                <p className="font-mono text-[10px] uppercase tracking-[.16em] text-slate-500">Comisión</p>
                <p className="mt-1 text-lg font-semibold tracking-tight text-slate-950">$16,700</p>
                <p className="text-[11px] text-emerald-700">↗ +18% vs mes pasado</p>
                <svg viewBox="0 0 100 30" className="mt-1.5 h-7 w-full" fill="none" aria-hidden>
                  <polyline points="0,26 18,20 36,22 54,12 72,15 100,3" className="stroke-cyan-600" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </div>
              <div className="rounded-xl border border-slate-200/80 bg-white p-3">
                <p className="font-mono text-[10px] uppercase tracking-[.16em] text-slate-500">Conversión</p>
                <div className="mt-2 flex items-center gap-2.5">
                  <div className="flex size-14 shrink-0 items-center justify-center rounded-full" style={{ background: "conic-gradient(var(--color-cyan-600) 0 75%, #e2e8f0 75% 100%)" }}>
                    <span className="flex size-10 items-center justify-center rounded-full bg-white text-xs font-semibold text-slate-900">75%</span>
                  </div>
                  <p className="text-[11px] leading-snug text-slate-500">9 de 12 cerradas</p>
                </div>
              </div>
            </div>
            <p className="mb-2 mt-4 font-mono text-[10px] uppercase tracking-[.16em] text-slate-500">Viajes recientes</p>
            <ul className="space-y-2">
              <FilaViaje nombre="Laura Mendoza" destino="Cancún" monto="$45,000" estado="cotizacion" nueva />
              <FilaViaje nombre="Diego Ríos" destino="Los Cabos" monto="$62,000" estado="pagado" />
              <FilaViaje nombre="Carmen Ortega" destino="Mérida" monto="$31,000" estado="pendiente" />
            </ul>
          </div>
        </div>
      </div>
      {cristal ? null : <p className="mt-3 text-center text-xs text-slate-500">Ejemplo con datos ficticios</p>}
    </div>
  );
}

/** Las miniaturas de la cuadrícula: la apariencia de la interfaz del panel (etiqueta en mayúsculas, cifra, filas), con datos de ejemplo. */
/** La foto del hero: un archivo de `frontend/public/landing/`, recortado en vertical (4:5). */
const FOTO_HERO = "/landing/hero_3_web.jpg";
/** El clip del hero (un archivo de `frontend/public/landing/`): se reproduce en bucle y sin sonido; la foto es su respaldo (mientras carga y con «reducir movimiento»). */
const VIDEO_HERO: string | null = "/landing/hero_video.mp4";
const POSTER_HERO = "/landing/hero_video_poster.jpg";   // un fotograma del clip

function HeroConFoto() {
  return (
    <div className="mx-auto w-full max-w-xl [--alto:min(calc(100svh-15rem),44rem)] lg:mx-0 lg:ml-auto lg:w-fit lg:max-w-none">
      <div className="relative">
        <div className="relative aspect-square overflow-hidden rounded-[2rem] sm:rounded-[2.5rem] border border-slate-200/80 shadow-[0_30px_70px_rgba(0,0,0,0.12)] lg:aspect-auto lg:h-[var(--alto)] lg:w-[calc(var(--alto)*0.8)]">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={VIDEO_HERO ? POSTER_HERO : FOTO_HERO} alt="Una agente de viajes sonríe mientras revisa su teléfono" className={`absolute inset-0 size-full object-cover ${VIDEO_HERO ? "hidden brightness-110 saturate-105 motion-reduce:block" : ""}`} fetchPriority="high" />
          {VIDEO_HERO ? <video src={VIDEO_HERO} poster={POSTER_HERO} autoPlay muted loop playsInline preload="metadata" aria-hidden className="absolute inset-0 size-full object-cover brightness-110 saturate-105 motion-reduce:hidden" /> : null}
        </div>
        <div className="relative -mt-24 px-2 sm:absolute sm:-bottom-24 sm:right-3 sm:mt-0 sm:w-[max(58%,19rem)] sm:origin-bottom-right sm:scale-[0.8] sm:px-0 sm:[@media(max-height:860px)]:scale-[0.72] sm:[@media(max-height:760px)]:scale-[0.62]">
          <MaquetaHero cristal />
        </div>
      </div>
      <p className="mt-4 text-center text-xs text-slate-500 sm:mt-28">Ejemplo con datos ficticios</p>
    </div>
  );
}

function EtiquetaPanel({ children }: { children: React.ReactNode }) {
  return <p className="font-mono text-[10px] uppercase tracking-[.16em] text-slate-500">{children}</p>;
}

function MiniSeguimientos() {
  const filas = [
    { nombre: "Laura Mendoza", destino: "Cancún", hace: "hace 3 días" },
    { nombre: "Carmen Ortega", destino: "Mérida", hace: "hace 5 días" },
    { nombre: "Ana Torres", destino: "Oaxaca", hace: "hace 6 días" },
  ];
  return (
    <div className="mt-5 rounded-2xl border border-slate-200/80 bg-white p-4">
      <EtiquetaPanel>Cotizaciones por seguir</EtiquetaPanel>
      <ul className="mt-3 divide-y divide-slate-100">
        {filas.map(({ nombre, destino, hace }) => (
          <li key={nombre} className="flex items-center gap-3 py-2.5 text-sm">
            <span className="min-w-0 flex-1">
              <span className="block truncate font-medium text-slate-900">{nombre}</span>
              <span className="block truncate text-xs text-slate-500">{destino} · {hace}</span>
            </span>
            <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-emerald-50 text-emerald-700" aria-hidden>
              <MessageCircle className="size-4" />
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function MiniComisiones() {
  const meses = [
    { mes: "Ago", alto: 36, valor: "$6,200" },
    { mes: "Sep", alto: 60, valor: "$9,800" },
    { mes: "Oct", alto: 92, valor: "$16,700" },
  ];
  return (
    <div className="mt-5 rounded-2xl border border-slate-200/80 bg-white p-4">
      <EtiquetaPanel>Comisión</EtiquetaPanel>
      <p className="mt-1 text-2xl font-semibold tracking-tight text-slate-950">$16,700 <span className="text-xs font-normal text-slate-500">MXN</span></p>
      <p className="text-xs text-emerald-700">↗ +18% · vs mes pasado</p>
      <div className="mt-4 flex items-end gap-3">
        {meses.map(({ mes, alto, valor }) => (
          <div key={mes} className="flex flex-1 flex-col items-center justify-end gap-1">
            <span className="text-[11px] text-slate-500">{valor}</span>
            <div className="w-full rounded-t-md bg-gradient-to-t from-cyan-500 to-blue-500" style={{ height: alto }} />
            <span className="text-xs text-slate-500">{mes}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function MiniCobros() {
  const filas = [
    { nombre: "Diego Ríos", dato: "Pagó $62,000", insignia: "Pagado", clase: "bg-emerald-50 text-emerald-700" },
    { nombre: "Carmen Ortega", dato: "Falta $31,000", insignia: "Esta semana", clase: "bg-amber-50 text-amber-700" },
    { nombre: "Laura Mendoza", dato: "Falta $12,500", insignia: "Vencido", clase: "bg-red-50 text-red-700" },
  ];
  return (
    <div className="mt-5 rounded-2xl border border-slate-200/80 bg-white p-4">
      <EtiquetaPanel>Cobros</EtiquetaPanel>
      <ul className="mt-3 divide-y divide-slate-100">
        {filas.map(({ nombre, dato, insignia, clase }) => (
          <li key={nombre} className="flex items-center gap-3 py-2.5 text-sm">
            <span className="min-w-0 flex-1">
              <span className="block truncate font-medium text-slate-900">{nombre}</span>
              <span className="block text-xs text-slate-500">{dato}</span>
            </span>
            <span className={`rounded-full px-2.5 py-1 text-xs font-medium ${clase}`}>{insignia}</span>
          </li>
        ))}
      </ul>
      <div className="mt-3 flex items-center gap-2.5 rounded-lg border border-amber-200 bg-amber-50/60 px-3 py-2.5 text-sm">
        <Bell className="size-4 shrink-0 text-amber-700" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="block font-medium text-slate-900">Pagar a Expedia</span>
          <span className="block text-xs text-amber-800">Vence el viernes 24</span>
        </span>
      </div>
    </div>
  );
}

function Pieza({ icono: Icono, titulo, texto, className = "", children }: { icono: LucideIcon; titulo: string; texto: string; className?: string; children?: React.ReactNode }) {
  return (
    <li className={`${TARJETA} flex flex-col p-6 ${className}`}>
      <span className="flex size-10 items-center justify-center rounded-lg bg-cyan-50 text-cyan-700">
        <Icono className="size-5" aria-hidden />
      </span>
      <h3 className="mt-4 text-lg font-semibold">{titulo}</h3>
      <p className="mt-1.5 text-sm leading-relaxed text-slate-600">{texto}</p>
      {children}
    </li>
  );
}

export function Landing() {
  return (
    <div className="landing-raiz min-h-screen overflow-x-hidden bg-[#FAF8F5] text-slate-900 selection:bg-cyan-200/60">
      <header className="sticky top-0 z-20 border-b border-slate-200/80 bg-[#FAF8F5]/85 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-5">
          <MarcaVoyage />
          <nav className="flex items-center gap-2">
            <a href="#producto" className="hidden min-h-11 items-center px-3 text-sm text-slate-600 transition hover:text-slate-950 sm:flex">Producto</a>
            <SelectorDeTema />
            <Link href="/login" className="flex min-h-11 items-center px-3 text-sm font-medium text-slate-800 transition hover:text-slate-950">Entrar</Link>
          </nav>
        </div>
      </header>

      <main>
        <section className="relative">
          <div aria-hidden className="pointer-events-none absolute -left-32 -top-32 size-[28rem] rounded-full bg-cyan-500/[.10] blur-3xl" />
          <div className="relative mx-auto grid max-w-6xl items-center gap-6 px-5 py-8 lg:min-h-[calc(100svh-4rem)] lg:grid-cols-2 lg:gap-x-14 lg:gap-y-0 lg:py-6">
            <div className="lg:col-start-1 lg:row-start-1 lg:self-end">
              <p className="inline-flex items-center gap-2 rounded-full border border-cyan-500/15 bg-cyan-50 px-3.5 py-1.5 text-sm font-medium text-cyan-800">
                <Plane className="size-4" aria-hidden /> Para agencias de viajes
              </p>
              <h1 className="mt-4 text-3xl font-semibold leading-[1.1] tracking-tight sm:text-5xl lg:text-[2.75rem]">
                <span className="text-cyan-600">Organiza tus cotizaciones, clientes y ventas</span> en segundos, sin salir de WhatsApp.
              </h1>
            </div>
            <div className="lg:col-start-2 lg:row-span-2 lg:row-start-1">
              <HeroConFoto />
            </div>
            <div className="lg:col-start-1 lg:row-start-2 lg:self-start">
              <p className="mt-5 max-w-lg text-lg leading-relaxed text-slate-600">
                Voyage es el asistente inteligente que convierte tus chats en un panel ordenado de cotizaciones, ventas y comisiones, sin registros manuales.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <BotonDemo className={BOTON_PRIMARIO} />
                <a href="#producto" className={BOTON_SECUNDARIO}>Ver el producto</a>
              </div>
              <p className="mt-4 text-sm text-slate-500">Nada se guarda sin confirmación.</p>
            </div>
          </div>
        </section>

        <section className={SECCION}>
          <h2 className={TITULO}>Que nada se pierda en el chat.</h2>
          <div className="mt-12 grid gap-5 md:grid-cols-2">
            <div className={`${TARJETA} bg-stone-100/60 p-7`}>
              <p className="font-mono text-xs uppercase tracking-[.16em] text-slate-500">Antes</p>
              <p className="mt-3 text-xl font-semibold">Los clientes escriben a todas horas.</p>
              <p className="mt-2 leading-relaxed text-slate-600">Una cotización se entierra entre cientos de mensajes y, cuando se busca, el cliente ya compró en otra agencia.</p>
            </div>
            <div className="rounded-3xl border border-cyan-500/20 bg-cyan-50/60 p-7">
              <p className="font-mono text-xs uppercase tracking-[.16em] text-cyan-700">Con Voyage</p>
              <p className="mt-3 text-xl font-semibold">El mensaje se reenvía y queda en orden.</p>
              <p className="mt-2 leading-relaxed text-slate-700">Quién es, a dónde va, cuánto es y qué falta cobrar. Todo en un solo lugar.</p>
            </div>
          </div>
          <div className="mt-10">
            <p className="text-sm font-medium text-slate-600">Formatos compatibles</p>
            <ul className="mt-4 flex flex-wrap gap-2.5">
              {FORMAS.map(({ icono: Icono, texto }) => (
                <li key={texto} className="flex min-h-11 items-center gap-2 rounded-full border border-slate-200 bg-white px-4 text-sm text-slate-800">
                  <Icono className="size-4 text-cyan-600" aria-hidden />
                  {texto}
                </li>
              ))}
            </ul>
          </div>
        </section>

        {VIDEOS.demo ? (
          <section className="border-y border-slate-200/80 bg-stone-100/60">
            <div className="mx-auto max-w-4xl px-5 py-20 md:py-32">
              <h2 className={TITULO}>Míralo en acción</h2>
              <Video src={VIDEOS.demo} className="mt-10 aspect-video w-full rounded-2xl border border-slate-200 object-cover shadow-xl" />
            </div>
          </section>
        ) : null}

        <section id="producto" className="scroll-mt-16 border-y border-slate-200/80 bg-stone-100/60">
          <div className={SECCION}>
            <h2 className={TITULO}>La operación, a la vista</h2>
            <ul className="mt-12 grid gap-5 md:grid-cols-3">
              <Pieza icono={MessageCircle} titulo="Seguimientos" texto="Cotizaciones por seguir, con el mensaje de WhatsApp listo.">
                <MiniSeguimientos />
              </Pieza>
              <Pieza icono={Receipt} titulo="Comisiones" texto="Cuánto se gana, mes con mes.">
                <MiniComisiones />
              </Pieza>
              <Pieza icono={Wallet} titulo="Control de cobros" texto="Quién ya pagó, quién falta y qué venció.">
                <MiniCobros />
              </Pieza>
            </ul>
            <p className="mt-6 text-xs text-slate-500">Los nombres y las cifras de estas miniaturas son de ejemplo.</p>
          </div>
        </section>

        <section className={SECCION}>
          <h2 className={TITULO}>El control es de la agencia.</h2>
          <p className="mt-4 max-w-2xl text-lg leading-relaxed text-slate-600">Voyage procesa el mensaje, pero nada se guarda hasta confirmar.</p>
          <div className="mt-10 grid gap-10 md:grid-cols-2">
            <div className="flex gap-4">
              <ShieldCheck className="mt-1 size-6 shrink-0 text-cyan-600" aria-hidden />
              <div>
                <h3 className="text-xl font-semibold">Corrección antes de guardar</h3>
                <p className="mt-2 leading-relaxed text-slate-600">Si algo no quedó bien, se cambia en el mismo chat.</p>
              </div>
            </div>
            <div className="flex gap-4">
              <Users className="mt-1 size-6 shrink-0 text-cyan-600" aria-hidden />
              <div>
                <h3 className="text-xl font-semibold">Permisos por persona</h3>
                <p className="mt-2 leading-relaxed text-slate-600">El equipo escribe desde WhatsApp y la administración decide qué información ve cada persona. Los datos son solo de la agencia.</p>
              </div>
            </div>
          </div>
        </section>

        <section className="border-t border-slate-200/80 bg-stone-100/60">
          <div className="mx-auto max-w-3xl px-5 py-20 text-center md:py-32">
            <h2 className="text-3xl font-semibold tracking-tight sm:text-5xl">La agencia, en orden.</h2>
            <p className="mt-4 text-lg text-slate-600">Una demostración con cotizaciones reales de la agencia.</p>
            <div className="mt-8 flex flex-wrap justify-center gap-3">
              <BotonDemo className={BOTON_PRIMARIO} />
              <Link href="/login" className={BOTON_SECUNDARIO}>Entrar al panel</Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-slate-200/80 bg-[#FAF8F5]">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-5 py-8 text-sm text-slate-500">
          <MarcaVoyage />
          <nav className="flex items-center gap-1">
            <Link href="/privacy" className="flex min-h-11 items-center px-3 transition hover:text-slate-900">Privacidad</Link>
            <Link href="/terms" className="flex min-h-11 items-center px-3 transition hover:text-slate-900">Términos</Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
