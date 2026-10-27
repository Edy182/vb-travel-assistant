"use client";

/**
 * La demostración interactiva de la página pública (2026-10-23, Edgar: «vamos con todo»).
 *
 * Un botón abre una ventana con dos mitades: a la izquierda la conversación de WhatsApp con Voyage y a la derecha el panel del CRM que se llena con ella. Hay tres escenarios (los que más pesan de lo que el producto hace hoy):
 * 1. **Registrar desde lo que ya tienen**: un PDF o una captura, Voyage propone la cotización y la persona confirma. Voyage REGISTRA la cotización del mayorista, no la genera ni le pone precio.
 * 2. **Pregúntale a tu CRM**: «¿cuánto llevo vendido este mes?», «¿cuál es el saldo de Norma?», «¿y mi comisión por cobrar?», con las cifras de la base. (Antes había un caso aparte, «Mis comisiones»: es una consulta como las demás, Edgar 2026-10-25.)
 * 3. **Recordatorios**: se crea uno por chat («recuérdame dar seguimiento a Norma el jueves a las 10»), llega el aviso a su hora con los botones «Ya lo hice» y «Posponer», y el panel muestra las cifras y la barra de estados de los recordatorios. Es lo que el producto hace hoy (doc 11).
 *
 * **Es una simulación guionada, no el bot en vivo, a propósito.** Un cuadro de texto libre conectado al modelo en una página pública es un gasto sin tope y una puerta de abuso (instrucciones escondidas, uso por terceros); además, lo que se ve aquí
 * son las frases que el bot de verdad escribe, y nada que no haga: no hay cifras de tiempo ni de ahorro (no se han medido para esta página), ni «cotiza solo». Los datos son ficticios y la ventana lo dice. Un escenario en vivo, con límites, sería otra
 * versión.
 *
 * 4. **Métricas** (2026-10-25, Edgar): sin chat; las cinco tomas del tablero (cifras, destinos, seguimiento, por cobrar, viajes por salir) una tras otra, con cifras inventadas como todo lo demás.
 *
 * **Al terminar un escenario** sale la tarjeta de cierre con un solo botón, «Pedir acceso»: abre un chat de WhatsApp (en una pestaña nueva) con el texto ya escrito y una referencia al final (`ref: demo`) para saber por dónde llegan (Edgar contesta): no hay formulario ni se
 * guarda nada aquí. Un solo camino para todos (Edgar, 2026-10-23): a quién se le da acceso primero es decisión interna, la página no lo cuenta. La activación real es de otra forma (el dueño agrega a la persona en «Equipo»; un mensaje que inicia el negocio necesita su plantilla aprobada por Meta), y por eso el botón «pide» y no «activa solo».
 *
 * Colores (Edgar, 2026-10-23): la ventana es CLARA sobre la página oscura, como el producto real (el panel es claro) y como lo hacen Perk, Stripe, Vercel y Funnelchat con su producto; el chat se ve como WhatsApp de verdad
 * (verde oscuro arriba, burbujas blancas y verde claro sobre el beige) y el color de la marca (azul o rosa, según el selector) va en los botones y las filas resaltadas. Se probaron una versión oscura en gris y otra en índigo profundo: no gustaron.
 *
 * Burbujas grandes (Edgar, 2026-10-25): texto de 15.5 px y tarjetas y panel un punto más grandes, para que se lea sin acercar la pantalla ni en el celular.
 *
 * Accesibilidad: es un diálogo (`role="dialog"`, Escape lo cierra, el foco entra y vuelve al botón), con «reducir movimiento» la conversación sale completa y sin esperas, y todo se alcanza con teclado.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { ArrowRight, FileText, MessageCircle, RotateCcw, X } from "lucide-react";

type Fila = [string, string];
type Contenido =
  | { tipo: "texto"; texto: string }
  | { tipo: "archivo"; nombre: string }
  | { tipo: "tarjeta"; titulo: string; filas: Fila[]; pregunta?: string }
  | { tipo: "hora"; texto: string }
  | { tipo: "aviso"; titulo: string; texto: string; botones: string[] };

type Paso = { quien: "persona" | "voyage"; espera: number; contenido: Contenido };
type VistaPanel = "viajes" | "ventas" | "recordatorios" | "avisos";
type Escenario = { id: string; nombre: string; corto: string; resumen: string; pasos: Paso[]; panel: VistaPanel; modo?: "metricas" };

const ESCENARIOS: Escenario[] = [
  {
    id: "registrar",
    nombre: "Registrar",
    corto: "Registrar",
    resumen: "Cotizaciones y ventas",
    panel: "viajes",
    pasos: [
      { quien: "persona", espera: 600, contenido: { tipo: "archivo", nombre: "Cotizacion_Cancun.pdf" } },
      { quien: "voyage", espera: 1700, contenido: { tipo: "tarjeta", titulo: "Esto entendí de la cotización", filas: [["Cliente", "Bianca Maya"], ["Destino", "Cancún"], ["Precio", "$45,000"], ["Comisión", "$4,500"]] } },
      { quien: "persona", espera: 1500, contenido: { tipo: "texto", texto: "Confirmar" } },
      { quien: "voyage", espera: 900, contenido: { tipo: "texto", texto: "Listo, la registré." } },
    ],
  },
  {
    id: "preguntar",
    nombre: "Consulta tu CRM",
    corto: "Consultar",
    resumen: "Pregunta por tus ventas",
    panel: "ventas",
    pasos: [
      { quien: "persona", espera: 600, contenido: { tipo: "texto", texto: "¿Cuánto llevo vendido este mes?" } },
      { quien: "voyage", espera: 1500, contenido: { tipo: "texto", texto: "Llevas $90,000 en 2 ventas." } },
      { quien: "persona", espera: 1300, contenido: { tipo: "texto", texto: "¿Y cuál es el saldo de Norma?" } },
      { quien: "voyage", espera: 1500, contenido: { tipo: "texto", texto: "Norma tiene un saldo de $40,000." } },
      { quien: "persona", espera: 1300, contenido: { tipo: "texto", texto: "¿Y mi comisión por cobrar?" } },
      { quien: "voyage", espera: 1500, contenido: { tipo: "texto", texto: "Tienes $5,000 por cobrar." } },
    ],
  },
  {
    id: "avisos",
    nombre: "Avisos automáticos",
    corto: "Avisos",
    resumen: "Te avisa sin que se lo pidas",
    panel: "avisos",
    pasos: [
      { quien: "voyage", espera: 700, contenido: { tipo: "hora", texto: "Lunes, 9:00" } },
      { quien: "voyage", espera: 700, contenido: { tipo: "aviso", titulo: "Aviso de Voyage", texto: "La cotización de Bianca Maya a Cancún lleva 3 días sin respuesta. Dime cómo va para actualizar su estado.", botones: ["Sigue interesado", "Aceptó", "Se cayó"] } },
      { quien: "persona", espera: 1600, contenido: { tipo: "texto", texto: "Sigue interesado" } },
      { quien: "voyage", espera: 1200, contenido: { tipo: "aviso", titulo: "", texto: "Anotado: sigue interesado. ¿Te redacto un mensaje para Bianca?", botones: ["Sí, redáctalo", "No, gracias"] } },
      { quien: "persona", espera: 1500, contenido: { tipo: "texto", texto: "Sí, redáctalo" } },
      { quien: "voyage", espera: 1700, contenido: { tipo: "texto", texto: "Hola Bianca, ¿cómo estás? ¿Pudiste ver la cotización a Cancún que te mandé? Cualquier duda o cambio que quieras, aquí estoy. Ana" } },
      { quien: "voyage", espera: 1800, contenido: { tipo: "hora", texto: "Sábado, 9:00" } },
      { quien: "voyage", espera: 700, contenido: { tipo: "aviso", titulo: "Aviso de Voyage", texto: "Mañana Bianca Maya viaja a Cancún. Si viaja en avión, hoy puede hacer su check-in en línea. ¿Te redacto el mensaje para avisarle?", botones: ["Sí, redáctalo", "No, gracias"] } },
      { quien: "persona", espera: 1600, contenido: { tipo: "texto", texto: "Sí, redáctalo" } },
      { quien: "voyage", espera: 1700, contenido: { tipo: "texto", texto: "Hola Bianca, mañana 20 de diciembre sales a Cancún. Hoy puedes hacer tu check-in en línea desde la página o la app de tu aerolínea. Lleva tu identificación oficial y sal con tiempo al aeropuerto. ¡Buen viaje! Ana" } },
    ],
  },
  {
    id: "recordatorios",
    nombre: "Recordatorios",
    corto: "Recordatorios",
    resumen: "Que nada se te pase",
    panel: "recordatorios",
    pasos: [
      { quien: "persona", espera: 600, contenido: { tipo: "texto", texto: "Recuérdame dar seguimiento a Norma el jueves a las 10" } },
      { quien: "voyage", espera: 1500, contenido: { tipo: "tarjeta", titulo: "Esto entendí del recordatorio", pregunta: "¿Lo apunto así?", filas: [["Qué", "Dar seguimiento a Norma"], ["Cuándo", "Jueves, 10:00"]] } },
      { quien: "persona", espera: 1400, contenido: { tipo: "texto", texto: "Confirmar" } },
      { quien: "voyage", espera: 900, contenido: { tipo: "texto", texto: "Listo, te aviso el jueves." } },
      { quien: "voyage", espera: 1800, contenido: { tipo: "hora", texto: "Jueves, 10:00" } },
      { quien: "voyage", espera: 700, contenido: { tipo: "aviso", titulo: "Recordatorio de Voyage", texto: "Dar seguimiento a Norma.", botones: ["Ya lo hice", "Posponer"] } },
      { quien: "persona", espera: 1500, contenido: { tipo: "texto", texto: "Ya lo hice" } },
      { quien: "voyage", espera: 900, contenido: { tipo: "texto", texto: "Anotado." } },
    ],
  },
  // Without chat: the dashboard's own visuals, one after another (the same five shots as the franchise video, with made-up figures).
  { id: "metricas", nombre: "Métricas", corto: "Métricas", resumen: "Tus números a la vista", panel: "viajes", pasos: [], modo: "metricas" },
];

/** Cuántos pasos hay que haber mostrado para que cada pieza del panel aparezca (las filas nuevas y los resaltados). */
const PANEL_DESDE = { viajes: 4, ventas: 4 } as const;


