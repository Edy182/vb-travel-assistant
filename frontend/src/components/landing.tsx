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
 * El botón principal del hero abre la **demostración interactiva** (`components/demo-interactiva.tsx`): tres casos guionados (registrar desde un PDF, preguntarle al CRM, mis comisiones) con las frases que el bot de verdad escribe, y al final dos caminos que
 * son un chat de WhatsApp con texto escrito (franquicias de Viajes Bumeran piden acceso; las otras agencias se unen a la lista de espera). Es una simulación, no el bot en vivo: sin gasto de modelo ni superficie de abuso, y sin cifras de tiempo que no se han medido.
 *
 * Dos cosas se llenan sin tocar el diseño, arriba en este archivo:
 * - `VIDEOS`: la ruta del video de la sección «Míralo en acción», un archivo en `frontend/public/landing/`. Sin ruta, esa sección no aparece (nunca un cuadro vacío que diga «próximamente»).
 *   El hero lleva el clip de una agente en la playa (`public/landing/hero_playa.mp4`) y la conversación de Voyage sale en burbujas sobre la misma escena, hechas con código y
 *   sincronizadas con el clip (`components/hero-escena.tsx`).
 * - `CONTACTO_HREF`: a dónde lleva «Solicitar demostración» (un enlace de WhatsApp o un `mailto:`). Sin él, el botón no se muestra.
 *
 * Es un componente de servidor (el hero es un componente de cliente aparte, porque sigue al video). `globals.css` deja la raíz al 62.5% (la escala del panel); aquí la clase `landing-raiz` la devuelve al 100% para toda la
 * página, así que las medidas de Tailwind (letra, espacios, anchos) son las normales. Las demás animaciones son solo CSS.
 */

import Link from "next/link";
import {
  ArrowRight,
  Bell,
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
import { MarcaVoyage } from "@/components/logo";
import { HeroEscena } from "@/components/hero-escena";
import { AbrirDemo } from "@/components/demo-interactiva";
import { SelectorDeTema } from "@/components/tema";

const VIDEOS: { demo: string | null } = { demo: null };
const CONTACTO_NUMERO = "525518542255";   // el WhatsApp de Edgar (2026-10-18): la demostración interactiva termina en un chat con él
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

/** Las miniaturas de la cuadrícula: la apariencia de la interfaz del panel (etiqueta en mayúsculas, cifra, filas), con datos de ejemplo. */
function EtiquetaPanel({ children }: { children: React.ReactNode }) {
  return <p className="font-mono text-[10px] uppercase tracking-[.16em] text-slate-500">{children}</p>;
}

function MiniSeguimientos() {
  const filas = [
    { nombre: "Patricia Quintana", destino: "Cancún", hace: "hace 3 días" },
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
            <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-cyan-50 text-cyan-700" aria-hidden>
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
    { nombre: "Patricia Quintana", dato: "Falta $12,500", insignia: "Vencido", clase: "bg-red-50 text-red-700" },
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
              <HeroEscena />
            </div>
            <div className="lg:col-start-1 lg:row-start-2 lg:self-start">
              <p className="mt-5 max-w-lg text-lg leading-relaxed text-slate-600">
                Voyage es el asistente inteligente que convierte tus chats en un CRM ordenado con cotizaciones, ventas y comisiones, sin registros manuales.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <AbrirDemo className={BOTON_PRIMARIO} numero={CONTACTO_NUMERO} />
                <a href="#producto" className={BOTON_SECUNDARIO}>Ver el producto</a>
              </div>
              <p className="mt-4 text-sm text-slate-500">Nada se guarda sin confirmación. Piloto por invitación con franquicias Viajes Bumeran.</p>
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
