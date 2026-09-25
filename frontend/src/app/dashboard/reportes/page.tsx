"use client";

/**
 * Conversión y por qué se caen las ventas.
 *
 * De cada diez viajes cotizados, cuántos se cerraron. Es la pregunta que un
 * dueño de agencia hace y que hasta ahora no podía contestar con nada.
 *
 * Los motivos salen de `motivo_cancelacion`, que existe justamente para
 * esto: en prosa libre cada quien lo escribe distinto y no hay nada que
 * agrupar.
 *
 * Lo cancelado por error de captura no cuenta en ningún número de aquí. Un
 * duplicado no es un cliente que se perdió —nunca fue una oportunidad— y
 * meterlo en la división hace que los dedazos se vean como ventas caídas.
 */

import {
  RiPercentLine, RiCheckboxCircleLine, RiTimeLine, RiCloseCircleLine,
} from "@remixicon/react";
import { getReportes } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { dinero, mes } from "@/components/panel";
import { PageTransition } from "@/components/page-transition";
import { Card } from "@/components/tremor/Card";
import { Encabezado, Fondo, Tarjeta, Vacio } from "@/components/tremor/shell";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRoot,
  TableRow,
} from "@/components/tremor/Table";

interface PorEstatus { estatus: string; n: number; monto: number }
interface Motivo { motivo: string; n: number }
interface PorMes { mes: string; vendidas: number; cotizadas: number; canceladas: number }

interface Reportes {
  por_estatus: PorEstatus[];
  motivos: Motivo[];
  por_mes: PorMes[];
  errores_captura: number;
}

const VACIO: Reportes = {
  por_estatus: [], motivos: [], por_mes: [], errores_captura: 0,
};

function porcentaje(parte: number, total: number) {
  if (!total) return "—";
  return `${Math.round((parte / total) * 100)}%`;
}

export default function ReportesPage() {
  const { datos, cargando } = useDatos<Reportes>(
    () => getReportes().then((d) => ({ ...VACIO, ...d })),
    VACIO
  );

  const cuenta = (e: string) =>
    datos.por_estatus.find((x) => x.estatus === e)?.n ?? 0;
  const vendidas = cuenta("vendida");
  const cotizadas = cuenta("cotizada");
  const canceladas = cuenta("cancelada");
  const total = vendidas + cotizadas + canceladas;

  // Se convierte sobre todo lo que entró, no solo sobre lo que sigue
  // abierto: una cotización que se canceló también fue una oportunidad.
  const conversion = porcentaje(vendidas, total);
  const vendido = datos.por_estatus.find((x) => x.estatus === "vendida")?.monto ?? 0;

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          titulo="Reportes"
          detalle={
            cargando ? "Cargando…" : `${total} viaje${total !== 1 ? "s" : ""} en total`
          }
        />

        <div className="space-y-8 p-4 md:px-10 md:py-8">
          {!cargando && total === 0 && (
            <Card className="p-0">
              <Vacio
                texto="Todavía no hay nada que reportar."
                pie="Los números aparecen cuando se registren viajes desde WhatsApp."
              />
            </Card>
          )}

          {!cargando && total > 0 && (
            <>
              <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
                <Tarjeta
                  etiqueta="Conversión"
                  valor={conversion}
                  pie="cotizadas que cerraron"
                  icono={RiPercentLine}
                />
                <Tarjeta etiqueta="Vendidas" valor={String(vendidas)} pie={dinero(vendido)} icono={RiCheckboxCircleLine} />
                <Tarjeta etiqueta="Abiertas" valor={String(cotizadas)} pie="sin cerrar" icono={RiTimeLine} />
                <Tarjeta
                  etiqueta="Canceladas"
                  valor={String(canceladas)}
                  pie={porcentaje(canceladas, total)}
                  icono={RiCloseCircleLine}
                />
              </div>

              <section>
                <h2 className="mb-3 text-base font-semibold text-gray-900 dark:text-gray-50">
                  Por mes
                </h2>
                <Card className="p-0">
                  <TableRoot>
                    <Table>
                      <caption className="sr-only">Viajes por mes y estatus</caption>
                      <TableHead>
                        <TableRow>
                          <TableHeaderCell>Mes</TableHeaderCell>
                          <TableHeaderCell className="text-right">Vendidas</TableHeaderCell>
                          <TableHeaderCell className="text-right">Abiertas</TableHeaderCell>
                          <TableHeaderCell className="text-right">Canceladas</TableHeaderCell>
                          <TableHeaderCell className="text-right">Conversión</TableHeaderCell>
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {datos.por_mes.map((m) => {
                          const t = m.vendidas + m.cotizadas + m.canceladas;
                          return (
                            <TableRow key={m.mes}>
                              <TableCell className="text-gray-900 dark:text-gray-50">
                                {mes(m.mes)}
                              </TableCell>
                              <TableCell className="text-right tabular-nums text-emerald-700 dark:text-emerald-500">
                                {m.vendidas}
                              </TableCell>
                              <TableCell className="text-right tabular-nums text-amber-700 dark:text-amber-500">
                                {m.cotizadas}
                              </TableCell>
                              <TableCell className="text-right tabular-nums text-red-700 dark:text-red-500">
                                {m.canceladas}
                              </TableCell>
                              <TableCell className="text-right tabular-nums">
                                {porcentaje(m.vendidas, t)}
                              </TableCell>
                            </TableRow>
                          );
                        })}
                      </TableBody>
                    </Table>
                  </TableRoot>
                </Card>
              </section>

              <section>
                <h2 className="mb-3 text-base font-semibold text-gray-900 dark:text-gray-50">
                  Motivo de cancelación
                </h2>
                <Card className="p-0">
                  {datos.motivos.length === 0 ? (
                    <Vacio texto="Ninguna cancelada todavía." />
                  ) : (
                    <TableRoot>
                      <Table>
                        <caption className="sr-only">Motivos de cancelación</caption>
                        <TableHead>
                          <TableRow>
                            <TableHeaderCell>Motivo</TableHeaderCell>
                            <TableHeaderCell className="text-right">Viajes</TableHeaderCell>
                            <TableHeaderCell className="hidden text-right md:table-cell">
                              Del total cancelado
                            </TableHeaderCell>
                          </TableRow>
                        </TableHead>
                        <TableBody>
                          {datos.motivos.map((m) => (
                            <TableRow key={m.motivo}>
                              <TableCell className="text-gray-900 dark:text-gray-50">
                                {m.motivo}
                              </TableCell>
                              <TableCell className="text-right tabular-nums">{m.n}</TableCell>
                              <TableCell className="hidden text-right tabular-nums text-gray-500 md:table-cell">
                                {porcentaje(m.n, canceladas)}
                              </TableCell>
                            </TableRow>
                          ))}
                        </TableBody>
                      </Table>
                    </TableRoot>
                  )}
                </Card>
                {datos.errores_captura > 0 && (
                  <p className="mt-2 text-sm text-gray-400">
                    {datos.errores_captura} registro
                    {datos.errores_captura !== 1 ? "s" : ""} se cancel
                    {datos.errores_captura !== 1 ? "aron" : "ó"} por error de captura y
                    no cuenta{datos.errores_captura !== 1 ? "n" : ""} en estos números.
                  </p>
                )}
              </section>
            </>
          )}
        </div>
      </Fondo>
    </PageTransition>
  );
}
