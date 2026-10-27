"use client";

/**
 * La cuadrícula del mes del calendario: está siempre, haya o no cosas pendientes, porque un calendario que desaparece cuando no hay
 * eventos no sirve para ubicarse (qué día es hoy, qué día cae el 15, cuántas semanas faltan para una salida).
 *
 * Siete columnas que se estiran al ancho de la pantalla (en un celular de 360 px cada día mide unos 48 px, un dedo cómodo), la semana
 * empieza en domingo (el primer día de la semana de es-MX en CLDR), y cada día con algo pendiente lleva hasta tres puntos: rojo lo vencido,
 * ámbar un cobro, azul una salida. Tocar un día lo elige; la lista del día la pinta quien usa el componente.
 *
 * Las fechas son «AAAA-MM-DD» en hora local de quien mira, nunca UTC: a las 8 de la noche en México ya sería mañana.
 */

import { useState } from "react";
import { RiArrowLeftSLine, RiArrowRightSLine } from "@remixicon/react";
import { cx } from "@/lib/tremor";

export type Marcas = { cobros: number; vencidos: number; salidas: number };

const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];
const SEMANA = ["D", "L", "M", "M", "J", "V", "S"];
const SEMANA_LARGA = ["domingo", "lunes", "martes", "miércoles", "jueves", "viernes", "sábado"];

function aIso(anio: number, mes: number, dia: number): string {
  return `${anio}-${String(mes + 1).padStart(2, "0")}-${String(dia).padStart(2, "0")}`;
}

function plural(n: number, uno: string, varios: string): string {
  return `${n} ${n === 1 ? uno : varios}`;
}

/** La frase que lee un lector de pantalla para un día: «martes 20 de octubre, hoy, 2 cobros, 1 viaje». */
function descripcion(anio: number, mes: number, dia: number, hoy: string, marcas?: Marcas): string {
  const iso = aIso(anio, mes, dia);
  const partes = [`${SEMANA_LARGA[new Date(anio, mes, dia).getDay()]} ${dia} de ${MESES[mes]}`];
  if (iso === hoy) partes.push("hoy");
  if (marcas?.vencidos) partes.push(plural(marcas.vencidos, "cobro vencido", "cobros vencidos"));
  if (marcas?.cobros) partes.push(plural(marcas.cobros, "cobro", "cobros"));
  if (marcas?.salidas) partes.push(plural(marcas.salidas, "viaje", "viajes"));
  return partes.join(", ");
}

export function CalendarioMes({ hoy, elegido, marcas, alElegir }: { hoy: string; elegido: string; marcas: Map<string, Marcas>; alElegir: (dia: string) => void }) {
  const [anioHoy, mesHoy] = hoy.split("-").map(Number);
  const [anioElegido, mesElegido] = elegido.split("-").map(Number);
  const [vista, setVista] = useState({ anio: anioElegido || anioHoy, mes: (mesElegido || mesHoy) - 1 });

  const primero = new Date(vista.anio, vista.mes, 1).getDay();   // 0 = domingo
  const diasDelMes = new Date(vista.anio, vista.mes + 1, 0).getDate();
  const celdas: (number | null)[] = [...Array<null>(primero).fill(null), ...Array.from({ length: diasDelMes }, (_, i) => i + 1)];
  while (celdas.length % 7 !== 0) celdas.push(null);

  const mover = (delta: number) => {
    const d = new Date(vista.anio, vista.mes + delta, 1);
    setVista({ anio: d.getFullYear(), mes: d.getMonth() });
  };
  const irAHoy = () => {
    setVista({ anio: anioHoy, mes: mesHoy - 1 });
    alElegir(hoy);
  };
  const enHoy = vista.anio === anioHoy && vista.mes === mesHoy - 1;

  return (
    <section aria-label="Calendario del mes" className="rounded-xl border border-slate-200/80 bg-white p-3 shadow-sm sm:p-4">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h2 className="px-1 text-base font-semibold capitalize text-slate-950" aria-live="polite">
          {MESES[vista.mes]} <span className="font-normal text-slate-500">{vista.anio}</span>
        </h2>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={irAHoy}
            disabled={enHoy && elegido === hoy}
            className="h-9 rounded-lg px-3 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:text-slate-300 disabled:hover:bg-transparent"
          >
            Hoy
          </button>
          <button type="button" onClick={() => mover(-1)} aria-label="Mes anterior" className="flex size-9 items-center justify-center rounded-lg text-slate-700 hover:bg-slate-100">
            <RiArrowLeftSLine className="size-5" aria-hidden />
          </button>
          <button type="button" onClick={() => mover(1)} aria-label="Mes siguiente" className="flex size-9 items-center justify-center rounded-lg text-slate-700 hover:bg-slate-100">
            <RiArrowRightSLine className="size-5" aria-hidden />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-7 text-center font-mono text-[11px] uppercase tracking-wider text-slate-400" aria-hidden>
        {SEMANA.map((letra, i) => (
          <span key={i} className="py-1.5">{letra}</span>
        ))}
      </div>
      <div className="grid grid-cols-7 gap-y-0.5">
        {celdas.map((dia, i) => {
          if (dia === null) return <span key={`v${i}`} aria-hidden />;
          const iso = aIso(vista.anio, vista.mes, dia);
          const m = marcas.get(iso);
          const esHoy = iso === hoy;
          const esElegido = iso === elegido;
          return (
            <button
              key={iso}
              type="button"
              onClick={() => alElegir(iso)}
              aria-label={descripcion(vista.anio, vista.mes, dia, hoy, m)}
              aria-pressed={esElegido}
              aria-current={esHoy ? "date" : undefined}
              className={cx(
                "mx-auto flex h-12 w-full max-w-14 flex-col items-center justify-center gap-0.5 rounded-lg text-sm tabular-nums transition-colors",
                esElegido ? "bg-slate-900 text-white" : esHoy ? "bg-sky-50 font-semibold text-sky-800 ring-1 ring-sky-200 hover:bg-sky-100" : "text-slate-800 hover:bg-slate-100",
              )}
            >
              <span>{dia}</span>
              <span className="flex h-1.5 items-center gap-0.5" aria-hidden>
                {m?.vencidos ? <span className={cx("size-1.5 rounded-full", esElegido ? "bg-red-300" : "bg-red-500")} /> : null}
                {m?.cobros ? <span className={cx("size-1.5 rounded-full", esElegido ? "bg-amber-300" : "bg-amber-500")} /> : null}
                {m?.salidas ? <span className={cx("size-1.5 rounded-full", esElegido ? "bg-sky-300" : "bg-sky-500")} /> : null}
              </span>
            </button>
          );
        })}
      </div>

      <ul className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-slate-100 pt-3 text-xs text-slate-500" aria-label="Qué significan los puntos">
        <li className="flex items-center gap-1.5"><span className="size-1.5 rounded-full bg-amber-500" aria-hidden />Cobro</li>
        <li className="flex items-center gap-1.5"><span className="size-1.5 rounded-full bg-red-500" aria-hidden />Cobro vencido</li>
        <li className="flex items-center gap-1.5"><span className="size-1.5 rounded-full bg-sky-500" aria-hidden />Viaje que sale</li>
      </ul>
    </section>
  );
}
