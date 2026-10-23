/**
 * La página pública de Voyage (2026-10-18, Edgar: nombre «Voyage», sin precios por ahora, videos hechos con IA). Rediseño oscuro del 2026-10-23.
 *
 * La idea (Edgar, 2026-10-18): las agencias ya trabajan en WhatsApp y su CRM vive aparte, así que los datos quedan regados y las ventas se pierden enterradas en los chats. Voyage es el
 * CRM que se llena solo a partir de cómo ya trabajan. Es una herramienta para el equipo de la agencia: NO atiende a los clientes de la agencia, y la página nunca lo dice así.
 *
 * Título (Edgar, 2026-10-23): «El asistente inteligente que, desde WhatsApp y en segundos, …» y siete frases que giran (`FRASES`, `components/frases-hero.tsx`). Sin subtítulo: las frases hacen ese trabajo.
 *
 * Voz: frases cortas y español natural, enfocadas en el alivio del agente, sin «capturar» ni «flujos de trabajo».
 * Secciones: encabezado, hero, formatos, antes y con Voyage, la operación a la vista, el control, novedades y cierre.
 *
 * Todo lo que dice sale de lo que el producto hace hoy. Por eso NO hay: cifras de uso, de velocidad o de ahorro de tiempo (no se han medido; el p90 real de una respuesta pasa de 20 s),
 * «prueba gratis», precios (no están decididos), PDFs de cotización (Voyage no los genera), avisos automáticos a clientes (los mensajes de WhatsApp del panel salen ya escritos
 * y los envía la persona), logos ni testimonios (no existen), ni la palabra «piloto» ni el nombre de ninguna franquicia: a quién se le da acceso primero es decisión interna (Edgar, 2026-10-23).
 * Los datos de las miniaturas son de ejemplo y la página lo dice.
 *
 * **Un solo botón en cada lugar** (Edgar, 2026-10-23; los estudios consultados favorecen un solo camino por lugar): en el hero, «Ver Voyage en acción», que abre la demostración interactiva
 * (`components/demo-interactiva.tsx`: tres casos guionados con las frases que el bot de verdad escribe; es una simulación, no el bot en vivo); al final de la demostración y en el cierre,
 * «Pedir acceso», un chat de WhatsApp con el texto escrito y una referencia (`ref: demo`, `ref: cierre`) para saber por dónde llegan.
 *
 * Diseño (Edgar, 2026-10-23: de elite, oscuro): fondo `#09090B`, tarjetas de vidrio oscuro con borde sutil, texto `#FAFAFA` y gris `#A1A1AA`, un acento índigo para las acciones, esmeralda para el dinero
 * y los estados con colores de finanzas (cotización índigo, pagado verde, pendiente ámbar, vencido rojo). Geist. Los colores van fijos en este archivo (no usan la escala `cyan` que el tema del panel cambia),
 * y la página no tiene selector de color.
 *
 * Una cosa se llena sin tocar el diseño, arriba en este archivo: `NOVEDADES`, las entradas con fecha de lo que ya está en producción (lo verificable en lugar de cifras). Mismo criterio que el resto: solo lo que el producto hace hoy.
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
  Receipt,
  ShieldCheck,
  Users,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import { VoyageLogo } from "@/components/logo";
import { HeroEscena } from "@/components/hero-escena";
import { AbrirDemo } from "@/components/demo-interactiva";
import { FrasesHero } from "@/components/frases-hero";

const CONTACTO_NUMERO = "525518542255";   // el WhatsApp de Edgar (2026-10-18): la demostración y el cierre terminan en un chat con él
const ACCESO_HREF = (ref: string) => `https://wa.me/${CONTACTO_NUMERO}?text=` + encodeURIComponent(`Hola, quiero pedir acceso a Voyage para mi agencia (ref: ${ref})`);

/** Las frases que giran después de «El asistente inteligente que, desde WhatsApp y en segundos,» (Edgar, 2026-10-23). Todas en tercera persona: completan la oración. */
const FRASES = [
  "registra cotizaciones y ventas",
  "responde preguntas sobre el CRM",
  "guarda itinerarios, comprobantes y documentos",
  "anota abonos",
  "lleva la cuenta de las comisiones",
  "recuerda a quién dar seguimiento",
  "avisa de los pagos por vencer",
];