function Burbuja({ paso, indice }: { paso: Paso; indice: number }) {
  const mia = paso.quien === "persona";
  const c = paso.contenido;
  const base = mia ? "ml-auto rounded-2xl rounded-br-sm bg-[#D9FDD3] text-slate-900 shadow-sm" : "mr-auto rounded-2xl rounded-bl-sm bg-white text-slate-800 shadow-sm";
  if (c.tipo === "hora") {
    return (
      <motion.li layout initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="mx-auto my-1 rounded-full bg-white/70 px-3 py-1 text-[12.5px] font-medium text-slate-600 shadow-sm" data-paso={indice}>
        {c.texto}
      </motion.li>
    );
  }
  return (
    <motion.li
      layout
      initial={{ opacity: 0, y: 10, scale: 0.98 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ duration: 0.25, ease: "easeOut" }}
      className={`max-w-[92%] px-4 py-3 text-[15.5px] leading-snug ${base}`}
      data-paso={indice}
    >
      {c.tipo === "texto" ? c.texto : null}
      {c.tipo === "archivo" ? (
        <span className="flex items-center gap-2">
          <FileText className="size-5 shrink-0" aria-hidden /> {c.nombre}
        </span>
      ) : null}
      {c.tipo === "tarjeta" ? (
        <span className="block">
          <span className="block text-[13px] font-medium text-slate-500">{c.titulo}</span>
          <dl className="mt-2 space-y-1.5">
            {c.filas.map(([k, v]) => (
              <div key={k} className="flex justify-between gap-4">
                <dt className="text-slate-500">{k}</dt>
                <dd className="font-medium text-slate-900">{v}</dd>
              </div>
            ))}
          </dl>
          <span className="mt-3 block text-[14px] font-medium text-slate-700">{c.pregunta ?? "¿La registro así?"}</span>
          <span className="mt-2 flex gap-2" aria-hidden>
            <span className="rounded-md bg-cyan-600 px-4 py-2 text-[14px] font-semibold text-white">Confirmar</span>
            <span className="rounded-md border border-slate-300 px-4 py-2 text-[14px] font-medium text-slate-700">Corregir</span>
          </span>
        </span>
      ) : null}
      {c.tipo === "aviso" ? (
        <span className="block">
          {c.titulo ? <span className="block text-[13px] font-semibold text-slate-500">{c.titulo}</span> : null}
          <span className={`block ${c.titulo ? "mt-1" : ""}`}>{c.texto}</span>
          <span className="mt-3 flex flex-col gap-1.5" aria-hidden>
            {c.botones.map((boton) => (
              <span key={boton} className="rounded-lg border border-slate-200 bg-slate-50 py-2 text-center text-[14px] font-semibold text-cyan-700">{boton}</span>
            ))}
          </span>
        </span>
      ) : null}
    </motion.li>
  );
}

