"use client";

/**
 * Lo que la agencia lleva ganado, por mes y por persona del staff.
 *
 * Solo cuenta lo vendido. Una cotización no es una comisión —todavía no
 * existe— y una cancelada dejó de serlo. Meterlas daría un número que se
 * siente bien y no se puede cobrar.
 *
 * Esto NO es "pagos": no registra abonos ni si la comisión ya se cobró del
 * mayorista. Ese dato todavía no lo captura nadie.
 */

import { RiHandCoinLine, RiWallet3Line, RiFlightTakeoffLine } from "@remixicon/react";
import { getComisiones } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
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

interface Fila {
  mes: string;
  staff: string;
  viajes: number;
  vendido: number;
  comision: number;
}

export default function ComisionesPage() {
  const { datos: filas, cargando } = useDatos<Fila[]>(getComisiones, []);
  const { hayEquipo } = useSesion();

  // El mes en curso es el número que importa; el resto es historia.
  const mesActual = filas.length ? filas[0].mes : "";
  const delMes = filas.filter((f) => f.mes === mesActual);
  const comisionMes = delMes.reduce((s, f) => s + (f.comision || 0), 0);
  const vendidoMes = delMes.reduce((s, f) => s + (f.vendido || 0), 0);
  const viajesMes = delMes.reduce((s, f) => s + (f.viajes || 0), 0);

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          titulo="Comisiones"
          detalle={cargando ? "Cargando…" : "Solo cuenta lo vendido"}
        />

        <div className="space-y-6 p-4 md:px-10 md:py-8">
          {!cargando && filas.length > 0 && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <Tarjeta
                etiqueta="Comisión"
                valor={dinero(comisionMes)}
                pie={mes(mesActual)}
                icono={RiHandCoinLine}
              />
              <Tarjeta etiqueta="Vendido" valor={dinero(vendidoMes)} pie={mes(mesActual)} icono={RiWallet3Line} />
              <Tarjeta etiqueta="Viajes" valor={String(viajesMes)} pie={mes(mesActual)} icono={RiFlightTakeoffLine} />
            </div>
          )}

          <Card className="p-0">
            <TableRoot>
              <Table>
                <caption className="sr-only">Comisiones por mes y por persona</caption>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>Mes</TableHeaderCell>
                    {hayEquipo && <TableHeaderCell>Staff</TableHeaderCell>}
                    <TableHeaderCell className="text-right">Viajes</TableHeaderCell>
                    <TableHeaderCell className="hidden text-right md:table-cell">
                      Vendido
                    </TableHeaderCell>
                    <TableHeaderCell className="text-right">Comisión</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {filas.map((f, i) => {
                    // Una línea por mes: sin esto, doce meses de tres
                    // personas son treinta y seis renglones iguales.
                    const nuevoMes = i === 0 || filas[i - 1].mes !== f.mes;
                    return (
                      <TableRow key={`${f.mes}-${f.staff}`}>
                        <TableCell className="text-gray-500">
                          {nuevoMes ? mes(f.mes) : ""}
                        </TableCell>
                        {hayEquipo && (
                          <TableCell className="text-gray-900 dark:text-gray-50">
                            {f.staff}
                          </TableCell>
                        )}
                        <TableCell className="text-right tabular-nums">
                          {f.viajes}
                        </TableCell>
                        <TableCell className="hidden text-right tabular-nums md:table-cell">
                          {dinero(f.vendido)}
                        </TableCell>
                        <TableCell className="text-right font-medium tabular-nums text-gray-900 dark:text-gray-50">
                          {dinero(f.comision)}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </TableRoot>

            {!cargando && filas.length === 0 && (
              <Vacio
                texto="Todavía no hay viajes vendidos."
                pie="La comisión aparece cuando un viaje pasa a vendida."
              />
            )}
          </Card>
        </div>
      </Fondo>
    </PageTransition>
  );
}
