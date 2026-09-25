"use client";

/**
 * Los viajes de la franquicia: cotizados, vendidos y cancelados.
 *
 * Se llama viajes y no ventas porque es lo único que es verdad en los tres
 * estados. Un registro cotizado no es una venta y uno cancelado dejó de
 * serlo; los tres son un viaje. El estatus ya vive en su columna.
 *
 * Esta pantalla está escrita con los componentes de Tremor —Card, Table,
 * Badge, Input— a modo de prueba. Si el lenguaje visual convence, las otras
 * cuatro siguen el mismo camino; si no, se tira una pantalla y no cinco.
 *
 * Lo que cambia es la presentación. Los datos, el filtro y la regla de
 * cuándo mostrar el saldo son los mismos de antes.
 */

import { useState } from "react";
import { RiSearchLine } from "@remixicon/react";
import { getVentas } from "@/lib/api";
import { useSesion } from "@/hooks/useSesion";
import { useDatos } from "@/hooks/useDatos";
import { cuando, dinero, fecha } from "@/components/panel";
import { PageTransition } from "@/components/page-transition";
import { Card } from "@/components/tremor/Card";
import { Encabezado, Fondo, Tarjeta } from "@/components/tremor/shell";
import { Badge } from "@/components/tremor/Badge";
import { Input } from "@/components/tremor/Input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRoot,
  TableRow,
} from "@/components/tremor/Table";
import { cx } from "@/utils/cx";

interface Viaje {
  id: number;
  folio: number | null;
  cliente_nombre: string;
  cliente_telefono: string;
  vendedor_nombre: string;
  destino: string;
  hotel: string;
  fecha_ida: string;
  fecha_vuelta: string;
  precio_venta: number | null;
  comision: number | null;
  moneda: string;
  estatus: string;
  created_at: string;
  abonado: number;
  fecha_limite_pago: string | null;
}

// Verde para lo vendido, que es lo único que se celebra. Lo abierto en
// ámbar porque pide acción, y lo cancelado en rojo apagado: ya pasó.
const VARIANTE: Record<string, "success" | "warning" | "error" | "neutral"> = {
  vendida: "success",
  cotizada: "warning",
  cancelada: "error",
};

/**
 * Si de esta venta se está llevando la cuenta del dinero.
 *
 * Hace falta que alguien haya empezado: un abono registrado o una fecha
 * límite puesta. Sin ninguno de los dos, que no haya pagos NO significa que
 * el cliente deba — significa que nadie lo apuntó.
 */
function seSigueElPago(v: Viaje) {
  if (v.estatus !== "vendida" || !v.precio_venta) return false;
  return (v.abonado || 0) > 0 || Boolean(v.fecha_limite_pago);
}