function Escribiendo() {
  return (
    <motion.li initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="mr-auto flex items-center gap-1.5 rounded-2xl rounded-bl-sm bg-white px-4 py-3.5 shadow-sm" aria-label="Voyage está escribiendo">
      {[0, 1, 2].map((i) => (
        <motion.span key={i} className="size-2 rounded-full bg-slate-400" animate={{ opacity: [0.3, 1, 0.3] }} transition={{ duration: 1, repeat: Infinity, delay: i * 0.18 }} />
      ))}
    </motion.li>
  );
}

const ETIQUETA = "font-mono text-[11px] uppercase tracking-[.16em] text-slate-500";

function Cifra({ etiqueta, valor, pie, resaltada, compacta }: { etiqueta: string; valor: string; pie?: string; resaltada?: boolean; compacta?: boolean }) {
  return (
    <motion.div animate={{ scale: resaltada ? 1.02 : 1 }} className={`rounded-xl border p-3 ${resaltada ? "border-cyan-300 bg-cyan-50" : "border-slate-200 bg-white"}`}>
      <p className={compacta ? "whitespace-nowrap font-mono text-[10.5px] uppercase tracking-[.04em] text-slate-500" : ETIQUETA}>{etiqueta}</p>   {/* tres celdas por fila: la etiqueta no baja de línea */}
      <p className="mt-1 text-xl font-semibold tracking-tight text-slate-950">{valor}</p>
      {pie ? <p className="text-[12.5px] text-slate-500">{pie}</p> : null}
    </motion.div>
  );
}

