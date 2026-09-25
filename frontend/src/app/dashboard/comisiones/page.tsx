"use client";

/**
 * Lo que la agencia lleva ganado, por mes y por persona del staff.
 *
 * Solo cuenta lo vendido: una cotización no es una comisión y una cancelada
 * dejó de serlo. NO es "pagos" — no registra si la comisión ya se cobró del
 * mayorista; ese dato todavía no lo captura nadie.
 *
 * La tabla es la `DataTable` del template, la misma de Viajes y Clientes.
 */

import { useMemo } from "react";
import { getComisiones } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { dinero, mes } from "@/components/panel";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, Fondo, Tarjeta } from "@/components/tremor/shell";
import { DataTable } from "@/components/tabla/DataTable";
import {
  columnasComisiones,
  type Comision,
} from "@/components/tabla/columnas-comisiones";

export default function ComisionesPage() {
  const { datos: filas, cargando } = useDatos<Comision[]>(getComisiones, []);
  const { hayEquipo } = useSesion();
  const columnas = useMemo(() => columnasComisiones({ hayEquipo }), [hayEquipo]);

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
        <div className="mt-6 space-y-6 lg:mt-10">
          {!cargando && filas.length > 0 && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <Tarjeta etiqueta="Comisión" valor={dinero(comisionMes)} pie={mes(mesActual)} />
              <Tarjeta etiqueta="Vendido" valor={dinero(vendidoMes)} pie={mes(mesActual)} />
              <Tarjeta etiqueta="Viajes" valor={String(viajesMes)} pie={mes(mesActual)} />
            </div>
          )}
          <DataTable data={filas} columns={columnas} />
        </div>
      </Fondo>
    </PageTransition>
  );
}
