"use client";

/**
 * El equipo de la franquicia: quién le puede escribir al bot y quién puede entrar al panel.
 *
 * Solo lo ven los dueños. Desactivar cierra las dos puertas (WhatsApp y panel) y restablecer la contraseña le da
 * una inicial a esa persona, que la cambia en «Mi contraseña».
 *
 * Por ahora el dueño de una franquicia NO agrega personas, ni reactiva a quien se desactivó, ni hace o quita
 * dueños: lo hace el administrador de la plataforma desde Administración. Agregar a alguien es darle de alta
 * su WhatsApp, y el bot le contesta desde ese momento. Por eso estas acciones solo se muestran al administrador.
 */

import { useState } from "react";
import { cambiarPersona, getEquipo, type Persona } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, Fondo, Vacio } from "@/components/tremor/shell";
import { Button } from "@/components/tremor/Button";
import { Input } from "@/components/tremor/Input";
import { SugerirContrasena } from "@/components/sugerir-contrasena";
import { Badge } from "@/components/tremor/Badge";
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRoot, TableRow } from "@/components/tremor/Table";

export default function EquipoPage() {
  const { es_dueno: esDueno, is_admin: esAdmin, ver_como: verComo } = useSesion();
  const { datos: equipo, cargando, recargar } = useDatos<Persona[]>(getEquipo, []);
  const [error, setError] = useState("");

  async function alternar(persona: Persona) {
    setError("");
    const respuesta = await cambiarPersona(persona.id, { activo: !persona.activo });
    if (!respuesta.ok) setError(respuesta.error);
    recargar();
  }

  // Restablecer la contraseña de alguien: el dueño le pone una inicial y esa persona la cambia en «Mi contraseña».
  const [conClave, setConClave] = useState<Persona | null>(null);
  const [claveNueva, setClaveNueva] = useState({ email: "", password: "" });

  // El usuario se ve siempre, ya llenado con el que tiene guardado (puede venir de antes): se puede corregir.
  function abrirClave(persona: Persona) {
    setError("");
    setConClave(persona);
    setClaveNueva({ email: persona.email, password: "" });
  }

  async function guardarClave(evento: React.FormEvent) {
    evento.preventDefault();
    if (!conClave) return;
    setError("");
    const cuerpo: Record<string, unknown> = { password: claveNueva.password };
    if (claveNueva.email !== conClave.email) cuerpo.email = claveNueva.email;
    const respuesta = await cambiarPersona(conClave.id, cuerpo);
    if (!respuesta.ok) {
      setError(respuesta.error);
      return;
    }
    setConClave(null);
    setClaveNueva({ email: "", password: "" });
    recargar();
  }

  // Lo que cada persona puede ver, además de lo suyo. Cada interruptor se guarda al tocarlo; el servidor lo aplica en la siguiente pregunta de esa persona (no hay nada que esperar).
  async function cambiarPermiso(persona: Persona, clave: keyof Persona["permisos"], valor: boolean) {
    setError("");
    const respuesta = await cambiarPersona(persona.id, { permisos: { [clave]: valor } });
    if (!respuesta.ok) setError(respuesta.error);
    recargar();
  }

  async function cambiarRol(persona: Persona) {
    setError("");
    const haceDueno = !persona.es_dueno;
    // Un dueño ve y edita todo y maneja al equipo: se pregunta antes de dar ese poder.
    if (haceDueno && !window.confirm(`¿Hacer dueño a ${persona.nombre}? Podrá ver y editar toda la información de la franquicia y desactivar o restablecer la contraseña de su equipo.`)) return;
    const respuesta = await cambiarPersona(persona.id, { es_dueno: haceDueno });
    if (!respuesta.ok) setError(respuesta.error);
    recargar();
  }

  if (!cargando && !esDueno) {
    return (
      <PageTransition>
        <Fondo>
          <Encabezado eyebrow="Gestión" titulo="Equipo" detalle="Solo los dueños de la franquicia pueden ver esta página." />
        </Fondo>
      </PageTransition>
    );
  }

  return (
    <PageTransition>
      <Fondo>
        <Encabezado eyebrow="Gestión" titulo="Equipo" detalle={cargando ? "Cargando…" : `${equipo.filter((p) => p.activo).length} ${equipo.filter((p) => p.activo).length === 1 ? "activo" : "activos"}`} />
        <div className="space-y-5">
          <p className="rounded-lg border border-slate-200/80 bg-white p-4 text-xs leading-relaxed text-slate-600 shadow-sm">
            Sin ningún permiso marcado, cada persona ve solo lo que ella misma registró, en el panel y en el bot. Marca lo que quieras que vea de todos.
          </p>
          {!esAdmin && (
            <p className="rounded-lg border border-slate-200/80 bg-white p-4 text-xs leading-relaxed text-slate-600 shadow-sm">
              Para agregar a una persona, reactivarla o hacer dueño a alguien, solicítalo al administrador de la plataforma.
            </p>
          )}

          {conClave && (
            <form onSubmit={guardarClave} className="grid grid-cols-1 gap-4 rounded-lg border border-gray-200 p-4 sm:grid-cols-2 dark:border-gray-800">
              <p className="text-sm sm:col-span-2">
                Restablecer la contraseña de <strong>{conClave.nombre}</strong>. La persona puede cambiarla después en «Mi contraseña».
              </p>
              <label className="text-sm">
                Usuario (correo electrónico)
                <Input type="email" value={claveNueva.email} onChange={(e) => setClaveNueva({ ...claveNueva, email: e.target.value })} required />
              </label>
              <label className="text-sm">
                Contraseña nueva
                <Input
                  type="password"
                  autoComplete="new-password"
                  value={claveNueva.password}
                  onChange={(e) => setClaveNueva({ ...claveNueva, password: e.target.value })}
                  required
                />
              </label>
              <SugerirContrasena onSugerida={(frase) => setClaveNueva({ ...claveNueva, password: frase })} />
              <div className="flex gap-2 sm:col-span-2">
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
                    <TableHeaderCell>Puede ver</TableHeaderCell>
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
                      <TableCell className="hidden md:table-cell">{p.acceso_panel ? p.email : p.email ? `${p.email} · sin contraseña` : "Sin acceso"}</TableCell>
                      <TableCell>
                        {p.es_dueno ? (
                          <span className="text-sm text-gray-500">Todo</span>
                        ) : (
                          <div className={`flex flex-col gap-1 text-sm ${verComo ? "pointer-events-none opacity-60" : ""}`}>
                            {(
                              [
                                ["ver_todo", "Todos los viajes y clientes"],
                                ["ver_comisiones", "Comisiones de todos"],
                                ["ver_documentos_sensibles", "Pasaportes e INE de todos"],
                              ] as const
                            ).map(([clave, texto]) => (
                              <label key={clave} className="flex items-center gap-2 whitespace-nowrap">
                                <input
                                  type="checkbox"
                                  className="size-4 accent-cyan-600"
                                  checked={p.permisos[clave]}
                                  disabled={!p.activo}
                                  onChange={(e) => cambiarPermiso(p, clave, e.target.checked)}
                                />
                                {texto}
                              </label>
                            ))}
                          </div>
                        )}
                      </TableCell>
                      <TableCell>{p.activo ? <Badge variant="success">Activo</Badge> : <Badge variant="neutral">Desactivado</Badge>}</TableCell>
                      <TableCell className="text-right">
                        {/* «Ver como» es solo lectura: el administrador mira el equipo de otra franquicia y no tiene acciones aquí (el servidor las rechazaría). */}
                        <div className={`flex justify-end gap-2 ${verComo ? "hidden" : ""}`}>
                          {p.activo && (
                            <Button variant="secondary" onClick={() => abrirClave(p)}>
                              Contraseña
                            </Button>
                          )}
                          {esAdmin && p.activo && (
                            <Button variant="secondary" onClick={() => cambiarRol(p)}>
                              {p.es_dueno ? "Quitar dueño" : "Hacer dueño"}
                            </Button>
                          )}
                          {!p.es_dueno && (esAdmin || p.activo) && (
                            <Button variant="secondary" onClick={() => alternar(p)}>
                              {p.activo ? "Desactivar" : "Reactivar"}
                            </Button>
                          )}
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