const INSIGNIA: Record<string, string> = { "Cotización": "bg-cyan-100 text-cyan-800", Pagado: "bg-emerald-50 text-emerald-700", Pendiente: "bg-amber-50 text-amber-700", Hecho: "bg-emerald-50 text-emerald-700", Pospuesto: "bg-slate-100 text-slate-600" };

function FilaViaje({ nombre, destino, monto, estado, nueva, aparte }: { nombre: string; destino: string; monto: string; estado: string; nueva?: boolean; aparte?: boolean }) {
  return (
    <motion.li
      layout
      initial={nueva ? { opacity: 0, y: -12 } : false}
      animate={{ opacity: 1, y: 0 }}
      className={`flex items-center gap-2.5 rounded-lg border px-3 py-2 ${aparte ? "max-sm:hidden" : ""} ${nueva ? "border-cyan-300 bg-cyan-50" : "border-slate-200 bg-white"}`}
    >
      <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-slate-100 text-[11px] font-medium text-slate-600">{nombre.split(" ").map((p) => p[0]).slice(0, 2).join("")}</span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[14.5px] font-medium text-slate-900">{nombre}</span>
        <span className="block truncate text-[12.5px] text-slate-500">{destino}</span>
      </span>
      <span className="text-right">
        <span className="block text-[14.5px] font-medium text-slate-900">{monto}</span>
        <span className={`inline-block rounded-full px-1.5 py-px text-[12.5px] font-medium ${INSIGNIA[estado.startsWith("Saldo") ? "Pendiente" : estado] ?? "text-slate-500"}`}>{estado}</span>
      </span>
    </motion.li>
  );
}

function Panel({ vista, mostrados }: { vista: VistaPanel; mostrados: number }) {
  const listo = vista === "recordatorios" || vista === "avisos" ? false : mostrados >= PANEL_DESDE[vista];
  const apuntado = mostrados >= 4;   // «Recordatorios»: el nuevo ya está apuntado
  const hecho = mostrados >= 8;      // y ya se marcó como hecho
  return (
    <div className="flex h-full flex-col gap-3 rounded-2xl border border-slate-200 bg-slate-50 p-4 max-sm:gap-2 max-sm:p-3">
      <p className="border-b border-slate-200 pb-2 text-[13px] font-semibold text-slate-900">Voyage · Panel</p>
      {vista === "viajes" ? (
        <>
          <Cifra etiqueta="Cotizaciones abiertas" valor={listo ? "3" : "2"} resaltada={listo} />
          <p className={ETIQUETA}>Viajes recientes</p>
          <ul className="space-y-2">
            <AnimatePresence initial={false}>
              {listo ? <FilaViaje key="nueva" nombre="Bianca Maya" destino="Cancún · 20 dic" monto="$45,000" estado="Cotización" nueva /> : null}
            </AnimatePresence>
            <FilaViaje nombre="Diego Ríos" destino="Los Cabos" monto="$62,000" estado="Pagado" aparte />
            <FilaViaje nombre="Carmen Ortega" destino="Mérida" monto="$31,000" estado="Pendiente" aparte />
          </ul>
        </>
      ) : null}
      {vista === "ventas" ? (
        <>
          <div className="grid grid-cols-2 gap-2">
            <Cifra etiqueta="Vendido este mes" valor="$90,000" resaltada={mostrados >= 2} />
            <Cifra etiqueta="Por cobrar a clientes" valor={listo ? "$40,000" : "—"} resaltada={listo} />
            <div className="col-span-2">
              <Cifra etiqueta="Comisión por cobrar" valor={mostrados >= 6 ? "$5,000" : "—"} resaltada={mostrados >= 6} />
            </div>
          </div>
          <p className={ETIQUETA}>Ventas</p>
          <ul className="space-y-2">
            <FilaViaje nombre="Norma Beltrán Ríos" destino="Los Cabos" monto="$50,000" estado={listo ? "Saldo $40,000" : "Venta"} nueva={listo} />
            <FilaViaje nombre="Marisol Gómez Rey" destino="Cancún · pagada" monto="$40,000" estado="Pagado" aparte />
          </ul>
        </>
      ) : null}
      {vista === "recordatorios" ? (
        <>
          <div className="grid grid-cols-3 gap-2">
            <Cifra compacta etiqueta="Abiertos" valor={hecho ? "3" : apuntado ? "4" : "3"} resaltada={apuntado && !hecho} />
            <Cifra compacta etiqueta="Vencen hoy" valor="1" />
            <Cifra compacta etiqueta="Hechos" valor={hecho ? "6" : "5"} resaltada={hecho} />
          </div>
          <p className={ETIQUETA}>Recordatorios</p>
          <ul className="space-y-2">
            <AnimatePresence initial={false}>
              {apuntado ? <FilaViaje key="nuevo" nombre="Dar seguimiento a Norma" destino="Jueves, 10:00" monto="" estado={hecho ? "Hecho" : "Pendiente"} nueva /> : null}
            </AnimatePresence>
            <FilaViaje nombre="Pedir pasaportes a Marisol Gómez" destino="vie 30 oct · 9:00" monto="" estado="Pendiente" aparte />
            <FilaViaje nombre="Cobrar abono a Luis Ramos" destino="lun 2 nov · 11:00" monto="" estado="Pospuesto" aparte />
          </ul>
        </>
      ) : null}
      {vista === "avisos" ? (
        <>
          <div className="grid grid-cols-2 gap-2">
            <Cifra etiqueta="Sin respuesta" valor={mostrados >= 3 ? "0" : "1"} resaltada={mostrados >= 2 && mostrados < 3} />
            <Cifra etiqueta="Viajan mañana" valor={mostrados >= 8 ? "1" : "0"} resaltada={mostrados >= 8} />
          </div>
          <p className={ETIQUETA}>Avisos</p>
          <ul className="space-y-2">
            <AnimatePresence initial={false}>
              {mostrados >= 8 ? <FilaViaje key="checkin" nombre="Bianca Maya" destino="Viaja mañana · Cancún" monto="" estado="Check-in" nueva /> : null}
              {mostrados >= 2 ? <FilaViaje key="seguimiento" nombre="Bianca Maya" destino="Cancún · 3 días sin respuesta" monto="" estado={mostrados >= 3 ? "Sigue interesado" : "Sin respuesta"} nueva={mostrados < 3} /> : null}
            </AnimatePresence>
            <FilaViaje nombre="Diego Ríos" destino="Los Cabos · pago por vencer" monto="" estado="Aviso" aparte />
          </ul>
        </>
      ) : null}
    </div>
  );
}

