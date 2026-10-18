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

import Link from "next/link";
import { useSyncExternalStore } from "react";
import { Card } from "@/components/tremor/Card";
import { RiArrowRightDownLine, RiArrowRightUpLine, RiInboxLine } from "@remixicon/react";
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
  eyebrow = "Voyage",
  derecha,
}: {
  titulo: string;
  detalle?: string;
  eyebrow?: string;       // la línea mono de arriba: el grupo del menú al que pertenece la pantalla
  derecha?: React.ReactNode;   // lo que va a la derecha del título: los filtros del periodo
}) {
  return (
    <div className="relative mb-5 flex flex-wrap items-end justify-between gap-4">
      <div>
        <p className="mb-2 font-mono text-[10px] uppercase tracking-[.18em] text-slate-500">{eyebrow}</p>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl dark:text-gray-50">
          {titulo}
          <span className="text-cyan-600">.</span>
        </h1>
        {detalle ? <p className="mt-1 text-sm text-slate-500">{detalle}</p> : null}
      </div>
      {derecha}
    </div>
  );
}

/**
 * La tarjeta de número, en el diseño de v0 (Altitude): etiqueta mono, ícono liso, cifra mono, y debajo lo que cada tarjeta lleve: una insignia y un botón oscuro
 * (cotizaciones abiertas), una barra partida con su leyenda (comisión), una dona con su dato (conversión) o una minigráfica al lado de la cifra (viajes).
 *
 * La cifra puede venir en varias monedas (un renglón por moneda, nunca sumadas) y con su total estimado en pesos, que se alterna con el botón USD/MXN.
 */
