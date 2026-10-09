"use client";

/**
 * Las piezas que repiten las cinco pantallas del panel, en el lenguaje de
 * Tremor.
 *
 * Existe por la misma razón que existía `components/panel.tsx`: cinco
 * tablas con el mismo encabezado y las mismas tarjetas de número. Copiarlas
 * cinco veces es cómo terminan cuatro pantallas con un estilo y la quinta
 * con otro — que es exactamente lo que había antes de Tremor.
 */

import { useSyncExternalStore } from "react";
import { Card } from "@/components/tremor/Card";
import { RiArrowRightDownLine, RiArrowRightUpLine } from "@remixicon/react";
import { paleta } from "@/lib/paleta";
import { cx } from "@/lib/tremor";

// Ver los totales en pesos es una preferencia de quien mira, no de una
// tarjeta: se guarda en el navegador y vale para todas las tarjetas y todas las
// pantallas, hasta que se vuelva a elegir la moneda original (el botón dice cuál).
const CLAVE_PESOS = "voyage.verTotalesEnPesos";
const oyentes = new Set<() => void>();

function leerPesos() {
  try {
    return window.localStorage.getItem(CLAVE_PESOS) === "1";
  } catch {
    return false; // navegación privada o almacenamiento bloqueado: sin preferencia
  }
}

function suscribirPesos(avisar: () => void) {
  oyentes.add(avisar);
  window.addEventListener("storage", avisar); // otra pestaña la cambió
  return () => {
    oyentes.delete(avisar);
    window.removeEventListener("storage", avisar);
  };
}

function guardarPesos(valor: boolean) {
  try {
    window.localStorage.setItem(CLAVE_PESOS, valor ? "1" : "0");
  } catch {
    // sin almacenamiento: vale solo mientras la página siga abierta
  }
  oyentes.forEach((avisar) => avisar());
}

export function Encabezado({
  titulo,
  detalle,
}: {
  titulo: string;
  detalle: string;
}) {
  return (
    <div>
      <h1 className="text-lg font-semibold text-gray-900 sm:text-xl dark:text-gray-50">
        {titulo}
      </h1>
      <p className="mt-1 text-sm text-gray-500 dark:text-gray-500">{detalle}</p>
    </div>
  );
}

/**
 * Una cifra con su etiqueta, con el patrón del template.
 *
 * Es deliberadamente sobrio: etiqueta chica en negritas, la cifra en `xl`
 * —no gigante— y la descripción al lado, no debajo. Antes tenía un ícono en
 * un cuadro de color y el número en 24px; eran decisiones mías encima del
 * sistema, y mezclar así es lo que hacía que cada pantalla se viera de un
 * autor distinto.
 *
 * Sale de `template-dashboard-oss`, `DashboardProgressBarCard`.
 */