const MXN = (n: number) => `$${n.toLocaleString("en-US")}`;

function Aro({ pct }: { pct: number }) {
  const r = 34, c = 2 * Math.PI * r;
  return (
    <svg width="84" height="84" viewBox="0 0 84 84" className="shrink-0" aria-hidden>
      <circle cx="42" cy="42" r={r} fill="none" strokeWidth="11" className="stroke-cyan-100" />
      <circle cx="42" cy="42" r={r} fill="none" strokeWidth="11" strokeLinecap="round" strokeDasharray={`${(c * pct) / 100} ${c}`} transform="rotate(-90 42 42)" className="stroke-cyan-600" />
    </svg>
  );
}

const TARJETA = "rounded-2xl border border-slate-200 bg-white p-4 shadow-sm";
const DESTINOS: [string, number][] = [["Cancún", 212000], ["Riviera Maya", 168500], ["Oaxaca", 97000], ["Los Cabos", 84300]];
const SEGUIMIENTO: [string, string, number][] = [["Familia Ríos", "Cancún", 5], ["Marisol Gómez", "Oaxaca", 3], ["Abraham Salas", "Los Cabos", 2]];
const POR_COBRAR: [string, number, string][] = [["Vencido", 18400, "bg-rose-500"], ["Esta semana", 32000, "bg-amber-400"], ["Este mes", 55700, "bg-violet-400"], ["Después", 41900, "bg-slate-300"]];
const POR_SALIR: [string, string, number][] = [["Cancún", "12 nov", 4800], ["Oaxaca", "28 nov", 2100], ["Los Cabos", "5 dic", 6300]];