const NOVEDADES: { fecha: string; titulo: string; texto: string }[] = [
  { fecha: "22 oct", titulo: "Recordatorios que insisten", texto: "Si nadie responde a un recordatorio, se le vuelve a avisar a la persona cada día a las 9:00, hasta tres veces." },
  { fecha: "22 oct", titulo: "Comisiones por cobrar", texto: "Una sección nueva con lo que falta por cobrar de cada comisión, y el comprobante con fecha opcional." },
  { fecha: "22 oct", titulo: "Fechas que cuadran", texto: "Voyage no guarda una cotización con salida anterior al día en que se hizo, ni una venta con fecha que aún no llega." },
  { fecha: "20 oct", titulo: "Un solo asistente", texto: "Registrar, consultar y ver tus comisiones se hace en la misma conversación de WhatsApp." },
];

const FORMAS: { icono: LucideIcon; texto: string }[] = [
  { icono: ClipboardPaste, texto: "Mensaje de texto" },
  { icono: Mic, texto: "Nota de voz" },
  { icono: MessageCircle, texto: "Chat exportado" },
  { icono: FileText, texto: "PDF" },
  { icono: ImagenIcono, texto: "Captura" },
  { icono: Link2, texto: "Enlace" },
];

// Colores y medidas de la página. Texto: títulos INK, cuerpo CUERPO, apoyo APOYO (todos ≥ 7:1 sobre el fondo; el botón índigo-600 con texto blanco ≈ 6.3:1).
const INK = "text-[#FAFAFA]";
const CUERPO = "text-zinc-300";
const APOYO = "text-[#A1A1AA]";
const BORDE = "border-zinc-800";
const SECCION = "mx-auto max-w-6xl px-5 py-20 md:py-28";
const TITULO = `max-w-2xl text-3xl font-semibold tracking-[-0.03em] ${INK} sm:text-4xl`;
const ETIQUETA = `font-mono text-xs uppercase tracking-[.16em] ${APOYO}`;
const BOTON = "inline-flex min-h-12 items-center justify-center gap-2 rounded-full bg-indigo-600 px-7 text-base font-medium text-white shadow-[0_0_0_1px_rgba(255,255,255,.08)_inset,0_8px_24px_-8px_rgba(99,102,241,.6)] transition hover:bg-indigo-500 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-400";
const TARJETA = `rounded-2xl border ${BORDE} bg-zinc-900/60 shadow-[0_20px_50px_-20px_rgba(0,0,0,.6)] backdrop-blur-md`;
const MINI = `mt-5 rounded-xl border ${BORDE} bg-zinc-950/70 p-4`;

function Marca() {
  return (
    <div className="flex items-center gap-2.5">
      <VoyageLogo size={28} className="text-indigo-400" />
      <span className={`text-sm font-semibold tracking-tight ${INK}`}>Voyage</span>
    </div>
  );
}

/** Las miniaturas de la cuadrícula: la apariencia de la interfaz del panel (etiqueta en mayúsculas, cifra, filas), con datos de ejemplo. */
function EtiquetaPanel({ children }: { children: React.ReactNode }) {
  return <p className={ETIQUETA}>{children}</p>;
}