export default function ViajesPage() {
  const [busqueda, setBusqueda] = useState("");
  const { datos: ventas, cargando } = useDatos<Viaje[]>(getVentas, []);
  const { hayEquipo } = useSesion();
  const haySaldos = ventas.some(seSigueElPago);

  const q = busqueda.trim().toLowerCase();
  const filtradas = q
    ? ventas.filter((v) =>
        [v.cliente_nombre, v.destino, v.hotel, v.vendedor_nombre].some((campo) =>
          (campo || "").toLowerCase().includes(q)
        )
      )
    : ventas;

  // Se suma lo filtrado y no el total: si el dueño busca "Gisela", el número
  // de arriba tiene que ser el de Gisela o engaña.
  const vendidas = filtradas.filter((v) => v.estatus === "vendida");
  const totalVendido = vendidas.reduce((s, v) => s + (v.precio_venta || 0), 0);
  const totalComision = vendidas.reduce((s, v) => s + (v.comision || 0), 0);

  return (
    <PageTransition>
      <Fondo>
        <div className="sticky top-14 z-30 border-b border-gray-200 bg-white px-4 py-5 md:top-0 md:px-8 md:py-6 dark:border-gray-800 dark:bg-gray-950">
          <h1 className="text-lg font-semibold text-gray-900 dark:text-gray-50">
            Viajes
          </h1>
          <p className="mt-0.5 text-sm text-gray-500 dark:text-gray-500">
            {cargando
              ? "Cargando…"
              : `${filtradas.length} registro${filtradas.length !== 1 ? "s" : ""}`}
          </p>
        </div>

        <div className="space-y-6 p-4 md:p-8">
          {!cargando && vendidas.length > 0 && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:max-w-lg">
              <Card>
                <p className="text-sm text-gray-500 dark:text-gray-500">Vendido</p>
                <p className="mt-1 text-3xl font-semibold text-gray-900 dark:text-gray-50">
                  {dinero(totalVendido)}
                </p>
              </Card>
              <Card>
                <p className="text-sm text-gray-500 dark:text-gray-500">Comisión</p>
                <p className="mt-1 text-3xl font-semibold text-gray-900 dark:text-gray-50">
                  {dinero(totalComision)}
                </p>
              </Card>
            </div>
          )}

          <Input
            type="search"
            inputClassName="pl-9"
            placeholder={
              hayEquipo
                ? "Buscar por cliente, destino, hotel o staff…"
                : "Buscar por cliente, destino u hotel…"
            }
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
          />

          <Card className="p-0">
            <TableRoot>
              <Table>
                <caption className="sr-only">
                  Viajes registrados de la franquicia
                </caption>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>Cliente</TableHeaderCell>
                    <TableHeaderCell>Destino</TableHeaderCell>
                    <TableHeaderCell className="hidden md:table-cell">
                      Fechas
                    </TableHeaderCell>
                    <TableHeaderCell className="text-right">Precio</TableHeaderCell>
                    <TableHeaderCell className="hidden text-right md:table-cell">
                      Comisión
                    </TableHeaderCell>
                    {haySaldos && (
                      <TableHeaderCell className="text-right">Saldo</TableHeaderCell>
                    )}
                    {hayEquipo && (
                      <TableHeaderCell className="hidden md:table-cell">
                        Staff
                      </TableHeaderCell>
                    )}
                    <TableHeaderCell>Estatus</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {filtradas.map((v) => (
                    <TableRow key={v.id}>
                      <TableCell className="font-medium text-gray-900 dark:text-gray-50">
                        {v.cliente_nombre}
                        {v.folio ? (
                          <span className="ml-1.5 text-xs font-normal text-gray-400">
                            #{v.folio}
                          </span>
                        ) : null}
                      </TableCell>
                      <TableCell>
                        {v.destino}
                        {v.hotel ? (
                          <span className="block text-xs text-gray-400">{v.hotel}</span>
                        ) : null}
                      </TableCell>
                      <TableCell className="hidden md:table-cell">
                        {fecha(v.fecha_ida)}
                        {v.fecha_vuelta ? ` – ${fecha(v.fecha_vuelta)}` : ""}
                      </TableCell>
                      <TableCell className="text-right tabular-nums text-gray-900 dark:text-gray-50">
                        {dinero(v.precio_venta, v.moneda)}
                      </TableCell>
                      <TableCell className="hidden text-right tabular-nums md:table-cell">
                        {dinero(v.comision, v.moneda)}
                      </TableCell>
                      {haySaldos && (
                        <TableCell className="text-right">
                          {seSigueElPago(v) ? <Saldo venta={v} /> : "—"}
                        </TableCell>
                      )}
                      {hayEquipo && (
                        <TableCell className="hidden md:table-cell">
                          {v.vendedor_nombre || "—"}
                        </TableCell>
                      )}
                      <TableCell>
                        <Badge variant={VARIANTE[v.estatus] || "neutral"}>
                          {v.estatus}
                        </Badge>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableRoot>

            {!cargando && filtradas.length === 0 && (
              <div className="py-16 text-center">
                <p className="text-sm text-gray-500">
                  {ventas.length === 0
                    ? "Todavía no hay viajes registrados."
                    : "Sin resultados"}
                </p>
                {ventas.length === 0 && (
                  <p className="mt-1 text-sm text-gray-400">
                    Se registran desde WhatsApp y aparecen aquí solos.
                  </p>
                )}
              </div>
            )}
          </Card>
        </div>
      </Fondo>
    </PageTransition>
  );
}

/**
 * El saldo del cliente y qué tan urgente es cobrarlo.
 *
 * El color sale de la fecha límite y no del monto: deber 2,000 que vencen
 * mañana es más urgente que deber 40,000 que vencen en tres meses.
 */
function Saldo({ venta }: { venta: Viaje }) {
  const falta = (venta.precio_venta || 0) - (venta.abonado || 0);
  if (falta <= 0) {
    return (
      <span className="font-medium text-emerald-700 dark:text-emerald-500">
        pagado
      </span>
    );
  }
  const c = cuando(venta.fecha_limite_pago);
  return (
    <div>
      <p className="tabular-nums text-gray-900 dark:text-gray-50">
        {dinero(falta, venta.moneda)}
      </p>
      {c.texto ? (
        <p
          className={cx(
            "text-xs",
            c.vencido
              ? "text-red-600"
              : c.urgente
                ? "text-amber-600"
                : "text-gray-400"
          )}
        >
          {c.texto}
        </p>
      ) : null}
    </div>
  );
}