/** The five metric shots; each has the heading that names what it shows. */
const TOMAS: { titulo: string; cuerpo: () => React.ReactNode }[] = [
  {
    titulo: "Cotizaciones, comisión y conversión",
    cuerpo: () => (
      <div className="space-y-3">
        <div className={TARJETA}><p className={ETIQUETA}>Cotizaciones abiertas</p><p className="mt-1 text-3xl font-semibold tracking-tight">14</p></div>
        <div className={TARJETA}>
          <p className={ETIQUETA}>Comisión</p>
          <p className="mt-1 text-3xl font-semibold tracking-tight">{MXN(48600)} <span className="text-base font-medium text-slate-500">MXN</span></p>
          <p className="mt-1 text-[14px] font-medium text-emerald-700">+12 % frente al mes anterior</p>
        </div>
        <div className={`${TARJETA} flex items-center justify-between`}><div><p className={ETIQUETA}>Conversión</p><p className="mt-1 text-3xl font-semibold tracking-tight">38 %</p></div><Aro pct={38} /></div>
      </div>
    ),
  },
  {
    titulo: "Qué destinos venden más",
    cuerpo: () => (
      <div className={`${TARJETA} space-y-5 p-5`}>
        {DESTINOS.map(([n, v]) => (
          <div key={n}>
            <div className="flex justify-between text-[16px] font-medium"><span>{n}</span><span>{MXN(v)}</span></div>
            <div className="mt-2 h-3 rounded-full bg-cyan-100"><div className="h-full rounded-full bg-cyan-600" style={{ width: `${(v / DESTINOS[0][1]) * 100}%` }} /></div>
          </div>
        ))}
      </div>
    ),
  },
  {
    titulo: "A quién dar seguimiento",
    cuerpo: () => (
      <ul className={`${TARJETA} divide-y divide-slate-100 py-1`}>
        {SEGUIMIENTO.map(([n, d, dias]) => (
          <li key={n} className="py-3.5">
            <p className="text-[17px] font-semibold">{n}</p>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-[14.5px] text-slate-500">{d}<span className="rounded-full border border-cyan-200 bg-cyan-50 px-2.5 py-0.5 text-[13.5px] font-medium text-cyan-800">{dias} días sin respuesta</span></p>
          </li>
        ))}
      </ul>
    ),
  },
  {
    titulo: "Lo que te deben, por fecha",
    cuerpo: () => {
      const total = POR_COBRAR.reduce((a, c) => a + c[1], 0);
      return (
        <div className={`${TARJETA} p-5`}>
          <p className={ETIQUETA}>Por cobrar</p>
          <p className="mt-1 text-3xl font-semibold tracking-tight">{MXN(total)} <span className="text-base font-medium text-slate-500">MXN</span></p>
          <div className="mt-4 flex h-5 gap-1 overflow-hidden rounded-full" role="img" aria-label="Por cobrar, repartido por fecha">
            {POR_COBRAR.map(([n, v, color]) => <div key={n} className={color} style={{ width: `${(v / total) * 100}%` }} />)}
          </div>
          <ul className="mt-4 space-y-2.5">
            {POR_COBRAR.map(([n, v, color]) => (
              <li key={n} className="flex items-center justify-between text-[16px] font-medium"><span className="flex items-center gap-2.5"><span className={`size-3 rounded-full ${color}`} aria-hidden />{n}</span><span>{MXN(v)}</span></li>
            ))}
          </ul>
        </div>
      );
    },
  },
  {
    titulo: "Qué viajes salen y cuánto comisionan",
    cuerpo: () => (
      <div className={`${TARJETA} p-5`}>
        <ul className="relative space-y-6 pl-7 before:absolute before:left-[5px] before:top-2 before:bottom-2 before:w-0.5 before:bg-cyan-200">
          {POR_SALIR.map(([d, f, c]) => (
            <li key={d} className="relative flex items-center justify-between">
              <span className="absolute -left-7 top-1/2 size-3 -translate-y-1/2 rounded-full bg-cyan-600 ring-4 ring-cyan-100" aria-hidden />
              <div><p className="text-[17px] font-semibold">{d}</p><p className="text-[14.5px] text-slate-500">Sale el {f}</p></div>
              <p className="text-[17px] font-semibold text-emerald-700">{MXN(c)}</p>
            </li>
          ))}
        </ul>
        <div className="mt-5 flex items-baseline justify-between border-t border-slate-100 pt-4 text-[15px] font-medium text-slate-500"><span>Comisión por salir</span><span className="text-xl font-semibold text-slate-900">{MXN(POR_SALIR.reduce((a, c) => a + c[2], 0))}</span></div>
      </div>
    ),
  },
];

/** The «Métricas» case: no chat, the five visuals one after another; the person can also jump to any of them. At the last one the closing card appears. */
function Metricas({ numero, reducido, onRepetir }: { numero: string; reducido: boolean | null; onRepetir: () => void }) {
  const [toma, setToma] = useState(0);
  const ultima = TOMAS.length - 1;
  useEffect(() => {
    if (reducido) return;
    const id = window.setInterval(() => setToma((t) => (t < ultima ? t + 1 : t)), 3600);
    return () => window.clearInterval(id);
  }, [reducido, ultima]);
  const actual = TOMAS[toma];
  return (
    <div className="mx-auto flex min-h-0 w-full max-w-xl flex-1 flex-col gap-3 overflow-y-auto">
      <AnimatePresence mode="wait" initial={false}>
        <motion.div key={toma} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.25 }} className="space-y-3">
          <h3 className="text-xl font-semibold tracking-tight text-cyan-700">{actual.titulo}</h3>
          {actual.cuerpo()}
        </motion.div>
      </AnimatePresence>
      <div className="flex justify-center gap-1" role="group" aria-label="Elegir una toma">
        {TOMAS.map((t, i) => (
          <button key={t.titulo} type="button" onClick={() => setToma(i)} aria-label={t.titulo} aria-current={i === toma} className="flex size-9 items-center justify-center">
            <span className={`size-2.5 rounded-full transition ${i === toma ? "bg-cyan-600" : "bg-slate-300"}`} />
          </button>
        ))}
      </div>
      {toma === ultima ? (
        <div>
          <Cierre numero={numero} />
          <button type="button" onClick={onRepetir} className="mx-auto mt-2 flex min-h-11 items-center gap-1.5 px-3 text-[12.5px] font-medium text-slate-600 hover:text-slate-900">
            <RotateCcw className="size-3.5" aria-hidden /> Ver otra vez
          </button>
        </div>
      ) : null}
    </div>
  );
}