export function Tarjeta({
  etiqueta,
  valor,
  pie,
  desglose,
  cambio,
  anillo,
}: {
  etiqueta: string;
  // Una lista cuando el total tiene más de una moneda: un renglón por moneda,
  // nunca sumadas (`$15,988 USD` y `$20,500 MXN`). Un renglón que termina en
  // « est.» es el total estimado en pesos: no se muestra de entrada, se ve al
  // elegir «MXN» (aparece al pasar el cursor; en celular queda visible).
  valor: string | string[];
  pie?: string;
  // De qué se compone el total en pesos (lo exacto y lo estimado): se ve al
  // pasar el cursor sobre ese total.
  desglose?: string;
  // Cuánto cambió contra el periodo anterior (en %) y contra qué se midió (sale al pasar el cursor). Sin datos en el periodo anterior o en el actual, no se pasa.
  cambio?: { pct: number; contra: string };
  // De 0 a 100: un anillo junto al número (la conversión, por ejemplo).
  anillo?: number;
}) {
  const enPesos = useSyncExternalStore(suscribirPesos, leerPesos, () => false);
  const lineas = Array.isArray(valor) ? valor : [valor];
  const estimado = lineas.find((l) => l.endsWith(" est.") || l.endsWith(" pagados"));
  const montos = lineas.filter((l) => l !== estimado);
  const verPesos = enPesos && Boolean(estimado);
  // Para volver, el botón dice la moneda original de la tarjeta ("USD"), no
  // "Original": se toma del final de cada renglón ("$15,988 USD").
  const originales = [
    ...new Set(montos.map((l) => l.match(/\b([A-Z]{3})$/)?.[1]).filter(Boolean)),
  ]
    .filter((m) => m !== "MXN") // el botón dice «USD/MXN», nunca «MXN/USD/MXN»
    .join("/");
  const mostrados = verPesos && estimado ? [estimado] : montos;
  return (
    <div className="group relative">
      <Card>
        <dt className="flex items-center gap-2 text-sm font-bold text-gray-900 dark:text-gray-50">
          {etiqueta}
          {cambio ? <Cambio {...cambio} /> : null}
        </dt>
        <dd className="mt-2">
         <div className={cx("flex items-center justify-between gap-3", anillo === undefined && "block")}>
         <div className="flex flex-wrap items-baseline gap-x-2">
          <div className="flex flex-col">
            {mostrados.map((linea) => (
              <span
                key={linea}
                title={
                  verPesos
                    ? [
                        desglose,
                        "Tipo de cambio de referencia del BCE del día de cada venta.",
                      ]
                        .filter(Boolean)
                        .join("\n")
                    : undefined
                }
                className={`${
                  mostrados.length > 1 ? "text-lg" : "text-xl"
                } text-gray-900 dark:text-gray-50`}
              >
                {linea}
              </span>
            ))}
          </div>
          {pie ? <span className="text-sm text-gray-500">{pie}</span> : null}
         </div>
         {anillo !== undefined ? <Anillo pct={anillo} /> : null}
         </div>
        </dd>
      </Card>
      {estimado ? (
        <button
          type="button"
          onClick={() => guardarPesos(!enPesos)}
          aria-pressed={verPesos}
          title={
            verPesos
              ? "Volver a ver cada moneda como se registró"
              : "Ver los totales en pesos (queda así en todas las pantallas)"
          }
          className={`absolute right-3 top-3 rounded border border-gray-200 bg-white px-1.5 py-0.5 text-xs text-gray-500 transition-opacity hover:text-gray-900 focus:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100 dark:border-gray-800 dark:bg-gray-950 dark:text-gray-400 ${
            verPesos ? "opacity-100" : "opacity-0"
          }`}
        >
          <span className={verPesos ? "" : "font-semibold text-gray-900 dark:text-gray-50"}>{originales || "USD"}</span>
          /
          <span className={verPesos ? "font-semibold text-gray-900 dark:text-gray-50" : ""}>MXN</span>
        </button>
      ) : null}
    </div>
  );
}

export function SinDatos({ texto, className }: { texto: string; className?: string }) {
  return (
    <div className={cx("flex items-center justify-center rounded-md border border-dashed border-gray-200 px-4 py-10 text-center text-sm text-gray-500 dark:border-gray-800 dark:text-gray-500", className)}>
      {texto}
    </div>
  );
}

export function Vacio({ texto, pie }: { texto: string; pie?: string }) {
  return (
    <div className="py-16 text-center">
      <p className="text-base text-gray-500">{texto}</p>
      {pie ? <p className="mt-1 text-sm text-gray-400">{pie}</p> : null}
    </div>
  );
}

/**
 * El fondo de todas las pantallas del panel, y su paleta de grises.
 *
 * El tema de shadcn que importa `globals.css` redefine la escala de grises
 * con un tinte azul fuerte: `gray-900` sale con un componente azul de -12 en
 * el espacio lab, y los nombres de los clientes se ven celestes, como si
 * fueran enlaces. Se descubrió navegando la página, no leyendo el código.
 *
 * Aquí se restauran los valores de Tailwind, que son los que Tremor asume.
 * Va en este contenedor y no en `globals.css` porque el login, el admin y
 * las pantallas viejas fueron diseñadas con el gris azulado y repintarlas
 * sería un cambio que nadie pidió.
 */
/**
 * Y la escala de tamaños, que estaba al 62%.
 *
 * `globals.css` pone `html { font-size: 62.5% }` — la raíz en 10px en vez de
 * 16. Fue una decisión de densidad de un diseño viejo, y funcionaba porque
 * todo el panel anterior usaba medidas fijas en píxeles (`text-[14px]`), que
 * son inmunes. Al escribir con la escala de Tailwind, que va en `rem`, todo
 * salió al 62%: `text-base` daba 10px y el título de la pantalla 11.
 *
 * Eso no se ve leyendo el código ni compilando. Se vio midiendo la página.
 *
 * Se compensa aquí, dentro del panel, y no quitando el 62.5%: en Tailwind v4
 * los espaciados también son `rem`, así que quitarlo de raíz cambiaría el
 * espaciado de TODA la aplicación —login, admin, las pantallas viejas—. Ese
 * es el arreglo de verdad y hay que hacerlo algún día; hoy no, y no de paso.
 *
 * 1.6 es 16/10: devuelve cada medida a lo que Tailwind pretendía.
 */
