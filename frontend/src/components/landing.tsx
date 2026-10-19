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
  CheckCircle2,
  ClipboardPaste,
  Files,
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
import { SelectorDeTema } from "@/components/tema";

const VIDEOS: { demo: string | null } = { demo: null };
const CONTACTO_HREF: string | null = "https://wa.me/525518542255?text=" + encodeURIComponent("Hola, quiero ver una demostración de Voyage");   // el WhatsApp de Edgar (2026-10-18)

const FORMAS: { icono: LucideIcon; texto: string }[] = [
  { icono: ImagenIcono, texto: "Captura" },
  { icono: FileText, texto: "PDF" },
  { icono: Link2, texto: "Enlace" },
  { icono: ClipboardPaste, texto: "Texto copiado" },
  { icono: Mic, texto: "Nota de voz" },
  { icono: MessageCircle, texto: "Chat exportado" },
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

/**
 * El hero: la simulación del flujo de Voyage, en bucle y hecha con código (nítida en cualquier pantalla, sin imágenes ni video).
 * 1) Llegan un PDF y una nota de voz reenviados. 2) Un barrido cian simula la lectura. 3) Aparece la propuesta con los datos y se confirma.
 * Los tiempos están en `globals.css` (`hero-*`, ciclo de 11 s); con «reducir movimiento» se ve solo el resultado. Los datos son ficticios y la maqueta lo dice.
 */
function MaquetaHero() {
  const barras = [8, 14, 10, 18, 12, 20, 9, 16, 11, 7];
  return (
    <div className="hero-sim relative mx-auto w-full max-w-sm">
      <div
        className="rounded-[2rem] border border-slate-200 bg-white p-3 shadow-2xl shadow-cyan-900/10"
        role="img"
        aria-label="Ejemplo: Voyage lee un PDF y una nota de voz reenviados por WhatsApp y propone la cotización para que la confirmes."
      >
        <div className="relative h-[22.5rem] overflow-hidden rounded-[1.5rem] bg-slate-50">
          <div className="hero-etapa-chat absolute inset-0 p-4">
            <div className="mb-4 flex items-center gap-2 border-b border-slate-200/80 pb-3">
              <span className="flex size-8 items-center justify-center rounded-full bg-cyan-500 text-sm font-semibold text-white">V</span>
              <div>
                <p className="text-sm font-semibold text-slate-900">Voyage</p>
                <p className="text-xs text-slate-500">asistente de tu agencia</p>
              </div>
            </div>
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
            <div className="mb-4 flex items-center gap-2 border-b border-slate-200/80 pb-3">
              <span className="flex size-8 items-center justify-center rounded-full bg-cyan-500 text-sm font-semibold text-white">V</span>
              <div>
                <p className="text-sm font-semibold text-slate-900">Voyage</p>
                <p className="text-xs text-slate-500">¿La registro así?</p>
              </div>
            </div>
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
                <Check className="size-4" aria-hidden /> Guardada en tu panel
              </div>
            </div>
          </div>
        </div>
      </div>
      <p className="mt-3 text-center text-xs text-slate-500">Ejemplo con datos ficticios</p>
    </div>
  );
}

function BadgeEstado({ pagado }: { pagado: boolean }) {
  return pagado ? (
    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700">
      <Check className="size-3" aria-hidden /> Pagado
    </span>
  ) : (
    <span className="inline-flex items-center rounded-full bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-700">Pendiente</span>
  );
}

/** Las miniaturas del producto de la cuadrícula: hechas con datos de ejemplo. */
function MiniCobros() {
  const filas = [
    { quien: "Diego Ríos", monto: "$62,000", pagado: true },
    { quien: "Carmen Ortega", monto: "$31,000", pagado: false },
    { quien: "Laura Mendoza", monto: "$12,500", pagado: false },
  ];
  return (
    <ul className="mt-5 divide-y divide-slate-100 rounded-xl border border-slate-200/80 bg-white">
      {filas.map(({ quien, monto, pagado }) => (
        <li key={quien} className="flex items-center gap-3 px-3 py-3 text-sm">
          <span className="min-w-0 flex-1">
            <span className="block truncate font-medium text-slate-900">{quien}</span>
            <span className="block text-xs text-slate-500">{monto}</span>
          </span>
          <BadgeEstado pagado={pagado} />
        </li>
      ))}
    </ul>
  );
}

function MiniComisiones() {
  const meses = [
    { mes: "Ago", alto: 36, valor: "$6,200" },
    { mes: "Sep", alto: 60, valor: "$9,800" },
    { mes: "Oct", alto: 92, valor: "$16,700" },
  ];
  return (
    <div className="mt-5 rounded-xl border border-slate-200/80 bg-white p-4">
      <p className="text-xs text-slate-500">Este mes</p>
      <p className="text-2xl font-semibold tracking-tight text-slate-950">$16,700</p>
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

function MiniRegistro() {
  return (
    <div className="mt-5 grid gap-3 sm:grid-cols-2">
      <div className="space-y-2 rounded-xl border border-slate-200/80 bg-slate-50 p-3 text-sm">
        <div className="ml-auto flex w-fit items-center gap-2 rounded-xl rounded-br-sm bg-cyan-600 px-3 py-2 text-white">
          <ImagenIcono className="size-4" aria-hidden /> pantallazo.png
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

function MiniDocumentosYRecordatorios() {
  return (
    <div className="mt-5 grid gap-3 sm:grid-cols-2">
      <ul className="space-y-2">
        {["itinerario-cancun.pdf", "voucher-hotel.pdf"].map((nombre) => (
          <li key={nombre} className="flex items-center gap-2.5 rounded-lg border border-slate-200/80 bg-white px-3 py-2.5 text-sm text-slate-800">
            <FileText className="size-4 shrink-0 text-cyan-600" aria-hidden />
            <span className="truncate">{nombre}</span>
          </li>
        ))}
      </ul>
      <div className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50/60 px-3.5 py-3 text-sm">
        <Bell className="size-4 shrink-0 text-amber-700" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className="block font-medium text-slate-900">Pagar a Mayoreo Sol</span>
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
    <div className="landing-raiz min-h-screen overflow-x-hidden bg-white text-slate-950 selection:bg-cyan-200/60">
      <header className="sticky top-0 z-20 border-b border-slate-200/80 bg-white/85 backdrop-blur-md">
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
          <div className="relative mx-auto grid max-w-6xl items-center gap-14 px-5 pb-20 pt-14 md:pb-32 md:pt-24 lg:grid-cols-2">
            <div>
              <p className="inline-flex items-center gap-2 rounded-full border border-cyan-200 bg-cyan-50 px-3.5 py-1.5 text-sm font-medium text-cyan-800">
                <Plane className="size-4" aria-hidden /> Para agencias de viajes
              </p>
              <h1 className="mt-4 text-4xl font-semibold leading-[1.08] tracking-tight sm:text-5xl">
                El CRM que <span className="text-cyan-600">se llena solo</span>, desde WhatsApp.
              </h1>
              <p className="mt-5 max-w-lg text-lg leading-relaxed text-slate-600">
                Reenvía un audio, un PDF o un mensaje. Voyage los convierte en cotizaciones, pagos y comisiones organizadas. Sin escribir una sola línea.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <BotonDemo className={BOTON_PRIMARIO} />
                <a href="#producto" className={BOTON_SECUNDARIO}>Ver el producto</a>
              </div>
              <p className="mt-4 text-sm text-slate-500">Nada se guarda sin tu visto bueno.</p>
            </div>
            <div>
              <MaquetaHero />
            </div>
          </div>
        </section>

        <section className={SECCION}>
          <h2 className={TITULO}>Que nada se pierda en el chat.</h2>
          <div className="mt-12 grid gap-5 md:grid-cols-2">
            <div className={`${TARJETA} bg-slate-50 p-7`}>
              <p className="font-mono text-xs uppercase tracking-[.16em] text-slate-500">Antes</p>
              <p className="mt-3 text-xl font-semibold">Tus clientes te escriben a todas horas.</p>
              <p className="mt-2 leading-relaxed text-slate-600">Una cotización se entierra entre cientos de mensajes. Cuando la buscas, el cliente ya compró con otro.</p>
            </div>
            <div className="rounded-2xl border border-cyan-200 bg-cyan-50/60 p-7">
              <p className="font-mono text-xs uppercase tracking-[.16em] text-cyan-700">Con Voyage</p>
              <p className="mt-3 text-xl font-semibold">Reenvías el mensaje y queda en orden.</p>
              <p className="mt-2 leading-relaxed text-slate-700">Quién es, a dónde va, cuánto es y qué falta cobrar. Todo en un solo lugar.</p>
            </div>
          </div>
          <div className="mt-10">
            <p className="text-sm font-medium text-slate-600">Reenvía lo que ya tienes, tal como te llegó</p>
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
              <Pieza icono={CheckCircle2} titulo="Registro por WhatsApp" texto="Reenvías, revisas y queda guardado." className="md:col-span-2">
                <MiniRegistro />
              </Pieza>
              <Pieza icono={Wallet} titulo="Cobros y saldos" texto="Quién ya pagó y quién falta.">
                <MiniCobros />
              </Pieza>
              <Pieza icono={Receipt} titulo="Comisiones por mes" texto="Cuánto ganas, venta por venta.">
                <MiniComisiones />
              </Pieza>
              <Pieza icono={Files} titulo="Documentos y recordatorios" texto="Cada archivo en su viaje, y tus fechas a la vista." className="md:col-span-2">
                <MiniDocumentosYRecordatorios />
              </Pieza>
            </ul>
            <p className="mt-6 text-xs text-slate-500">Los nombres y las cifras de estas miniaturas son de ejemplo.</p>
          </div>
        </section>

        <section className={SECCION}>
          <h2 className={TITULO}>Tú mantienes el control.</h2>
          <p className="mt-4 max-w-2xl text-lg leading-relaxed text-slate-600">Voyage procesa tu mensaje, pero nada se guarda hasta que tú le das el visto bueno.</p>
          <div className="mt-10 grid gap-10 md:grid-cols-2">
            <div className="flex gap-4">
              <ShieldCheck className="mt-1 size-6 shrink-0 text-cyan-600" aria-hidden />
              <div>
                <h3 className="text-xl font-semibold">Corriges antes de guardar</h3>
                <p className="mt-2 leading-relaxed text-slate-600">Si algo no quedó bien, lo cambias en el mismo chat.</p>
              </div>
            </div>
            <div className="flex gap-4">
              <Users className="mt-1 size-6 shrink-0 text-cyan-600" aria-hidden />
              <div>
                <h3 className="text-xl font-semibold">Cada quien ve lo suyo</h3>
                <p className="mt-2 leading-relaxed text-slate-600">Tu equipo escribe desde su WhatsApp y tú decides qué ve cada persona. Los datos son solo de tu agencia.</p>
              </div>
            </div>
          </div>
        </section>

        <section className="border-t border-slate-200/80 bg-slate-50">
          <div className="mx-auto max-w-3xl px-5 py-20 text-center md:py-32">
            <h2 className="text-3xl font-semibold tracking-tight sm:text-5xl">Tu agencia, en orden.</h2>
            <p className="mt-4 text-lg text-slate-600">Te enseñamos Voyage con tus propias cotizaciones.</p>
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
