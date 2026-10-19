/**
 * La página pública de Voyage (2026-10-18, Edgar: nombre «Voyage», sin precios por ahora, videos hechos con IA).
 *
 * La idea (Edgar, 2026-10-18): las agencias ya trabajan en WhatsApp y su CRM vive aparte, así que los datos quedan regados y el dinero se escapa. Voyage es el CRM que se llena solo
 * a partir de cómo ya trabajan: «El CRM que se llena solo, desde WhatsApp» y «Que nada se pierda en el chat». Antes registrar era llenar campo por campo en la computadora;
 * si no había tiempo, no había registro ni CRM: de ahí «Lo que no se captura, no existe». Estructura de
 * conversión (hero, franja de formas de entrada, tres beneficios, cuadrícula de producto, cierre), con la letra y el color del producto.
 *
 * Todo lo que dice sale de lo que el producto hace hoy. Por eso NO hay: cifras de uso o de ahorro de tiempo (no se han medido), «prueba gratis», precios
 * (no están decididos), PDFs de cotización (Voyage no los genera) ni avisos automáticos a clientes (los mensajes de WhatsApp del panel salen ya escritos
 * y los envía la persona). Los datos de las miniaturas son de ejemplo y la página lo dice.
 *
 * Dos cosas se llenan sin tocar el diseño, arriba en este archivo:
 * - `VIDEOS`: la ruta de cada video, un archivo en `frontend/public/landing/`. Sin ruta, el hero muestra una maqueta animada de la conversación
 *   y la sección del segundo video no aparece (nunca un cuadro vacío que diga «próximamente»).
 * - `CONTACTO_HREF`: a dónde lleva «Solicitar demostración» (un enlace de WhatsApp o un `mailto:`). Sin él, el botón no se muestra.
 *
 * Es un componente de servidor. `globals.css` deja la raíz al 62.5% (la escala del panel); aquí la clase `landing-raiz` la devuelve al 100% para toda la
 * página, así que las medidas de Tailwind (letra, espacios, anchos) son las normales. Las animaciones son solo CSS.
 */

