"use client";

/**
 * El directorio de proveedores de la franquicia: nombre y contactos, nada más.
 *
 * Es información de referencia, igual que en el bot («¿qué proveedores tengo?»): sin operaciones ni cifras.
 * Solo se lee; los proveedores y sus contactos se agregan, cambian y quitan hablando con el bot. Lo puede ver
 * cualquier persona de la franquicia, como en el bot.
 */

import { useMemo, useState } from "react";
import { getProveedores } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, EsqueletoTabla, Fondo, Vacio } from "@/components/tremor/shell";
import { AvisoError } from "@/components/inicio";
import { PortalesDeProveedores } from "@/components/portales-de-proveedores";
import { Input } from "@/components/tremor/Input";
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRoot, TableRow } from "@/components/tremor/Table";

type Contacto = { nombre: string; telefono: string | null; correo: string | null };
type Proveedor = { id: number; nombre: string; contactos: Contacto[] };

/** Sin acentos ni mayúsculas, para que «hotel do» encuentre «Hotel Do» y «lopez» a «López». */
const plano = (texto: string) => texto.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

export default function ProveedoresPage() {
  const { datos: proveedores, cargando, error, recargar } = useDatos<Proveedor[]>(getProveedores, []);
  const [busqueda, setBusqueda] = useState("");
  const mostrados = useMemo(() => {
    const q = plano(busqueda.trim());
    if (!q) return proveedores;
    return proveedores.filter((p) => plano(p.nombre).includes(q) || p.contactos.some((c) => plano(c.nombre).includes(q)));
  }, [proveedores, busqueda]);

  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          eyebrow="Espacio de trabajo"
          titulo="Proveedores"
          detalle={cargando ? "Cargando…" : `${proveedores.length} proveedor${proveedores.length !== 1 ? "es" : ""}`}
        />
        <PortalesDeProveedores />
        {cargando ? (
          <EsqueletoTabla />
        ) : error ? (
          <AvisoError fallos={["los proveedores"]} alReintentar={recargar} />
        ) : proveedores.length === 0 ? (
          <Vacio texto="Aún no hay proveedores" pie="Se agregan al registrar una venta o pidiéndoselo al bot." />
        ) : (
          <div className="space-y-4">
            <Input type="search" value={busqueda} onChange={(e) => setBusqueda(e.target.value)} placeholder="Buscar proveedor o contacto" aria-label="Buscar proveedor o contacto" className="max-w-sm" />
            {mostrados.length === 0 ? (
              <Vacio texto="Ningún proveedor coincide" />
            ) : (
              <>
                {/* En el celular: una tarjeta por proveedor, con sus contactos uno debajo de otro y sin cortar el correo. */}
                <ul className="space-y-2.5 md:hidden">
                  {mostrados.map((p) => (
                    <li key={p.id} className="rounded-xl border border-gray-200/70 bg-white p-3.5 shadow-sm">
                      <p className="text-sm font-semibold text-slate-950">{p.nombre}</p>
                      {p.contactos.length === 0 ? (
                        <p className="mt-1 text-xs text-slate-400">Sin contactos</p>
                      ) : (
                        <ul className="mt-1.5 divide-y divide-slate-100">
                          {p.contactos.map((c, i) => (
                            <li key={i} className="py-1.5 text-sm">
                              <p className="font-medium text-slate-800">{c.nombre}</p>
                              {c.telefono ? (
                                <a href={`tel:${c.telefono}`} className="flex min-h-11 items-center text-slate-600">
                                  {c.telefono}
                                </a>
                              ) : null}
                              {c.correo ? (
                                <a href={`mailto:${c.correo}`} className="flex min-h-11 items-center break-all text-slate-600">
                                  {c.correo}
                                </a>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  ))}
                </ul>
              <TableRoot className="max-md:hidden">
                <Table>
                  <TableHead>
                    <TableRow>
                      <TableHeaderCell>Proveedor</TableHeaderCell>
                      <TableHeaderCell>Contactos</TableHeaderCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {mostrados.map((p) => (
                      <TableRow key={p.id}>
                        <TableCell className="align-top font-medium text-slate-900">{p.nombre}</TableCell>
                        <TableCell>
                          {p.contactos.length === 0 ? (
                            <span className="text-slate-400">—</span>
                          ) : (
                            <ul className="space-y-1.5">
                              {p.contactos.map((c, i) => (
                                <li key={i} className="text-sm">
                                  <span className="font-medium text-slate-800">{c.nombre}</span>
                                  {c.telefono ? (
                                    <>
                                      {" · "}
                                      <a href={`tel:${c.telefono}`} className="text-slate-600 hover:underline max-md:inline-flex max-md:min-h-11 max-md:items-center">
                                        {c.telefono}
                                      </a>
                                    </>
                                  ) : null}
                                  {c.correo ? (
                                    <>
                                      {" · "}
                                      <a href={`mailto:${c.correo}`} className="text-slate-600 hover:underline max-md:inline-flex max-md:min-h-11 max-md:items-center">
                                        {c.correo}
                                      </a>
                                    </>
                                  ) : null}
                                </li>
                              ))}
                            </ul>
                          )}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableRoot>
              </>
            )}
          </div>
        )}
      </Fondo>
    </PageTransition>
  );
}
