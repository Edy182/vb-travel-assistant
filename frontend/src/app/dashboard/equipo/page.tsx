"use client";

/**
 * El equipo de la franquicia: quién le puede escribir al bot y quién puede entrar al panel.
 *
 * Solo lo ven los dueños. Agregar a alguien es darle de alta su WhatsApp: desde ese momento el bot le contesta y
 * puede registrar sus ventas. El correo y la contraseña son opcionales y solo sirven para entrar al panel; la
 * mayoría del staff solo usa el bot. Desactivar cierra las dos puertas (WhatsApp y panel) y se puede deshacer.
 *
 * El número se guarda con clave de país; si se escribe de diez dígitos se toma como celular mexicano. Un número
 * que ya pertenece a otra persona, de esta franquicia o de otra, se rechaza: el bot ignora un número que
 * coincide con dos personas.
 */

import { useState } from "react";
import { agregarPersona, cambiarPersona, getEquipo, type Persona } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, Fondo, Vacio } from "@/components/tremor/shell";
import { Button } from "@/components/tremor/Button";
import { Input } from "@/components/tremor/Input";
import { Badge } from "@/components/tremor/Badge";
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRoot, TableRow } from "@/components/tremor/Table";

const VACIO = { nombre: "", whatsapp: "", email: "", password: "" };

export default function EquipoPage() {
  const { es_dueno: esDueno } = useSesion();
  const { datos: equipo, cargando, recargar } = useDatos<Persona[]>(getEquipo, []);
  const [formulario, setFormulario] = useState(VACIO);
  const [abierto, setAbierto] = useState(false);
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);

  async function agregar(evento: React.FormEvent) {
    evento.preventDefault();
    setError("");
    setGuardando(true);
    const cuerpo: Record<string, string> = { nombre: formulario.nombre, whatsapp: formulario.whatsapp };
    if (formulario.email) cuerpo.email = formulario.email;
    if (formulario.password) cuerpo.password = formulario.password;
    const respuesta = await agregarPersona(cuerpo);
    setGuardando(false);
    if (!respuesta.ok) {
      setError(respuesta.error);
      return;
    }
    setFormulario(VACIO);
    setAbierto(false);
    recargar();
  }

  async function alternar(persona: Persona) {
    setError("");
    const respuesta = await cambiarPersona(persona.id, { activo: !persona.activo });
    if (!respuesta.ok) setError(respuesta.error);
    recargar();
  }

  if (!cargando && !esDueno) {
    return (
      <PageTransition>
        <Fondo>
          <Encabezado titulo="Equipo" detalle="Solo los dueños de la franquicia pueden ver esta página." />
        </Fondo>
      </PageTransition>
    );
  }

  return (
    <PageTransition>
      <Fondo>
        <Encabezado titulo="Equipo" detalle={cargando ? "Cargando…" : `${equipo.filter((p) => p.activo).length} activos`} />
        <div className="mt-6 space-y-6 lg:mt-10">
          <div className="flex justify-end">
            <Button onClick={() => setAbierto(!abierto)}>{abierto ? "Cancelar" : "Agregar a alguien"}</Button>
          </div>

          {abierto && (
            <form onSubmit={agregar} className="grid grid-cols-1 gap-4 rounded-lg border border-gray-200 p-4 sm:grid-cols-2 dark:border-gray-800">
              <label className="text-sm">
                Nombre completo
                <Input value={formulario.nombre} onChange={(e) => setFormulario({ ...formulario, nombre: e.target.value })} required />
              </label>
              <label className="text-sm">
                WhatsApp (con clave de país)
                <Input
                  value={formulario.whatsapp}
                  onChange={(e) => setFormulario({ ...formulario, whatsapp: e.target.value })}
                  placeholder="+52 55 1234 5678"
                  required
                />
              </label>
              <label className="text-sm">
                Correo para entrar al panel (opcional)
                <Input type="email" value={formulario.email} onChange={(e) => setFormulario({ ...formulario, email: e.target.value })} />
              </label>
              <label className="text-sm">
                Contraseña del panel (opcional, mínimo 8)
                <Input
                  type="password"
                  autoComplete="new-password"
                  value={formulario.password}
                  onChange={(e) => setFormulario({ ...formulario, password: e.target.value })}
                />
              </label>
              <div className="sm:col-span-2">
                <Button type="submit" disabled={guardando}>
                  {guardando ? "Guardando…" : "Guardar"}
                </Button>
              </div>
            </form>
          )}

          {error && (
            <p role="alert" className="text-sm text-red-600">
              {error}
            </p>
          )}

          {!cargando && equipo.length === 0 ? (
            <Vacio texto="Todavía no hay nadie en el equipo." />
          ) : (
            <TableRoot>
              <Table>
                <caption className="sr-only">Personas de la franquicia</caption>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>Nombre</TableHeaderCell>
                    <TableHeaderCell>WhatsApp</TableHeaderCell>
                    <TableHeaderCell className="hidden md:table-cell">Panel</TableHeaderCell>
                    <TableHeaderCell>Estado</TableHeaderCell>
                    <TableHeaderCell className="text-right">Acción</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {equipo.map((p) => (
                    <TableRow key={p.id}>
                      <TableCell>
                        {p.nombre} {p.es_dueno && <Badge variant="neutral">Dueño</Badge>}
                      </TableCell>
                      <TableCell>{p.whatsapp || "—"}</TableCell>
                      <TableCell className="hidden md:table-cell">{p.acceso_panel ? p.email : "Solo bot"}</TableCell>
                      <TableCell>{p.activo ? <Badge variant="success">Activo</Badge> : <Badge variant="neutral">Desactivado</Badge>}</TableCell>
                      <TableCell className="text-right">
                        {!p.es_dueno && (
                          <Button variant="secondary" onClick={() => alternar(p)}>
                            {p.activo ? "Desactivar" : "Reactivar"}
                          </Button>
                        )}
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
