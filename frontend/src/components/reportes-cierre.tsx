"use client";

/**
 * Cómo cierran tus cotizaciones (2026-10-16): el cierre por proveedor, destino y vendedor, los días hasta cerrar, la cancelación,
 * las cotizaciones abiertas que esperan (y cuáles tienen un recordatorio que les dé seguimiento) y, para quien ve comisiones, la
 * comisión por proveedor. Lo calcula el servidor (`/api/crm/reportes/cierre`) con el mismo periodo y las mismas exclusiones que el resto de la pantalla.
 *
 * Cada porcentaje lleva su base (cuántas operaciones lo sostienen): con pocas operaciones un porcentaje es ruido, y la pantalla lo dice.
 * Una cantidad nunca suma dos monedas: la comisión por proveedor tiene un renglón por moneda.
 */

import { dinero } from "@/components/panel";
import { Tarjeta, Vacio } from "@/components/tremor/shell";
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRoot, TableRow } from "@/components/tremor/Table";

export interface GrupoCierre { grupo: string; vendidas: number; perdidas: number; canceladas: number; abiertas: number; cerradas: number; cierre_pct: number | null }
export interface AbiertaCierre { id: number; folio: number | null; cliente_nombre: string; destino: string; vendedor_nombre: string; dias: number; avisos: number; con_recordatorio: boolean }
export interface ComisionProveedor { proveedor: string; moneda: string; moneda_comision: string; ventas: number; sin_comision: number; vendido: number; comision: number; comision_pct: number | null }
export interface Cierre {
  totales: { vendidas: number; perdidas: number; canceladas: number; abiertas: number; cerradas: number; cierre_pct: number | null; cancelacion_pct: number | null; ventas: number };
  por_proveedor: GrupoCierre[];
  por_destino: GrupoCierre[];
  por_vendedor: GrupoCierre[];
  dias_hasta_cerrar: { n: number; mediana: number | null; promedio: number | null };
  abiertas: { total: number; sin_avisos_ni_recordatorio: number; mostradas: number; lista: AbiertaCierre[] };
  comisiones_ocultas: boolean;
  comision_por_proveedor: ComisionProveedor[] | null;
}

export const CIERRE_VACIO: Cierre = {
  totales: { vendidas: 0, perdidas: 0, canceladas: 0, abiertas: 0, cerradas: 0, cierre_pct: null, cancelacion_pct: null, ventas: 0 },
  por_proveedor: [], por_destino: [], por_vendedor: [],
  dias_hasta_cerrar: { n: 0, mediana: null, promedio: null },
  abiertas: { total: 0, sin_avisos_ni_recordatorio: 0, mostradas: 0, lista: [] },
  comisiones_ocultas: false, comision_por_proveedor: null,
};

const POCAS = 5;   // por debajo de esta base, el porcentaje se muestra pero se avisa que son pocas operaciones

function pct(valor: number | null) {
  return valor === null ? "—" : `${valor.toLocaleString("es-MX", { maximumFractionDigits: 1 })}%`;
}