function MiniSeguimientos() {
  const filas = [
    { nombre: "Abraham Salas", destino: "Cancún", hace: "hace 3 días" },
    { nombre: "Carmen Ortega", destino: "Mérida", hace: "hace 5 días" },
    { nombre: "Ana Torres", destino: "Oaxaca", hace: "hace 6 días" },
  ];
  return (
    <div className={MINI}>
      <EtiquetaPanel>Cotizaciones por seguir</EtiquetaPanel>
      <ul className="mt-3 divide-y divide-zinc-800">
        {filas.map(({ nombre, destino, hace }) => (
          <li key={nombre} className="flex items-center gap-3 py-2.5 text-sm">
            <span className="min-w-0 flex-1">
              <span className={`block truncate font-medium ${INK}`}>{nombre}</span>
              <span className={`block truncate text-xs ${APOYO}`}>{destino} · {hace}</span>
            </span>
            <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-indigo-500/10 text-indigo-300" aria-hidden>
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
    <div className={MINI}>
      <EtiquetaPanel>Comisión</EtiquetaPanel>
      <p className={`mt-1 text-2xl font-semibold tracking-tight ${INK}`}>$16,700 <span className={`text-xs font-normal ${APOYO}`}>MXN</span></p>
      <p className="text-xs text-emerald-400">↗ +18% · vs mes pasado</p>
      <div className="mt-4 flex items-end gap-3">
        {meses.map(({ mes, alto, valor }) => (
          <div key={mes} className="flex flex-1 flex-col items-center justify-end gap-1">
            <span className={`text-xs ${APOYO}`}>{valor}</span>
            <div className="w-full rounded-t-md bg-gradient-to-t from-emerald-600 to-emerald-400" style={{ height: alto }} />
            <span className={`text-xs ${APOYO}`}>{mes}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function MiniCobros() {
  const filas = [
    { nombre: "Diego Ríos", dato: "Pagó $62,000", insignia: "Pagado", clase: "bg-emerald-500/10 text-emerald-400" },
    { nombre: "Carmen Ortega", dato: "Falta $31,000", insignia: "Esta semana", clase: "bg-amber-500/10 text-amber-400" },
    { nombre: "Abraham Salas", dato: "Falta $12,500", insignia: "Vencido", clase: "bg-red-500/10 text-red-400" },
  ];
  return (
    <div className={MINI}>
      <EtiquetaPanel>Cobros</EtiquetaPanel>
      <ul className="mt-3 divide-y divide-zinc-800">
        {filas.map(({ nombre, dato, insignia, clase }) => (
          <li key={nombre} className="flex items-center gap-3 py-2.5 text-sm">
            <span className="min-w-0 flex-1">
              <span className={`block truncate font-medium ${INK}`}>{nombre}</span>
              <span className={`block text-xs ${APOYO}`}>{dato}</span>
            </span>
            <span className={`rounded-full px-2.5 py-1 text-xs font-medium ${clase}`}>{insignia}</span>
          </li>
        ))}
      </ul>
      <div className="mt-3 flex items-center gap-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2.5 text-sm">
        <Bell className="size-4 shrink-0 text-amber-400" aria-hidden />
        <span className="min-w-0 flex-1">
          <span className={`block font-medium ${INK}`}>Pagar a Expedia</span>
          <span className="block text-xs text-amber-300">Vence el viernes 24</span>
        </span>
      </div>
    </div>
  );
}

function Pieza({ icono: Icono, titulo, texto, children }: { icono: LucideIcon; titulo: string; texto: string; children?: React.ReactNode }) {
  return (
    <li className={`${TARJETA} flex flex-col p-6`}>
      <span className="flex size-10 items-center justify-center rounded-full bg-indigo-500/10 text-indigo-300">
        <Icono className="size-5" aria-hidden />
      </span>
      <h3 className={`mt-4 text-lg font-semibold ${INK}`}>{titulo}</h3>
      <p className={`mt-1.5 text-sm leading-relaxed ${CUERPO}`}>{texto}</p>
      {children}
    </li>
  );
}

export function Landing() {
  return (
    <div className={`landing-raiz min-h-screen overflow-x-hidden bg-[#09090B] ${INK} [color-scheme:dark] selection:bg-indigo-500/40`}>
      <header className={`sticky top-0 z-20 border-b ${BORDE} bg-[#09090B]/80 backdrop-blur-md`}>
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-5">
          <Marca />
          <nav className="flex items-center gap-1">
            <a href="#producto" className={`hidden min-h-11 items-center px-3 text-sm ${APOYO} transition hover:text-white sm:flex`}>Producto</a>
            <a href="#novedades" className={`hidden min-h-11 items-center px-3 text-sm ${APOYO} transition hover:text-white sm:flex`}>Novedades</a>
            <Link href="/login" className={`flex min-h-11 items-center px-3 text-sm font-medium ${INK} transition hover:text-indigo-300`}>Entrar</Link>
          </nav>
        </div>
      </header>

      <main>
        <section className="relative">
          <div aria-hidden className="pointer-events-none absolute left-1/2 top-0 size-[44rem] -translate-x-1/2 -translate-y-1/3 rounded-full bg-indigo-600/15 blur-3xl" />
          <div className="relative mx-auto grid max-w-6xl items-center gap-6 px-5 py-8 lg:min-h-[calc(100svh-4rem)] lg:grid-cols-2 lg:gap-x-14 lg:gap-y-0 lg:py-6">
            <div className="lg:col-start-1 lg:row-start-1 lg:self-end">
              <h1 className={`text-4xl font-semibold leading-[1.08] tracking-[-0.03em] ${INK} sm:text-5xl lg:text-[2.75rem]`}>
                El asistente inteligente que, desde WhatsApp y en segundos,
                <span className="mt-1 block">
                  <FrasesHero frases={FRASES} />
                </span>
              </h1>
            </div>
            <div className="lg:col-start-2 lg:row-span-2 lg:row-start-1">
              <HeroEscena />
            </div>
            <div className="lg:col-start-1 lg:row-start-2 lg:self-start">
              <div className="mt-8">
                <AbrirDemo className={BOTON} numero={CONTACTO_NUMERO} />
              </div>
              <p className={`mt-4 text-sm ${APOYO}`}>Sin llenar formularios. Nada se guarda sin que lo confirmes.</p>
            </div>
          </div>
        </section>

        <section className={`border-y ${BORDE}`}>
          <div className="mx-auto max-w-6xl px-5 py-10">
            <p className={ETIQUETA}>Reenvía lo que ya tienes</p>
            <ul className="mt-4 flex flex-wrap gap-2.5">
              {FORMAS.map(({ icono: Icono, texto }) => (
                <li key={texto} className={`flex min-h-11 items-center gap-2 rounded-full border ${BORDE} bg-zinc-900/60 px-4 text-sm ${INK}`}>
                  <Icono className="size-4 text-indigo-400" aria-hidden />
                  {texto}
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className={SECCION}>
          <h2 className={TITULO}>Que nada se pierda en el chat.</h2>
          <div className="mt-12 grid gap-5 md:grid-cols-2">
            <div className={`${TARJETA} p-7`}>
              <p className={ETIQUETA}>Antes</p>
              <p className={`mt-3 text-xl font-semibold ${INK}`}>Los clientes escriben a todas horas.</p>
              <p className={`mt-2 leading-relaxed ${CUERPO}`}>Una cotización se entierra entre cientos de mensajes. Cuando la buscas, el cliente ya se enfrió.</p>
            </div>
            <div className="rounded-2xl border border-indigo-500/30 bg-indigo-500/10 p-7 backdrop-blur-md">
              <p className="font-mono text-xs uppercase tracking-[.16em] text-indigo-300">Con Voyage</p>
              <p className={`mt-3 text-xl font-semibold ${INK}`}>Reenvías el mensaje y queda en orden.</p>
              <p className={`mt-2 leading-relaxed ${CUERPO}`}>Quién es, a dónde va, cuánto es y qué falta cobrar. Todo en un solo lugar.</p>
            </div>
          </div>
        </section>

        <section id="producto" className={`scroll-mt-16 border-y ${BORDE} bg-zinc-900/30`}>
          <div className={SECCION}>
            <h2 className={TITULO}>La operación, a la vista</h2>
            <ul className="mt-12 grid gap-5 md:grid-cols-3">
              <Pieza icono={MessageCircle} titulo="Seguimientos" texto="Cotizaciones por seguir, con el mensaje de WhatsApp listo.">
                <MiniSeguimientos />
              </Pieza>
              <Pieza icono={Receipt} titulo="Comisiones" texto="Cuánto ganas por comisiones, mes con mes, y cuáles faltan por cobrar.">
                <MiniComisiones />
              </Pieza>
              <Pieza icono={Wallet} titulo="Control de cobros" texto="Quién ya pagó, quién falta y qué venció.">
                <MiniCobros />
              </Pieza>
            </ul>
            <p className={`mt-6 text-xs ${APOYO}`}>Los nombres y las cifras de estas miniaturas son de ejemplo.</p>
          </div>
        </section>

        <section className={SECCION}>
          <h2 className={TITULO}>El control es de la agencia.</h2>
          <p className={`mt-4 max-w-2xl text-lg leading-relaxed ${CUERPO}`}>Voyage procesa el mensaje, pero nada se guarda hasta confirmar.</p>
          <div className="mt-10 grid gap-10 md:grid-cols-2">
            <div className="flex gap-4">
              <ShieldCheck className="mt-1 size-6 shrink-0 text-indigo-400" aria-hidden />
              <div>
                <h3 className={`text-xl font-semibold ${INK}`}>Corrección antes de guardar</h3>
                <p className={`mt-2 leading-relaxed ${CUERPO}`}>Si algo no quedó bien, se cambia en el mismo chat.</p>
              </div>
            </div>
            <div className="flex gap-4">
              <Users className="mt-1 size-6 shrink-0 text-indigo-400" aria-hidden />
              <div>
                <h3 className={`text-xl font-semibold ${INK}`}>Permisos por persona</h3>
                <p className={`mt-2 leading-relaxed ${CUERPO}`}>El equipo escribe desde WhatsApp y la administración decide qué información ve cada persona. Los datos son solo de la agencia.</p>
              </div>
            </div>
          </div>
        </section>

        <section id="novedades" className={`scroll-mt-16 border-t ${BORDE} bg-zinc-900/30`}>
          <div className={SECCION}>
            <h2 className={TITULO}>Novedades</h2>
            <p className={`mt-4 max-w-2xl text-lg leading-relaxed ${CUERPO}`}>Lo que Voyage ya hace en producción, con su fecha.</p>
            <ol className={`mt-10 divide-y divide-zinc-800 border-y ${BORDE}`}>
              {NOVEDADES.map(({ fecha, titulo, texto }) => (
                <li key={titulo} className="grid gap-1 py-5 sm:grid-cols-[7rem_1fr] sm:gap-8">
                  <span className={ETIQUETA}>{fecha}</span>
                  <div>
                    <h3 className={`text-lg font-semibold ${INK}`}>{titulo}</h3>
                    <p className={`mt-1 leading-relaxed ${CUERPO}`}>{texto}</p>
                  </div>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section className="relative overflow-hidden border-t border-zinc-800">
          <div aria-hidden className="pointer-events-none absolute left-1/2 top-1/2 size-[36rem] -translate-x-1/2 -translate-y-1/2 rounded-full bg-indigo-600/15 blur-3xl" />
          <div className="relative mx-auto max-w-3xl px-5 py-20 text-center md:py-28">
            <h2 className={`text-3xl font-semibold tracking-[-0.03em] ${INK} sm:text-5xl`}>Pídelo para tu agencia.</h2>
            <p className={`mt-4 text-lg ${APOYO}`}>Te contesta una persona por WhatsApp.</p>
            <div className="mt-8">
              <a href={ACCESO_HREF("cierre")} className={BOTON}>
                Pedir acceso <ArrowRight className="size-4" aria-hidden />
              </a>
            </div>
          </div>
        </section>
      </main>

      <footer className={`border-t ${BORDE}`}>
        <div className={`mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-5 py-8 text-sm ${APOYO}`}>
          <Marca />
          <nav className="flex items-center gap-1">
            <Link href="/privacy" className="flex min-h-11 items-center px-3 transition hover:text-white">Privacidad</Link>
            <Link href="/terms" className="flex min-h-11 items-center px-3 transition hover:text-white">Términos</Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}
