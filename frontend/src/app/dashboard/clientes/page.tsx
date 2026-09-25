"use client";

/**
 * Los clientes de la franquicia.
 *
 * Ordenados por su último viaje y no por nombre: a quien acaba de viajar es
 * a quien se le da seguimiento. El que compró una vez hace dos años no tiene
 * por qué estar hasta arriba.
 *
 * El teléfono no se muestra pero sí se busca: casi ninguno lo tiene lleno
 * —los documentos no siempre lo traen— así que la columna era una fila de
 * guiones. Sigue siendo la llave con la que un cliente no se duplica.
 */

import { useState } from "react";
import { getClientes } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { dinero, fecha } from "@/components/panel";
import { PageTransition } from "@/components/page-transition";
import { Card } from "@/components/tremor/Card";
import { Input } from "@/components/tremor/Input";
import { Encabezado, Fondo, Vacio } from "@/components/tremor/shell";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRoot,
  TableRow,
} from "@/components/tremor/Table";

interface Cliente {
  id: number;
  nombre: string;
  telefono: string;
  email: string;
  viajes: number;
  vendidos: number;
  vendido: number;
  ultimo: string | null;
}

export default function ClientesPage() {
  const [busqueda, setBusqueda] = useState("");
  const { datos: clientes, cargando } = useDatos<Cliente[]>(getClientes, []);

  const q = busqueda.trim().toLowerCase();
  const filtrados = q
    ? clientes.filter((c) =>
        [c.nombre, c.telefono, c.email].some((x) =>
          (x || "").toLowerCase().includes(q)
        )
      )
    : clientes;

  const repetidos = filtrados.filter((c) => c.vendidos > 1).length;

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          titulo="Clientes"
          detalle={
            cargando
              ? "Cargando…"
              : `${filtrados.length} cliente${filtrados.length !== 1 ? "s" : ""}` +
                (repetidos ? ` · ${repetidos} repiten` : "")
          }
        />

        <div className="space-y-6 p-4 md:px-10 md:py-8">
          <Input
            type="search"
            inputClassName="pl-9"
            placeholder="Buscar por nombre, teléfono o correo…"
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
          />

          <Card className="p-0">
            <TableRoot>
              <Table>
                <caption className="sr-only">Clientes de la franquicia</caption>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>Cliente</TableHeaderCell>
                    <TableHeaderCell className="text-right">Viajes</TableHeaderCell>
                    <TableHeaderCell className="text-right">Comprado</TableHeaderCell>
                    <TableHeaderCell className="hidden md:table-cell">
                      Último
                    </TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {filtrados.map((c) => (
                    <TableRow key={c.id}>
                      <TableCell className="font-medium text-gray-900 dark:text-gray-50">
                        {c.nombre}
                        {c.email ? (
                          <span className="block text-sm font-normal text-gray-400">
                            {c.email}
                          </span>
                        ) : null}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {c.vendidos}
                        {c.viajes > c.vendidos ? (
                          <span className="text-sm text-gray-400"> de {c.viajes}</span>
                        ) : null}
                      </TableCell>
                      <TableCell className="text-right tabular-nums text-gray-900 dark:text-gray-50">
                        {dinero(c.vendido)}
                      </TableCell>
                      <TableCell className="hidden md:table-cell">
                        {fecha(c.ultimo) || "—"}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableRoot>

            {!cargando && filtrados.length === 0 && (
              <Vacio
                texto={
                  clientes.length === 0 ? "Todavía no hay clientes." : "Sin resultados"
                }
                pie={
                  clientes.length === 0
                    ? "Se crean solos al registrar un viaje desde WhatsApp."
                    : undefined
                }
              />
            )}
          </Card>
        </div>
      </Fondo>
    </PageTransition>
  );
}
