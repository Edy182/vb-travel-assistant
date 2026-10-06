"use client";

/**
 * Administración de la plataforma: las franquicias y el monitor del Staff Bot.
 *
 * Solo para quien administra la plataforma. Una franquicia nueva nace aquí con su dueña: el correo y la
 * contraseña son la puerta de la franquicia al panel, y la dueña queda lista para escribirle al bot. Cada socio
 * que no quiere ver las ventas de otro es una franquicia aparte, con el mismo nombre si hace falta (lo único
 * que no se repite es el identificador).
 *
 * Antes esta página administraba las franquicias del servidor viejo (con sus credenciales de Twilio y de
 * proveedores y el botón de HotelDO): se retiró con ese servidor (2026-10-06).
 */

import Link from "next/link";
import { useState } from "react";
import { crearFranquicia, getFranquicias, restablecerFranquicia, verComo, type Franquicia } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, Fondo, Vacio } from "@/components/tremor/shell";
import { Button } from "@/components/tremor/Button";
import { Input } from "@/components/tremor/Input";
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRoot, TableRow } from "@/components/tremor/Table";

const VACIO = { franquicia: "", slug: "", email: "", password: "", dueno: "", whatsapp: "" };

export default function AdminPage() {
  const { is_admin: esAdmin } = useSesion();
  const { datos: franquicias, cargando, recargar } = useDatos<Franquicia[]>(getFranquicias, []);
  const [formulario, setFormulario] = useState(VACIO);
  const [abierto, setAbierto] = useState(false);
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);

  async function crear(evento: React.FormEvent) {
    evento.preventDefault();
    setError("");
    setGuardando(true);
    const datos: Record<string, string> = { ...formulario };
    if (!datos.slug) delete datos.slug;
    const respuesta = await crearFranquicia(datos);
    setGuardando(false);
    if (!respuesta.ok) {
      setError(respuesta.error);
      return;
    }
    setFormulario(VACIO);
    setAbierto(false);
    recargar();
  }

  const [conClave, setConClave] = useState<Franquicia | null>(null);
  const [claveNueva, setClaveNueva] = useState("");

  async function guardarClave(evento: React.FormEvent) {
    evento.preventDefault();
    if (!conClave) return;
    setError("");
    const respuesta = await restablecerFranquicia(conClave.id, claveNueva);
    if (!respuesta.ok) {
      setError(respuesta.error);
      return;
    }
    setConClave(null);
    setClaveNueva("");
  }

  async function ver(franquicia: Franquicia) {
    setError("");
    if (await verComo(franquicia.id)) window.location.href = "/dashboard";
    else setError("No se pudo abrir esa franquicia.");
  }

  if (!esAdmin) {
    return (
      <PageTransition>
        <Fondo>
          <Encabezado titulo="Administración" detalle="Solo el administrador de la plataforma puede ver esta página." />
        </Fondo>
      </PageTransition>
    );
  }

  const campo = (clave: keyof typeof VACIO, etiqueta: string, extra: Record<string, string> = {}) => (
    <label className="text-sm">
      {etiqueta}
      <Input value={formulario[clave]} onChange={(e) => setFormulario({ ...formulario, [clave]: e.target.value })} {...extra} />
    </label>
  );

  return (
    <PageTransition>
      <Fondo>
        <Encabezado titulo="Administración" detalle={cargando ? "Cargando…" : `${franquicias.length} franquicia${franquicias.length !== 1 ? "s" : ""}`} />
        <div className="mt-6 space-y-6 lg:mt-10">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Link href="/dashboard/monitor" className="text-sm text-gray-600 underline hover:text-gray-900">
              Monitor del Staff Bot
            </Link>
            <Button onClick={() => setAbierto(!abierto)}>{abierto ? "Cancelar" : "Nueva franquicia"}</Button>
          </div>

          {abierto && (
            <form onSubmit={crear} className="grid grid-cols-1 gap-4 rounded-lg border border-gray-200 p-4 sm:grid-cols-2 dark:border-gray-800">
              {campo("franquicia", "Nombre de la franquicia", { required: "true", placeholder: "Viajes Bumeran Polaris" })}
              {campo("slug", "Identificador corto (opcional, no se repite)", { placeholder: "polaris-sur" })}
              {campo("email", "Correo con el que la franquicia entra al panel", { type: "email", required: "true" })}
              {campo("password", "Contraseña del panel (mínimo 8)", { type: "password", autoComplete: "new-password", required: "true" })}
              {campo("dueno", "Nombre completo de la dueña o dueño", { required: "true" })}
              {campo("whatsapp", "WhatsApp de la dueña (con clave de país)", { placeholder: "+52 55 1234 5678", required: "true" })}
              <div className="sm:col-span-2">
                <Button type="submit" disabled={guardando}>
                  {guardando ? "Creando…" : "Crear franquicia"}
                </Button>
              </div>
            </form>
          )}

          {conClave && (
            <form onSubmit={guardarClave} className="grid grid-cols-1 gap-4 rounded-lg border border-gray-200 p-4 sm:grid-cols-2 dark:border-gray-800">
              <p className="text-sm sm:col-span-2">
                Contraseña de acceso de <strong>{conClave.nombre}</strong> ({conClave.email}). Dísela por un medio privado; ella la cambia en «Mi contraseña».
              </p>
              <label className="text-sm">
                Contraseña nueva (mínimo 8)
                <Input type="password" autoComplete="new-password" value={claveNueva} onChange={(e) => setClaveNueva(e.target.value)} required />
              </label>
              <div className="flex items-end gap-2">
                <Button type="submit">Guardar contraseña</Button>
                <Button type="button" variant="secondary" onClick={() => setConClave(null)}>
                  Cancelar
                </Button>
              </div>
            </form>
          )}

          {error && (
            <p role="alert" className="text-sm text-red-600">
              {error}
            </p>
          )}

          {!cargando && franquicias.length === 0 ? (
            <Vacio texto="Todavía no hay franquicias." />
          ) : (
            <TableRoot>
              <Table>
                <caption className="sr-only">Franquicias de la plataforma</caption>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>Franquicia</TableHeaderCell>
                    <TableHeaderCell className="hidden md:table-cell">Identificador</TableHeaderCell>
                    <TableHeaderCell className="hidden md:table-cell">Correo de acceso</TableHeaderCell>
                    <TableHeaderCell className="text-right">Personas</TableHeaderCell>
                    <TableHeaderCell className="text-right">Dueños</TableHeaderCell>
                    <TableHeaderCell className="text-right">Tablero</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {franquicias.map((f) => (
                    <TableRow key={f.id}>
                      <TableCell>{f.nombre}</TableCell>
                      <TableCell className="hidden md:table-cell">{f.slug}</TableCell>
                      <TableCell className="hidden md:table-cell">{f.email}</TableCell>
                      <TableCell className="text-right">{f.personas}</TableCell>
                      <TableCell className="text-right">{f.duenos}</TableCell>
                      <TableCell className="text-right">
                        <div className="flex justify-end gap-2">
                          <Button variant="secondary" onClick={() => setConClave(f)}>
                            Contraseña
                          </Button>
                          <Button variant="secondary" onClick={() => ver(f)}>
                            Ver como
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableRoot>
          )}
        </div>
      </Fondo>
    </PageTransition>
  );
}
