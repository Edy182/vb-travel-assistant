"use client";

/**
 * Los clientes de la franquicia.
 *
 * Ordenados por su última operación: la fecha de reserva más reciente de sus
 * ventas y cotizaciones, no el día en que se capturó (una venta pasada que se
 * carga hoy no hace al cliente «reciente»). A quien acaba de comprar o de
 * cotizar es a quien se le da seguimiento. La tabla es la `DataTable` del template, la misma de Viajes,
 * así que ordena y pagina igual — antes cada pantalla tenía su propia tabla
 * y no empataban entre pestañas.
 *
 * El teléfono no se muestra: casi ninguno lo tiene lleno y era una columna
 * de guiones. Sigue siendo la llave con la que un cliente no se duplica.
 */

import { getClientes } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { PageTransition } from "@/components/page-transition";
import { CRISTAL, Encabezado, Fondo, SinPermiso } from "@/components/tremor/shell";
import { DataTable } from "@/components/tabla/DataTable";
import {
  columnasClientes,
  type Cliente,
} from "@/components/tabla/columnas-clientes";

export default function ClientesPage() {
  const { permisos } = useSesion();
  const { datos: clientes, cargando } = useDatos<Cliente[]>(getClientes, []);
  const repetidos = clientes.filter((c) => c.vendidos > 1).length;

  if (!permisos.ver_todo) return <SinPermiso titulo="Clientes" />;

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          titulo="Clientes"
          detalle={
            cargando
              ? "Cargando…"
              : `${clientes.length} cliente${clientes.length !== 1 ? "s" : ""}` +
                (repetidos ? ` · ${repetidos} repiten` : "")
          }
        />
        <div className={`mt-6 lg:mt-10 ${CRISTAL}`}>
          <DataTable data={clientes} columns={columnasClientes} />
        </div>
      </Fondo>
    </PageTransition>
  );
}
