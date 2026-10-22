"use client";

/**
 * Lo que la agencia lleva ganado, por mes y por persona del staff.
 *
 * Solo cuenta lo vendido: una cotización no es una comisión y una cancelada
 * dejó de serlo. «Cobrada» y «Por cobrar» salen de los cobros que se apuntan en
 * el cajón de cada venta (documento 52); si el servidor no los manda, esas
 * columnas no se muestran.
 *
 * La tabla es la `DataTable` del template, la misma de Viajes y Clientes.
 */

import { useMemo, useState } from "react";
import { getComisionesConAviso, getVentas } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { conEstimado, mes, sumarEstimado, sumarPorMoneda } from "@/components/panel";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, Fondo, Tarjeta, SinPermiso } from "@/components/tremor/shell";
import { DataTable } from "@/components/tabla/DataTable";
import { VentasPorCobrar } from "@/components/tabla/ventas-por-cobrar";
import type { Viaje } from "@/components/tabla/columnas-viajes";
import { FilaDeCifras } from "@/components/fila-de-cifras";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/tremor/Select";
import {
  columnasComisiones,
  TarjetaComision,
  type Comision,
} from "@/components/tabla/columnas-comisiones";

const TODOS = "__todos__";

export default function ComisionesPage() {
  const { permisos } = useSesion();
  const { datos: respuesta, cargando, recargar: recargarComisiones } = useDatos<{ filas: Comision[]; sinComision: number }>(getComisionesConAviso, { filas: [], sinComision: 0 });
  const { datos: ventas, recargar: recargarVentas } = useDatos<Viaje[]>(getVentas, []);
  const filas = respuesta.filas;
  const { hayEquipo, es_dueno: esDueno, ver_como: verComo, vendedor_id: yo } = useSesion();
  const conCobros = filas.some((f) => f.cobrada !== undefined);   // un servidor sin el seguimiento de cobros no manda `cobrada`: sin él no se inventa un «por cobrar»
  const columnas = useMemo(() => columnasComisiones({ hayEquipo, conCobros }), [hayEquipo, conCobros]);

  // El filtro de año. Con doce meses no hace falta; con tres años de
  // historia, mirar el año en curso sin que estorbe el anterior sí.
  const [anio, setAnio] = useState(TODOS);
  const anios = useMemo(
    () => [...new Set(filas.map((f) => f.mes.slice(0, 4)))].sort().reverse(),
    [filas]
  );
  const visibles = useMemo(
    () => (anio === TODOS ? filas : filas.filter((f) => f.mes.startsWith(anio))),
    [filas, anio]
  );

  // Por omisión, el mes más reciente que tiene algo (el número que importa); se puede elegir otro.
  const mesesDisponibles = useMemo(
    () => [...new Set(visibles.map((f) => f.mes))].sort().reverse(),
    [visibles]
  );
  const [mesElegido, setMesElegido] = useState("");
  const mesActual = mesesDisponibles.includes(mesElegido) ? mesElegido : mesesDisponibles[0] ?? "";
  const delMes = visibles.filter((f) => f.mes === mesActual);
  const comisionMes = sumarPorMoneda(delMes, (f) => f.comision, (f) => f.moneda_comision);
  const vendidoMes = sumarPorMoneda(delMes, (f) => f.vendido, (f) => f.moneda);
  const viajesMes = delMes.reduce((s, f) => s + (f.viajes || 0), 0);
  const porCobrar = sumarPorMoneda(visibles, (f) => Math.max(f.comision - (f.cobrada ?? 0), 0), (f) => f.moneda_comision);   // lo que falta es acumulado: no se reparte por mes

  if (!permisos.ver_comisiones) return <SinPermiso titulo="Comisiones" />;

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          eyebrow="Espacio de trabajo"
          titulo="Comisiones"
          detalle={cargando ? "Cargando…" : undefined}
          derecha={!cargando && (anios.length > 1 || mesesDisponibles.length > 1) ? (
anios.length > 1 || mesesDisponibles.length > 1) && (
            <div className="flex flex-col gap-2 sm:flex-row">
              {mesesDisponibles.length > 1 && (
                <Select value={mesActual} onValueChange={setMesElegido}>
                  <SelectTrigger className="w-full py-1.5 sm:w-40">
                    <SelectValue placeholder="Mes…" />
                  </SelectTrigger>
                  <SelectContent align="end">
                    {mesesDisponibles.map((m) => (
                      <SelectItem key={m} value={m}>
                        {mes(m)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
              {anios.length > 1 && (
              <Select value={anio} onValueChange={setAnio}>
                <SelectTrigger className="w-full py-1.5 sm:w-40">
                  <SelectValue placeholder="Año…" />
                </SelectTrigger>
                <SelectContent align="end">
                  <SelectItem value={TODOS}>Todos los años</SelectItem>
                  {anios.map((a) => (
                    <SelectItem key={a} value={a}>
                      {a}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              )}
            </div>
          
          ) : undefined}
        />
        <div className="space-y-5">
          {!cargando && respuesta.sinComision > 0 && (
            <p role="status" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
              {respuesta.sinComision === 1 ? "Hay 1 venta sin comisión registrada" : `Hay ${respuesta.sinComision} ventas sin comisión registrada`}: su monto vendido sí cuenta, pero
              su comisión no está en estos totales. En Viajes aparecen marcadas con «Falta comisión»; el dueño puede completarlas con Editar.
            </p>
          )}

          {!cargando && visibles.length > 0 && (
            <FilaDeCifras className={conCobros ? "md:grid-cols-4" : "md:grid-cols-3"}>
              <Tarjeta etiqueta="Comisión" {...conEstimado(comisionMes, sumarEstimado(delMes, (f) => f.comision_mxn_estimado))} pie={mes(mesActual)} maestro />
              <Tarjeta etiqueta="Vendido" {...conEstimado(vendidoMes, sumarEstimado(delMes, (f) => f.vendido_mxn_estimado), sumarEstimado(delMes, (f) => f.vendido_mxn_exacto))} pie={mes(mesActual)} />
              <Tarjeta etiqueta="Viajes" valor={String(viajesMes)} pie={mes(mesActual)} />
              {conCobros ? <Tarjeta etiqueta="Por cobrar" {...conEstimado(porCobrar, undefined)} pie={anio === TODOS ? "De todos los meses" : `Del ${anio}`} /> : null}
            </FilaDeCifras>
          )}
          <DataTable data={visibles} columns={columnas} tarjeta={(f) => <TarjetaComision f={f} hayEquipo={hayEquipo} conCobros={conCobros} />} />
          {conCobros ? (
            <VentasPorCobrar
              ventas={ventas}
              puedeCambiar={(v) => !verComo && (esDueno || (yo !== null && v.vendedor_id === yo))}
              onCambio={() => {
                recargarComisiones();
                recargarVentas();
              }}
            />
          ) : null}
        </div>
      </Fondo>
    </PageTransition>
  );
}