export function Tarjeta({
  etiqueta,
  valor,
  pie,
  desglose,
  cambio,
  anillo,
  serie,
  icono: Icono,
  insignia,
  accion,
  barra,
  nota,
  maestro,
}: {
  etiqueta: string;
  // Una lista cuando el total tiene más de una moneda: un renglón por moneda,
  // nunca sumadas (`$15,988 USD` y `$20,500 MXN`). Un renglón que termina en
  // « est.» es el total estimado en pesos: no se muestra de entrada, se ve al
  // elegir «MXN» (aparece al pasar el cursor; en celular queda visible).
  valor: string | string[];
  pie?: string;
  // De qué se compone el total en pesos (lo exacto y lo estimado): se ve al pasar el cursor sobre ese total.
  desglose?: string;
  // Cuánto cambió contra el periodo anterior (en %) y contra qué se midió. Sin datos en el periodo anterior o en el actual, no se pasa.
  cambio?: { pct: number; contra: string };
  // De 0 a 100: la dona de la conversión, con la cifra en medio.
  anillo?: number;
  // Los últimos meses de esta cifra, de más viejo a más nuevo: una minigráfica al lado de la cifra. Sin al menos dos puntos con algo, no se dibuja.
  serie?: number[];
  // El ícono, arriba a la derecha.
  icono?: React.ComponentType<{ className?: string }>;
  // Una insignia junto a la cifra («la más vieja: hace 2 meses»), con su punto que late.
  insignia?: { texto: string; tono: "ambar" | "verde" | "rojo" };
  // Un botón oscuro al pie de la tarjeta que lleva a otra pantalla.
  accion?: { texto: string; href: string };
  // De qué se compone la cifra: una barra partida con su leyenda debajo (por proveedor, por antigüedad…).
  barra?: { etiqueta: string; valor: number; color: string }[];
  // Un dato al pie, con «Dato:» en negritas (el «Insight:» del diseño).
  nota?: string;
  // La cifra maestra de la pantalla: la única en negritas y más grande; las demás van en peso normal para no competir con ella.
  maestro?: boolean;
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
  const total = barra ? barra.reduce((s, x) => s + x.valor, 0) : 0;
  const conBarra = barra && total > 0;
  return (
    <div className="group relative h-full">
      <Card className="h-full overflow-hidden border-slate-200/80 bg-white p-5 shadow-sm">
        <dt className="flex items-start justify-between">
          <span className="font-mono text-[10px] uppercase tracking-[.16em] text-slate-500">{etiqueta}</span>
          {Icono ? <Icono className="size-4 shrink-0 text-slate-500" aria-hidden /> : null}
        </dt>
        <dd>
          {anillo !== undefined ? (
            <div className="mt-3 flex items-center gap-4">
              <div className="relative flex size-16 shrink-0 items-center justify-center rounded-full" style={{ background: `conic-gradient(${paleta.hex.principal} 0 ${Math.min(Math.max(anillo, 0), 100)}%, #e2e8f0 ${Math.min(Math.max(anillo, 0), 100)}% 100%)` }}>
                <div className="flex size-12 items-center justify-center rounded-full bg-white">
                  <span className={`font-mono text-sm ${lineas[0] === "—" ? "text-slate-400" : "text-slate-950"}`}>{lineas[0]}</span>
                </div>
              </div>
              {pie ? <p className="font-mono text-[10px] leading-relaxed text-slate-600">{pie}</p> : null}
            </div>
          ) : (
            <div className="mt-3 flex flex-wrap items-end justify-between gap-x-3 gap-y-2">
              <div className="min-w-0">
                <div className="flex flex-col">
                  {mostrados.map((linea) => (
                    <span
                      key={linea}
                      title={
                        verPesos
                          ? [desglose, "Tipo de cambio de referencia del BCE del día de cada venta."].filter(Boolean).join("\n")
                          : undefined
                      }
                      className={`${mostrados.length > 1 ? "text-lg" : maestro ? "text-3xl font-bold" : "text-2xl font-normal"} font-mono tracking-tight ${linea === "—" ? "text-slate-300" : "text-slate-950 dark:text-gray-50"}`}
                    >
                      <Cifra linea={linea} />
                    </span>
                  ))}
                </div>
                {!conBarra && cambio ? (
                  <p className="mt-1">
                    <Cambio {...cambio} />
                  </p>
                ) : null}
              </div>
              {insignia ? (
                <span className={cx("inline-flex shrink-0 items-center gap-1 rounded-md border px-2 py-1 text-[10px] font-medium", TONOS_INSIGNIA[insignia.tono].caja)}>
                  <span className={cx("inline-block size-1.5 animate-pulse rounded-full", TONOS_INSIGNIA[insignia.tono].punto)} />
                  {insignia.texto}
                </span>
              ) : null}
              {serie ? <Minigrafica serie={serie} /> : null}
            </div>
          )}
          {conBarra ? (
            <>
              <div className="mt-3 flex h-2 overflow-hidden rounded-full bg-slate-100">
                {barra.filter((b) => b.valor > 0).map((b) => (
                  <span key={b.etiqueta} title={b.etiqueta} className={b.color} style={{ width: `${(b.valor / total) * 100}%` }} />
                ))}
              </div>
              <div className="mt-2 flex justify-between text-[10px] text-slate-500">
                <span>{barra.filter((b) => b.valor > 0).map((b) => `${Math.round((b.valor / total) * 100)}% ${b.etiqueta}`).join(" · ")}</span>
              </div>
              {cambio ? (
                <p className="mt-2">
                  <Cambio {...cambio} />
                </p>
              ) : null}
            </>
          ) : null}
          {pie && anillo === undefined ? <p className="mt-3 text-[10px] text-slate-500">{pie}</p> : null}
          {nota ? (
            <p className="mt-3 text-[10px] leading-relaxed text-slate-500">
              <span className="font-semibold text-slate-700">Dato:</span> {nota}
            </p>
          ) : null}
          {accion ? (
            <Link href={accion.href} className="mt-3 flex h-8 w-full items-center justify-between rounded-md bg-slate-950 px-3 max-md:h-11 max-md:text-xs max-md:active:scale-[.98] text-[10px] font-medium text-white transition hover:bg-slate-800">
              {accion.texto}
              <RiArrowRightUpLine className="size-3.5" aria-hidden />
            </Link>
          ) : null}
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
          className={`absolute right-10 top-3 rounded border border-gray-200 bg-white px-1.5 py-0.5 text-xs text-gray-500 transition-opacity hover:text-slate-950 focus:opacity-100 group-hover:opacity-100 ${
            verPesos ? "opacity-100" : "opacity-0"
          }`}
        >
          <span className={verPesos ? "" : "font-semibold text-slate-950 dark:text-gray-50"}>{originales || "USD"}</span>
          /
          <span className={verPesos ? "font-semibold text-slate-950 dark:text-gray-50" : ""}>MXN</span>
        </button>
      ) : null}
    </div>
  );
}

export function SinDatos({ texto, className }: { texto: string; className?: string }) {
  return (
    <div className={cx("flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-gray-200 px-4 py-10 text-center text-sm text-gray-500 dark:border-gray-800 dark:text-gray-500", className)}>
      <RiInboxLine className="size-5 text-gray-300 dark:text-gray-600" aria-hidden />
      {texto}
    </div>
  );
}

export function Vacio({ texto, pie }: { texto: string; pie?: string }) {
  return (
    <div className="flex flex-col items-center py-16 text-center">
      <span className="flex size-10 items-center justify-center rounded-full bg-gray-100 dark:bg-gray-800">
        <RiInboxLine className="size-5 text-gray-400" aria-hidden />
      </span>
      <p className="mt-3 text-base font-medium text-gray-700 dark:text-gray-300">{texto}</p>
      {pie ? <p className="mt-1 text-sm text-gray-400">{pie}</p> : null}
    </div>
  );
}

/** Los esqueletos de carga: la misma forma de lo que va a llegar, en gris que pulsa, en lugar de una pantalla en blanco. */
export function EsqueletoTarjetas({ n = 4 }: { n?: number }) {
  return (
    <div className={cx("grid grid-cols-2 gap-4", n >= 5 ? "xl:grid-cols-5" : "lg:grid-cols-4")} aria-busy="true" aria-label="Cargando">
      {Array.from({ length: n }, (_, i) => (
        <Card key={i} className="animate-pulse">
          <div className="h-3 w-20 rounded bg-gray-100 dark:bg-gray-800" />
          <div className="mt-3 h-7 w-32 rounded bg-gray-100 dark:bg-gray-800" />
          <div className="mt-4 h-8 w-full rounded bg-gray-50 dark:bg-slate-950" />
        </Card>
      ))}
    </div>
  );
}