export const ESCALA_REAL = {
  "--spacing": "0.4rem",
  "--text-xs": "1.2rem",
  "--text-sm": "1.4rem",
  "--text-base": "1.6rem",
  "--text-lg": "1.8rem",
  "--text-xl": "2rem",
  "--text-2xl": "2.4rem",
  "--text-3xl": "3rem",
} as React.CSSProperties;

export const GRIS_NEUTRO = {
  "--color-gray-50": "#f9fafb",
  "--color-gray-100": "#f3f4f6",
  "--color-gray-200": "#e5e7eb",
  "--color-gray-300": "#d1d5db",
  "--color-gray-400": "#b4bac5",   // más claros que los de Tailwind: los textos grises van sobre vidrio oscuro, no sobre blanco
  "--color-gray-500": "#a0a8b4",
  "--color-gray-600": "#4b5563",
  "--color-gray-700": "#374151",
  "--color-gray-800": "#1f2937",
  "--color-gray-900": "#111827",
  "--color-gray-950": "#030712",
} as React.CSSProperties;

/**
 * El sistema completo, para cualquier pantalla que no sea del panel.
 *
 * El login lo necesita: está fuera de `Fondo` y salía al 62%, con la letra
 * diminuta. Mientras el 62.5% siga en `globals.css`, toda pantalla nueva
 * nace rota y hay que acordarse de esto — razón de más para quitarlo de
 * raíz algún día.
 */
export const SISTEMA = { ...ESCALA_REAL, ...GRIS_NEUTRO } as React.CSSProperties;

// Sin color de fondo: detrás va la foto del panel (`foto-de-fondo.tsx`, puesta una vez en `dashboard-shell.tsx`).
/** La superficie de vidrio oscuro donde van las tablas y los formularios: lo que se lee no depende de la foto de atrás. */
export const CRISTAL = "rounded-xl bg-black/35 p-5 ring-1 ring-white/15 backdrop-blur-xl";

export function Fondo({ children }: { children: React.ReactNode }) {
  return (
    <div style={GRIS_NEUTRO} className="relative min-h-screen p-4 sm:px-6 sm:pb-10 sm:pt-10 lg:px-10 lg:pt-7">
      <div className="relative">{children}</div>
    </div>
  );
}

/** La pantalla de quien no tiene permiso para esta página (lo decide el dueño en Equipo). */
export function SinPermiso({ titulo }: { titulo: string }) {
  return (
    <Fondo>
      <Encabezado titulo={titulo} detalle="Tu cuenta no tiene permiso para ver esta página. Pídeselo al dueño de la franquicia." />
    </Fondo>
  );
}

/** La etiqueta de cambio de una tarjeta: verde si subió, roja si bajó, gris si quedó igual. */
function Cambio({ pct, contra }: { pct: number; contra: string }) {
  const redondo = Math.round(pct);
  const sube = redondo > 0;
  const baja = redondo < 0;
  return (
    <span
      title={contra}
      className={cx(
        "inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-xs font-medium tabular-nums",
        sube && "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-400",
        baja && "bg-rose-50 text-rose-700 dark:bg-rose-500/10 dark:text-rose-400",
        !sube && !baja && "bg-gray-100 text-gray-600 dark:bg-gray-800 dark:text-gray-400",
      )}
    >
      {sube ? <RiArrowRightUpLine className="size-3" aria-hidden /> : baja ? <RiArrowRightDownLine className="size-3" aria-hidden /> : null}
      {sube ? "+" : ""}
      {redondo}%
    </span>
  );
}

/** Un anillo de 0 a 100, sin librería: dos círculos y un trazo. */
function Anillo({ pct }: { pct: number }) {
  const radio = 17;
  const largo = 2 * Math.PI * radio;
  const lleno = (Math.min(Math.max(pct, 0), 100) / 100) * largo;
  return (
    <svg viewBox="0 0 44 44" className="size-11 shrink-0 -rotate-90" aria-hidden>
      <circle cx="22" cy="22" r={radio} fill="none" strokeWidth="5" className="stroke-gray-100 dark:stroke-gray-800" />
      <circle cx="22" cy="22" r={radio} fill="none" strokeWidth="5" strokeLinecap="round" className={paleta.anillo} strokeDasharray={`${lleno} ${largo}`} />
    </svg>
  );
}
