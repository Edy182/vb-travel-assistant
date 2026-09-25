"use client";

/**
 * Los viajes de la franquicia: cotizados, vendidos y cancelados.
 *
 * Se llama viajes y no ventas porque es lo único que es verdad en los tres
 * estados. Un registro cotizado no es una venta y uno cancelado dejó de
 * serlo; los tres son un viaje. El estatus ya vive en su columna.
 *
 * La tabla es la `DataTable` de `tremorlabs/template-insights`, entera: trae
 * ordenar por columna, paginación y el renglón que se puede tocar. Al
 * tocarlo se abre un cajón con la venta completa — la tabla enseña siete
 * columnas porque más no caben, y una venta tiene dieciocho campos.
 */

import { useMemo, useState } from "react";
import type { Row } from "@tanstack/react-table";
import { getVentas } from "@/lib/api";
import { useSesion } from "@/hooks/useSesion";
import { useDatos } from "@/hooks/useDatos";
import { dinero } from "@/components/panel";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, Fondo, Tarjeta } from "@/components/tremor/shell";
import { DataTable } from "@/components/tabla/DataTable";
import { CajonViaje } from "@/components/tabla/cajon-viaje";
import { columnasViajes, type Viaje } from "@/components/tabla/columnas-viajes";

export default function ViajesPage() {
  const { datos: viajes, cargando } = useDatos<Viaje[]>(getVentas, []);
  const { hayEquipo } = useSesion();
  const [elegido, setElegido] = useState<Viaje | null>(null);
  const [abierto, setAbierto] = useState(false);

  const columnas = useMemo(() => columnasViajes({ hayEquipo }), [hayEquipo]);

  const vendidas = viajes.filter((v) => v.estatus === "vendida");
  const totalVendido = vendidas.reduce((s, v) => s + (v.precio_venta || 0), 0);
  const totalComision = vendidas.reduce((s, v) => s + (v.comision || 0), 0);

  function abrir(row: Row<Viaje>) {
    setElegido(row.original);
    setAbierto(true);
  }

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          titulo="Viajes"
          detalle={
            cargando
              ? "Cargando…"
              : `${viajes.length} registro${viajes.length !== 1 ? "s" : ""} · toca uno para verlo completo`
          }
        />

        <div className="mt-6 space-y-6 lg:mt-10">
          {!cargando && vendidas.length > 0 && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:max-w-2xl">
              <Tarjeta
                etiqueta="Vendido"
                valor={dinero(totalVendido)}
              />
              <Tarjeta
                etiqueta="Comisión"
                valor={dinero(totalComision)}
              />
            </div>
          )}

          <DataTable data={viajes} columns={columnas} onRowClick={abrir} />
        </div>

        <CajonViaje viaje={elegido} abierto={abierto} onCambio={setAbierto} />
      </Fondo>
    </PageTransition>
  );
}