/** La tarjeta de cierre: un solo botón, un chat de WhatsApp en pestaña nueva con el texto escrito y su referencia (`ref: demo`); nada se guarda aquí (Edgar, 2026-10-23: un solo camino). */
function Cierre({ numero }: { numero: string }) {
  const enlace = (texto: string) => `https://wa.me/${numero}?text=${encodeURIComponent(texto)}`;
  return (
    <motion.div initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35 }} className="rounded-2xl border border-cyan-200 bg-white p-4 shadow-md">
      <p className="text-[15px] font-semibold text-slate-900">¿Lo quieres en tu agencia?</p>
      <a href={enlace("Hola, quiero pedir acceso a Voyage para mi agencia (ref: demo)")} target="_blank" rel="noopener noreferrer" className="mt-3 inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-full bg-gradient-to-r from-cyan-600 to-blue-600 px-5 text-[14px] font-medium text-white transition hover:brightness-110">
        Pedir acceso <ArrowRight className="size-4" aria-hidden />
      </a>
    </motion.div>
  );
}

export function AbrirDemo({ className, numero, texto = "Ver Voyage en acción" }: { className: string; numero: string; texto?: string }) {
  const [abierto, setAbierto] = useState(false);
  const [indice, setIndice] = useState(0);
  const [mostrados, setMostrados] = useState(0);
  const [escribiendo, setEscribiendo] = useState(false);
  const [corrida, setCorrida] = useState(0);
  const reducido = useReducedMotion();
  const boton = useRef<HTMLButtonElement | null>(null);
  const dialogo = useRef<HTMLDivElement | null>(null);
  const chat = useRef<HTMLUListElement | null>(null);
  const escenario = ESCENARIOS[indice];
  const termino = mostrados >= escenario.pasos.length;

  const cerrar = useCallback(() => {
    setAbierto(false);
    boton.current?.focus();
  }, []);

  // El foco entra al diálogo, Escape lo cierra y la página de atrás no se mueve.
  useEffect(() => {
    if (!abierto) return;
    dialogo.current?.focus();
    const antes = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const tecla = (e: KeyboardEvent) => {
      if (e.key === "Escape") cerrar();
    };
    window.addEventListener("keydown", tecla);
    return () => {
      document.body.style.overflow = antes;
      window.removeEventListener("keydown", tecla);
    };
  }, [abierto, cerrar]);

  // La conversación de cada escenario: cada paso espera su tiempo; antes de uno de Voyage se ve «escribiendo…».
  useEffect(() => {
    if (!abierto) return;
    const pasos = ESCENARIOS[indice].pasos;
    setMostrados(0);
    setEscribiendo(false);
    if (reducido) {
      setMostrados(pasos.length);
      return;
    }
    let cancelado = false;
    const temporizadores: number[] = [];
    let n = 0;
    const siguiente = () => {
      if (cancelado || n >= pasos.length) return;
      const paso = pasos[n];
      if (paso.quien === "voyage") setEscribiendo(true);
      temporizadores.push(
        window.setTimeout(() => {
          if (cancelado) return;
          setEscribiendo(false);
          n += 1;
          setMostrados(n);
          siguiente();
        }, paso.espera),
      );
    };
    siguiente();
    return () => {
      cancelado = true;
      temporizadores.forEach((t) => window.clearTimeout(t));
    };
  }, [abierto, indice, corrida, reducido]);

  useEffect(() => {
    chat.current?.scrollTo({ top: chat.current.scrollHeight, behavior: reducido ? "auto" : "smooth" });
  }, [mostrados, escribiendo, termino, reducido]);

  return (
    <>
      <button ref={boton} type="button" onClick={() => setAbierto(true)} className={className}>
        {texto} <ArrowRight className="size-4" aria-hidden />
      </button>
      <AnimatePresence>
        {abierto ? (
          <motion.div
            className="fixed inset-x-0 top-0 z-50 flex h-dvh items-stretch justify-center bg-black/70 backdrop-blur-sm sm:items-center sm:p-6"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            onMouseDown={(e) => {
              if (e.target === e.currentTarget) cerrar();
            }}
          >
            <motion.div
              ref={dialogo}
              role="dialog"
              aria-modal="true"
              aria-label="Demostración de Voyage"
              tabIndex={-1}
              className="flex max-h-full w-full max-w-5xl flex-col overflow-hidden bg-stone-50 text-slate-900 shadow-[0_30px_90px_-20px_rgba(0,0,0,.7)] ring-1 ring-white/25 outline-none sm:rounded-2xl"
              initial={{ opacity: 0, y: 24, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 12, scale: 0.98 }}
              transition={{ duration: 0.25, ease: "easeOut" }}
            >
              <div className="flex items-start justify-between gap-3 border-b border-slate-200 bg-white px-4 py-2 sm:px-6 sm:py-3">
                <div>
                  <h2 className="text-base font-semibold sm:text-lg">Así trabaja Voyage <span className="ml-1.5 align-middle text-[12px] font-normal text-slate-500">· datos ficticios</span></h2>
                </div>
                <button type="button" onClick={cerrar} aria-label="Cerrar la demostración" className="flex size-11 shrink-0 items-center justify-center rounded-full text-slate-500 transition hover:bg-slate-100 hover:text-slate-900">
                  <X className="size-5" aria-hidden />
                </button>
              </div>

              <div role="tablist" aria-label="Casos de la demostración" className="flex gap-2 overflow-x-auto border-b border-slate-200 bg-white px-4 py-2 sm:px-6 sm:py-2.5">
                {ESCENARIOS.map((e, i) => (
                  <button
                    key={e.id}
                    type="button"
                    role="tab"
                    aria-selected={i === indice}
                    onClick={() => {
                      setIndice(i);
                      setMostrados(0);   // sin esto, por un instante se dibujan los primeros mensajes del caso nuevo con la cuenta del anterior (parpadeo)
                      setEscribiendo(false);
                      setCorrida((c) => c + 1);
                    }}
                    className={`min-h-11 flex-1 rounded-lg border px-2 py-1.5 text-center transition sm:flex-none sm:shrink-0 sm:px-3.5 sm:text-left ${i === indice ? "border-cyan-500 bg-cyan-50 text-cyan-800" : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"}`}
                  >
                    <span className="block text-[13px] font-semibold"><span className="sm:hidden">{e.corto}</span><span className="max-sm:hidden">{e.nombre}</span></span>
                    <span className="block text-[11.5px] opacity-75 max-sm:hidden">{e.resumen}</span>
                  </button>
                ))}
              </div>

              {escenario.modo === "metricas" ? (
                <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-4 sm:p-6 max-sm:p-3">
                  <Metricas key={corrida} numero={numero} reducido={reducido} onRepetir={() => setCorrida((c) => c + 1)} />
                </div>
              ) : (
              <div className="grid min-h-0 flex-1 gap-4 overflow-y-auto p-4 sm:p-6 lg:grid-cols-2 max-sm:grid-rows-[minmax(0,1fr)_auto] max-sm:gap-3 max-sm:overflow-hidden max-sm:p-3">
                <div className="flex min-h-[22rem] min-w-0 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-[#ece5dd] max-sm:min-h-0">
                  <div className="flex items-center gap-2 bg-[#075E54] px-4 py-2.5 text-white">
                    <MessageCircle className="size-4" aria-hidden />
                    <span className="text-[13px] font-semibold">Voyage</span>
                    <span className="ml-auto text-[11px] opacity-80">WhatsApp</span>
                  </div>
                  <ul ref={chat} className="flex flex-1 flex-col gap-2 overflow-y-auto p-3" aria-live="polite">
                    {escenario.pasos.slice(0, mostrados).map((p, i) => (
                      <Burbuja key={`${indice}-${corrida}-${i}`} paso={p} indice={i} />
                    ))}
                    <AnimatePresence>{escribiendo ? <Escribiendo key="escribiendo" /> : null}</AnimatePresence>
                    {termino ? (
                      <li className="mt-1">
                        <Cierre numero={numero} />
                        <button type="button" onClick={() => setCorrida((c) => c + 1)} className="mx-auto mt-2 flex min-h-11 items-center gap-1.5 px-3 text-[12.5px] font-medium text-slate-600 hover:text-slate-900">
                          <RotateCcw className="size-3.5" aria-hidden /> Ver otra vez
                        </button>
                      </li>
                    ) : null}
                  </ul>
                </div>
                <Panel vista={escenario.panel} mostrados={mostrados} />
              </div>
              )}
            </motion.div>
          </motion.div>
        ) : null}
      </AnimatePresence>
    </>
  );
}