export function EsqueletoTabla({ filas = 6 }: { filas?: number }) {
  return (
    <div className="animate-pulse divide-y divide-gray-100 border-y border-gray-200/80 dark:divide-gray-800 dark:border-gray-800" aria-busy="true" aria-label="Cargando">
      {Array.from({ length: filas }, (_, i) => (
        <div key={i} className="flex items-center gap-4 px-4 py-3.5">
          <span className="size-7 shrink-0 rounded-full bg-gray-100 dark:bg-gray-800" />
          <span className="h-3 w-40 rounded bg-gray-100 dark:bg-gray-800" />
          <span className="ml-auto h-3 w-24 rounded bg-gray-100 dark:bg-gray-800" />
          <span className="h-5 w-16 rounded-full bg-gray-100 dark:bg-gray-800" />
        </div>
      ))}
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
  "--color-gray-50": "#f8fafc",
  "--color-gray-100": "#f1f5f9",
  "--color-gray-200": "#e2e8f0",
  "--color-gray-300": "#cbd5e1",
  "--color-gray-400": "#9ca3af",
  "--color-gray-500": "#6b7280",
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

export function Fondo({ children }: { children: React.ReactNode }) {
  return (
    <div style={GRIS_NEUTRO} className="relative min-h-screen bg-slate-50 text-slate-950 selection:bg-cyan-200/60 dark:bg-gray-950">
      <div className="relative mx-auto max-w-[1500px] overflow-hidden p-5 sm:p-8">
        {/* El resplandor cian tenue de arriba a la izquierda, del diseño de v0: da fondo sin competir con los datos. */}
        <div aria-hidden className="pointer-events-none absolute -left-32 -top-32 size-96 rounded-full bg-cyan-500/[.08] blur-3xl dark:hidden" />
        <div className="relative">{children}</div>
      </div>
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
  const redondo = Math.round(pct * 10) / 10;
  const sube = redondo > 0;
  const baja = redondo < 0;
  const corto = /año/i.test(contra) ? "vs año pasado" : "vs mes pasado";
  return (
    <span
      title={contra}
      className={cx(
        "inline-flex items-center gap-0.5 text-[10px] font-medium normal-case tracking-normal tabular-nums",
        sube && "text-emerald-700 dark:text-emerald-400",
        baja && "text-rose-600 dark:text-rose-400",
        !sube && !baja && "text-slate-500",
      )}
    >
      {sube ? <RiArrowRightUpLine className="size-3" aria-hidden /> : baja ? <RiArrowRightDownLine className="size-3" aria-hidden /> : null}
      {sube ? "+" : ""}
      {redondo}%
      <span className="ml-0.5 font-normal opacity-80">· {corto}</span>
    </span>
  );
}

const TONOS_INSIGNIA = {
  ambar: { caja: "border-amber-200 bg-amber-50 text-amber-700", punto: "bg-amber-500" },
  verde: { caja: "border-emerald-200 bg-emerald-50 text-emerald-700", punto: "bg-emerald-500" },
  rojo: { caja: "border-red-200 bg-red-50 text-red-700", punto: "bg-red-500" },
} as const;

/** La cifra de una tarjeta con la moneda más chica y apagada: «$556,000 MXN» no debe partirse en dos renglones por la sigla. */
function Cifra({ linea }: { linea: string }) {
  const partes = linea.match(/^(.*?)\s([A-Z]{3})(\s est\.| pagados)?$/);
  if (!partes) return <>{linea}</>;
  return (
    <>
      <span className="whitespace-nowrap">{partes[1]}</span>{" "}
      <span className="text-xs font-medium text-gray-400">{partes[2]}{partes[3] ?? ""}</span>
    </>
  );
}

/** La minigráfica del diseño: una línea de 96 x 32 al lado de la cifra, con el último mes marcado. */
function Minigrafica({ serie }: { serie: number[] }) {
  const con = serie.filter((n) => n > 0).length;
  if (serie.length < 2 || con < 2) return null;
  const ancho = 96;
  const alto = 32;
  const max = Math.max(...serie);
  const paso = ancho / (serie.length - 1);
  const puntos = serie.map((n, i) => [i * paso, alto - 4 - (n / max) * (alto - 8)] as const);
  const linea = puntos.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const [ux, uy] = puntos[puntos.length - 1];
  return (
    <svg viewBox={`0 0 ${ancho} ${alto}`} className="h-8 w-24 shrink-0" aria-hidden>
      <path d={linea} fill="none" stroke={paleta.hex.principal} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={ux} cy={uy} r="2.2" fill={paleta.hex.principal} />
    </svg>
  );
}