function TablaGrupos({ titulo, columna, filas }: { titulo: string; columna: string; filas: GrupoCierre[] }) {
  return (
    <section>
      <h3 className="mb-2 text-sm font-semibold text-gray-900 dark:text-gray-50">{titulo}</h3>
      {filas.length === 0 ? (
        <Vacio texto="Todavía no hay viajes cerrados." />
      ) : (
        <TableRoot>
          <Table>
            <caption className="sr-only">{titulo}</caption>
            <TableHead>
              <TableRow>
                <TableHeaderCell>{columna}</TableHeaderCell>
                <TableHeaderCell className="text-right">Vendidas</TableHeaderCell>
                <TableHeaderCell className="text-right">Perdidas</TableHeaderCell>
                <TableHeaderCell className="text-right">Canceladas</TableHeaderCell>
                <TableHeaderCell className="text-right">Conversión</TableHeaderCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {filas.map((g) => (
                <TableRow key={g.grupo}>
                  <TableCell className="text-gray-900 dark:text-gray-50">{g.grupo}</TableCell>
                  <TableCell className="text-right tabular-nums text-emerald-700 dark:text-emerald-500">{g.vendidas}</TableCell>
                  <TableCell className="text-right tabular-nums text-red-700 dark:text-red-500">{g.perdidas}</TableCell>
                  <TableCell className="text-right tabular-nums text-red-700 dark:text-red-500">{g.canceladas}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {pct(g.cierre_pct)}
                    <span className="ml-1 text-xs text-gray-400">de {g.cerradas}{g.cerradas > 0 && g.cerradas < POCAS ? " · pocas operaciones" : ""}</span>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableRoot>
      )}
    </section>
  );
}

export function ReportesCierre({ datos }: { datos: Cierre }) {
  const t = datos.totales;
  const dias = datos.dias_hasta_cerrar;
  const abiertas = datos.abiertas;
  return (
    <div className="space-y-8">
      <div>
        <h2 className="text-base font-semibold text-gray-900 dark:text-gray-50">Conversión con más detalle</h2>
        <p className="mt-1 text-sm text-gray-500">
          La conversión es lo vendido entre vendido, perdido y cancelado; lo abierto no cuenta hasta que se cierre. Junto a cada porcentaje ves de cuántos viajes sale.
        </p>
      </div>

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Tarjeta etiqueta="Conversión" valor={pct(t.cierre_pct)} pie={`de ${t.cerradas} viajes cerrados`} />
        <Tarjeta etiqueta="Ventas canceladas" valor={pct(t.cancelacion_pct)} pie={`de ${t.ventas} ventas`} />
        <Tarjeta
          etiqueta="Días de cotización a venta"
          valor={dias.mediana === null ? "—" : String(dias.mediana)}
          pie={dias.n ? `lo normal, de ${dias.n} venta${dias.n !== 1 ? "s" : ""}` : "ninguna venta tiene fecha de cotización"}
        />
        <Tarjeta etiqueta="Abiertas sin avisos ni recordatorio" valor={String(abiertas.sin_avisos_ni_recordatorio)} pie={`de ${abiertas.total} abiertas`} />
      </div>

      <div className="grid gap-8 lg:grid-cols-2">
        <TablaGrupos titulo="Conversión por proveedor" columna="Proveedor" filas={datos.por_proveedor} />
        <TablaGrupos titulo="Conversión por destino" columna="Destino" filas={datos.por_destino} />
      </div>
      <TablaGrupos titulo="Conversión por vendedor" columna="Vendedor" filas={datos.por_vendedor} />

      <section>
        <h3 className="mb-2 text-sm font-semibold text-gray-900 dark:text-gray-50">Cotizaciones abiertas, las que llevan más días primero</h3>
        {abiertas.lista.length === 0 ? (
          <Vacio texto="No hay cotizaciones abiertas." />
        ) : (
          <>
            <TableRoot>
              <Table>
                <caption className="sr-only">Cotizaciones abiertas</caption>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>Cliente</TableHeaderCell>
                    <TableHeaderCell className="hidden md:table-cell">Destino</TableHeaderCell>
                    <TableHeaderCell className="hidden md:table-cell">Vendedor</TableHeaderCell>
                    <TableHeaderCell className="text-right">Días abierta</TableHeaderCell>
                    <TableHeaderCell className="text-right">Avisos de seguimiento</TableHeaderCell>
                    <TableHeaderCell className="text-right">Recordatorio tuyo</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {abiertas.lista.map((q) => (
                    <TableRow key={q.id}>
                      <TableCell className="text-gray-900 dark:text-gray-50">{q.folio ? `#${q.folio} ` : ""}{q.cliente_nombre}</TableCell>
                      <TableCell className="hidden md:table-cell">{q.destino}</TableCell>
                      <TableCell className="hidden md:table-cell">{q.vendedor_nombre}</TableCell>
                      <TableCell className="text-right tabular-nums">{q.dias}</TableCell>
                      <TableCell className={`text-right tabular-nums ${q.avisos > 0 ? "text-emerald-700 dark:text-emerald-500" : "text-gray-500"}`}>
                        {q.avisos > 0 ? q.avisos : "ninguno"}
                      </TableCell>
                      <TableCell className={`text-right ${q.con_recordatorio ? "text-emerald-700 dark:text-emerald-500" : "text-gray-500"}`}>
                        {q.con_recordatorio ? "Tiene" : "No tiene"}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableRoot>
            {abiertas.total > abiertas.mostradas && <p className="mt-2 text-sm text-gray-400">Se muestran las {abiertas.mostradas} que llevan más días, de {abiertas.total}.</p>}
            <p className="mt-2 text-sm text-gray-400">Avisos de seguimiento: los que el bot te manda solo sobre una cotización abierta (hasta tres, y un cuarto que pregunta si la cierras). Recordatorio tuyo: uno que pediste y todavía no suena.</p>
          </>
        )}
      </section>

      {!datos.comisiones_ocultas && datos.comision_por_proveedor && (
        <section>
          <h3 className="mb-2 text-sm font-semibold text-gray-900 dark:text-gray-50">Comisión por proveedor</h3>
          {datos.comision_por_proveedor.length === 0 ? (
            <Vacio texto="Todavía no hay ventas con comisión." />
          ) : (
            <>
              <TableRoot>
                <Table>
                  <caption className="sr-only">Comisión por proveedor y moneda</caption>
                  <TableHead>
                    <TableRow>
                      <TableHeaderCell>Proveedor</TableHeaderCell>
                      <TableHeaderCell className="text-right">Ventas</TableHeaderCell>
                      <TableHeaderCell className="text-right">Vendido</TableHeaderCell>
                      <TableHeaderCell className="text-right">Comisión</TableHeaderCell>
                      <TableHeaderCell className="text-right">% del precio</TableHeaderCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {datos.comision_por_proveedor.map((c) => (
                      <TableRow key={`${c.proveedor}-${c.moneda}-${c.moneda_comision}`}>
                        <TableCell className="text-gray-900 dark:text-gray-50">{c.proveedor}</TableCell>
                        <TableCell className="text-right tabular-nums">{c.ventas}</TableCell>
                        <TableCell className="text-right tabular-nums">{dinero(c.vendido, c.moneda, true)}</TableCell>
                        <TableCell className="text-right tabular-nums">{dinero(c.comision, c.moneda_comision, true)}{c.sin_comision > 0 ? ` · ${c.sin_comision} sin comisión` : ""}</TableCell>
                        <TableCell className="text-right tabular-nums">{pct(c.comision_pct)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableRoot>
              <p className="mt-2 text-sm text-gray-400">Es la comisión que registras en cada venta. No incluye lo que le pagas al proveedor, porque eso no se registra. Cada moneda va aparte.</p>
            </>
          )}
        </section>
      )}
    </div>
  );
}