import Link from "next/link";
import {
  ArrowRight,
  Bell,
  CalendarDays,
  CheckCircle2,
  ClipboardPaste,
  Files,
  FileText,
  Image as ImagenIcono,
  Link2,
  MessageCircle,
  Mic,
  Plane,
  ShieldCheck,
  Users,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import { MarcaVoyage } from "@/components/logo";

const VIDEOS: { hero: string | null; demo: string | null } = { hero: null, demo: null };
const CONTACTO_HREF: string | null = "https://wa.me/525518542255?text=" + encodeURIComponent("Hola, quiero ver una demostración de Voyage");   // el WhatsApp de Edgar (2026-10-18)

const FORMAS: { icono: LucideIcon; texto: string }[] = [
  { icono: ImagenIcono, texto: "Captura" },
  { icono: FileText, texto: "PDF" },
  { icono: Link2, texto: "Enlace" },
  { icono: ClipboardPaste, texto: "Texto copiado" },
  { icono: Mic, texto: "Nota de voz" },
  { icono: MessageCircle, texto: "Chat exportado" },
];

const BENEFICIOS: { icono: LucideIcon; titulo: string; texto: string }[] = [
  { icono: CheckCircle2, titulo: "Todo queda registrado", texto: "Las cotizaciones y las ventas pasan del chat a tu CRM, con cliente, fechas, precio y proveedor." },
  { icono: CalendarDays, titulo: "Sabes qué cobrar y cuándo", texto: "Cada abono se anota. Ves cuánto falta por cobrar y qué día vence." },
  { icono: Wallet, titulo: "Tu comisión, a la vista", texto: "Cuánto ganas por venta y por mes, sin hojas de cálculo." },
];

const SECCION = "mx-auto max-w-6xl px-5 py-20 md:py-32";
const TITULO = "max-w-2xl text-3xl font-semibold tracking-tight sm:text-4xl";
const BOTON_PRIMARIO = "inline-flex min-h-12 items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-blue-600 px-6 text-base font-semibold text-white shadow-lg shadow-cyan-600/20 transition hover:brightness-110";
const BOTON_SECUNDARIO = "inline-flex min-h-12 items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-6 text-base font-semibold text-slate-800 transition hover:bg-slate-50";
const TARJETA = "rounded-2xl border border-slate-200/80 bg-white shadow-sm";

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

/** La conversación del hero cuando todavía no hay video, con la tarjeta de lo que queda en el panel: el material entra, Voyage propone, tú confirmas. */
function MaquetaHero() {
  const aparece = (retraso: number) => ({ animationDelay: `${retraso}ms`, animationFillMode: "both" as const });
  return (
    <div className="relative mx-auto w-full max-w-sm pb-20">
      <div className="rounded-[2rem] border border-slate-200 bg-white p-3 shadow-2xl shadow-cyan-900/10">
        <div className="rounded-[1.5rem] bg-slate-50 p-4">
          <div className="mb-4 flex items-center gap-2 border-b border-slate-200/80 pb-3">
            <span className="flex size-8 items-center justify-center rounded-full bg-cyan-500 text-sm font-semibold text-white">V</span>
            <div>
              <p className="text-sm font-semibold text-slate-900">Voyage</p>
              <p className="text-xs text-slate-500">asistente de tu agencia</p>
            </div>
          </div>
          <div className="space-y-3 text-sm">
            <div className="animate-in fade-in slide-in-from-bottom-2 duration-500 ml-auto flex w-fit max-w-[85%] items-center gap-2 rounded-2xl rounded-br-sm bg-cyan-600 px-3.5 py-2.5 text-white" style={aparece(200)}>
              <FileText className="size-4 shrink-0" aria-hidden />
              cotizacion-cancun.pdf
            </div>
            <div className="animate-in fade-in slide-in-from-bottom-2 duration-500 max-w-[92%] rounded-2xl rounded-bl-sm bg-white px-3.5 py-2.5 text-slate-800 shadow-sm" style={aparece(900)}>
              Ya tengo la cotización de Laura Mendoza a Cancún: $48,000, comisión de $3,000. ¿La registro así?
            </div>
            <div className="animate-in fade-in slide-in-from-bottom-2 duration-500 flex gap-2" style={aparece(1500)}>
              <span className="flex-1 rounded-full bg-cyan-600 py-2 text-center text-xs font-medium text-white">Confirmar</span>
              <span className="flex-1 rounded-full border border-slate-300 bg-white py-2 text-center text-xs font-medium text-slate-700">Corregir</span>
              <span className="flex-1 rounded-full border border-slate-300 bg-white py-2 text-center text-xs font-medium text-slate-700">Descartar</span>
            </div>
          </div>
        </div>
      </div>
      <div className="animate-in fade-in slide-in-from-bottom-4 duration-700 absolute bottom-0 right-0 w-60 rounded-xl border border-slate-200 bg-white p-3.5 shadow-xl shadow-cyan-900/10 sm:-right-6" style={aparece(2300)}>
        <p className="font-mono text-[10px] uppercase tracking-[.16em] text-slate-500">En tu panel</p>
        <p className="mt-1 text-sm font-semibold text-slate-900">Laura Mendoza · Cancún</p>
        <div className="mt-1 flex items-center justify-between text-xs text-slate-600">
          <span>Cotización abierta</span>
          <span className="font-medium text-slate-900">$48,000</span>
        </div>
      </div>
    </div>
  );
}

/** Las miniaturas del producto de la cuadrícula: hechas con datos de ejemplo. */
function MiniCalendario() {
  const filas = [
    { icono: Wallet, quien: "Diego Ríos", dato: "Falta $31,000", tono: "bg-amber-50 text-amber-700" },
    { icono: Plane, quien: "Carmen Ortega", dato: "Sale de viaje", tono: "bg-sky-50 text-sky-700" },
    { icono: Wallet, quien: "Laura Mendoza", dato: "Falta $12,500", tono: "bg-amber-50 text-amber-700" },
  ];
  return (
    <ul className="mt-5 divide-y divide-slate-100 rounded-xl border border-slate-200/80 bg-white">
      {filas.map(({ icono: Icono, quien, dato, tono }) => (
        <li key={quien} className="flex items-center gap-3 px-3 py-2.5 text-sm">
          <span className={`flex size-8 shrink-0 items-center justify-center rounded-full ${tono}`}>
            <Icono className="size-4" aria-hidden />
          </span>
          <span className="flex-1 truncate font-medium text-slate-900">{quien}</span>
          <span className="text-xs text-slate-600">{dato}</span>
        </li>
      ))}
    </ul>
  );
}

function MiniComisiones() {
  const meses = [
    { mes: "Ago", alto: 34 },
    { mes: "Sep", alto: 58 },
    { mes: "Oct", alto: 80 },
  ];
  return (
    <div className="mt-5 flex items-end gap-3 rounded-xl border border-slate-200/80 bg-white px-4 pb-3 pt-4">
      {meses.map(({ mes, alto }) => (
        <div key={mes} className="flex flex-1 flex-col items-center justify-end gap-1.5">
          <div className="w-full rounded-t-md bg-gradient-to-t from-cyan-500 to-blue-500" style={{ height: alto }} />
          <span className="text-xs text-slate-500">{mes}</span>
        </div>
      ))}
    </div>
  );
}

function MiniRegistro() {
  return (
    <div className="mt-5 grid gap-3 sm:grid-cols-2">
      <div className="space-y-2 rounded-xl border border-slate-200/80 bg-slate-50 p-3 text-sm">
        <div className="ml-auto flex w-fit items-center gap-2 rounded-xl rounded-br-sm bg-cyan-600 px-3 py-2 text-white">
          <ImagenIcono className="size-4" aria-hidden /> captura.png
        </div>
        <div className="w-fit max-w-[90%] rounded-xl rounded-bl-sm bg-white px-3 py-2 text-slate-800 shadow-sm">¿Registro la venta de Diego Ríos a Los Cabos?</div>
      </div>
      <div className="rounded-xl border border-slate-200/80 bg-white p-3 text-sm">
        <p className="font-mono text-[10px] uppercase tracking-[.16em] text-slate-500">Venta registrada</p>
        <p className="mt-1 font-semibold text-slate-900">Diego Ríos · Los Cabos</p>
        <dl className="mt-2 space-y-1 text-xs text-slate-600">
          <div className="flex justify-between"><dt>Precio</dt><dd className="font-medium text-slate-900">$62,000</dd></div>
          <div className="flex justify-between"><dt>Comisión</dt><dd className="font-medium text-slate-900">$4,500</dd></div>
          <div className="flex justify-between"><dt>Paga antes del</dt><dd className="font-medium text-slate-900">30 nov</dd></div>
        </dl>
      </div>
    </div>
  );
}

function MiniDocumentos() {
  return (
    <ul className="mt-5 space-y-2">
      {["itinerario-cancun.pdf", "voucher-hotel.pdf"].map((nombre) => (
        <li key={nombre} className="flex items-center gap-2.5 rounded-lg border border-slate-200/80 bg-white px-3 py-2.5 text-sm text-slate-800">
          <FileText className="size-4 shrink-0 text-cyan-600" aria-hidden />
          <span className="truncate">{nombre}</span>
        </li>
      ))}
    </ul>
  );
}

function MiniRecordatorio() {
  return (
    <div className="mt-5 space-y-2 rounded-xl border border-slate-200/80 bg-slate-50 p-3 text-sm">
      <div className="ml-auto w-fit max-w-[90%] rounded-xl rounded-br-sm bg-cyan-600 px-3 py-2 text-white">Recuérdame llamar a Laura el viernes</div>
      <div className="w-fit rounded-xl rounded-bl-sm bg-white px-3 py-2 text-slate-800 shadow-sm">Listo, te lo recuerdo.</div>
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
    <div className="landing-raiz min-h-screen overflow-x-hidden bg-white text-slate-950 selection:bg-cyan-200/60">
      <header className="sticky top-0 z-20 border-b border-slate-200/80 bg-white/85 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-5">
          <MarcaVoyage />
          <nav className="flex items-center gap-2">
            <a href="#producto" className="hidden min-h-11 items-center px-3 text-sm text-slate-600 transition hover:text-slate-950 sm:flex">Producto</a>
            <Link href="/login" className="flex min-h-11 items-center px-3 text-sm font-medium text-slate-800 transition hover:text-slate-950">Entrar</Link>
          </nav>
        </div>
      </header>

      <main>
        <section className="relative">
          <div aria-hidden className="pointer-events-none absolute -left-32 -top-32 size-[28rem] rounded-full bg-cyan-500/[.10] blur-3xl" />
          <div className="relative mx-auto grid max-w-6xl items-center gap-14 px-5 pb-20 pt-14 md:pb-32 md:pt-24 lg:grid-cols-2">
            <div>
              <p className="inline-flex items-center gap-2 rounded-full border border-cyan-200 bg-cyan-50 px-3.5 py-1.5 text-sm font-medium text-cyan-800">
                <Plane className="size-4" aria-hidden /> Para agencias de viajes
              </p>
              <h1 className="mt-4 text-4xl font-semibold leading-[1.08] tracking-tight sm:text-5xl">
                El CRM que <span className="text-cyan-600">se llena solo</span>, desde WhatsApp.
              </h1>
              <p className="mt-5 max-w-lg text-lg leading-relaxed text-slate-600">
                Voyage es el asistente inteligente de tu agencia de viajes. Convierte tus capturas, PDFs, audios y chats en cotizaciones, ventas, cobros y comisiones, sin que captures nada.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <BotonDemo className={BOTON_PRIMARIO} />
                <a href="#producto" className={BOTON_SECUNDARIO}>Ver el producto</a>
              </div>
              <p className="mt-4 text-sm text-slate-500">Nada se guarda hasta que tú confirmas.</p>
            </div>
            <div>
              {VIDEOS.hero ? (
                <Video src={VIDEOS.hero} className="mx-auto aspect-[9/16] max-h-[640px] w-full max-w-sm rounded-[2rem] border border-slate-200 object-cover shadow-2xl shadow-cyan-900/10 lg:aspect-video lg:max-h-none lg:max-w-none lg:rounded-2xl" />
              ) : (
                <MaquetaHero />
              )}
            </div>
          </div>
        </section>

        <section aria-label="Lo que puedes reenviar" className="border-y border-slate-200/80 bg-slate-50">
          <div className="mx-auto max-w-6xl px-5 py-8">
            <p className="text-center text-sm font-medium text-slate-600">Reenvíale lo que ya tienes, tal como llegó</p>
            <ul className="mt-5 flex flex-wrap justify-center gap-2.5">
              {FORMAS.map(({ icono: Icono, texto }) => (
                <li key={texto} className="flex min-h-11 items-center gap-2 rounded-full border border-slate-200 bg-white px-4 text-sm text-slate-800">
                  <Icono className="size-4 text-cyan-600" aria-hidden />
                  {texto}
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className={SECCION}>
          <h2 className={TITULO}>Lo que no se captura, no existe.</h2>
          <div className="mt-12 grid gap-5 md:grid-cols-2">
            <div className={`${TARJETA} bg-slate-50 p-7`}>
              <p className="font-mono text-xs uppercase tracking-[.16em] text-slate-500">Antes</p>
              <p className="mt-3 text-xl font-semibold">Registrar era llenar campo por campo, sentado frente a la computadora.</p>
              <p className="mt-2 leading-relaxed text-slate-600">Si no había tiempo, no se registraba. Y sin registro no hay CRM.</p>
            </div>
            <div className="rounded-2xl border border-cyan-200 bg-cyan-50/60 p-7">
              <p className="font-mono text-xs uppercase tracking-[.16em] text-cyan-700">Con Voyage</p>
              <p className="mt-3 text-xl font-semibold">WhatsApp se vuelve tu asistente.</p>
              <p className="mt-2 leading-relaxed text-slate-700">Reenvías lo que ya tienes y Voyage lo registra. Tú solo confirmas.</p>
            </div>
          </div>
        </section>

        <section className={`${SECCION} !pt-0`}>
          <h2 className={TITULO}>Que nada se pierda en el chat.</h2>
          <ul className="mt-12 grid gap-5 md:grid-cols-3">
            {BENEFICIOS.map(({ icono: Icono, titulo, texto }) => (
              <li key={titulo} className={`${TARJETA} p-7`}>
                <span className="flex size-11 items-center justify-center rounded-xl bg-cyan-50 text-cyan-700">
                  <Icono className="size-5" aria-hidden />
                </span>
                <h3 className="mt-5 text-xl font-semibold">{titulo}</h3>
                <p className="mt-2 leading-relaxed text-slate-600">{texto}</p>
              </li>
            ))}
          </ul>
        </section>

        {VIDEOS.demo ? (
          <section className="border-y border-slate-200/80 bg-slate-50">
            <div className="mx-auto max-w-4xl px-5 py-20 md:py-32">
              <h2 className={TITULO}>Míralo en acción</h2>
              <Video src={VIDEOS.demo} className="mt-10 aspect-video w-full rounded-2xl border border-slate-200 object-cover shadow-xl" />
            </div>
          </section>
        ) : null}

        <section id="producto" className="scroll-mt-16 border-y border-slate-200/80 bg-slate-50">
          <div className={SECCION}>
            <h2 className={TITULO}>Tu operación, a la vista</h2>
            <ul className="mt-12 grid gap-5 md:grid-cols-3">
              <Pieza icono={CheckCircle2} titulo="Registro por WhatsApp" texto="De la captura a la venta guardada, con tu confirmación." className="md:col-span-2">
                <MiniRegistro />
              </Pieza>
              <Pieza icono={CalendarDays} titulo="Calendario de cobros" texto="Lo que vence y lo que sale, día por día.">
                <MiniCalendario />
              </Pieza>
              <Pieza icono={Wallet} titulo="Comisiones por mes" texto="Lo que ganas, venta por venta.">
                <MiniComisiones />
              </Pieza>
              <Pieza icono={Files} titulo="Documentos del viaje" texto="Itinerarios y vouchers, en la operación a la que pertenecen.">
                <MiniDocumentos />
              </Pieza>
              <Pieza icono={Bell} titulo="Recordatorios a tu modo" texto="Pídeselos con tus propias palabras.">
                <MiniRecordatorio />
              </Pieza>
            </ul>
            <p className="mt-6 text-xs text-slate-500">Los nombres y las cifras de estas miniaturas son de ejemplo.</p>
          </div>
        </section>

        <section className={SECCION}>
          <div className="grid gap-10 md:grid-cols-2">
            <div className="flex gap-4">
              <ShieldCheck className="mt-1 size-6 shrink-0 text-cyan-600" aria-hidden />
              <div>
                <h3 className="text-xl font-semibold">Tú decides qué se guarda</h3>
                <p className="mt-2 leading-relaxed text-slate-600">Voyage propone y tú confirmas. Si algo no quedó bien, lo corriges en el mismo chat.</p>
              </div>
            </div>
            <div className="flex gap-4">
              <Users className="mt-1 size-6 shrink-0 text-cyan-600" aria-hidden />
              <div>
                <h3 className="text-xl font-semibold">Tu equipo, con sus límites</h3>
                <p className="mt-2 leading-relaxed text-slate-600">Cada quien escribe desde su WhatsApp. Los datos son de tu agencia, y tú decides qué ve cada persona.</p>
              </div>
            </div>
          </div>
        </section>

        <section className="border-t border-slate-200/80 bg-slate-50">
          <div className="mx-auto max-w-3xl px-5 py-20 text-center md:py-32">
            <h2 className="text-3xl font-semibold tracking-tight sm:text-5xl">Tu agencia, en orden.</h2>
            <p className="mt-4 text-lg text-slate-600">Te mostramos Voyage con tus propias cotizaciones.</p>
            <div className="mt-8 flex flex-wrap justify-center gap-3">
              <BotonDemo className={BOTON_PRIMARIO} />
              <Link href="/login" className={BOTON_SECUNDARIO}>Entrar al panel</Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-slate-200/80 bg-white">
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
