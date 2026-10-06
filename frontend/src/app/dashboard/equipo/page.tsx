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
import { SugerirContrasena } from "@/components/sugerir-contrasena";
import { Badge } from "@/components/tremor/Badge";
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRoot, TableRow } from "@/components/tremor/Table";

const VACIO = { nombre: "", whatsapp: "", email: "", password: "", es_dueno: false };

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
    const cuerpo: Record<string, unknown> = { nombre: formulario.nombre, whatsapp: formulario.whatsapp, es_dueno: formulario.es_dueno };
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

  async function cambiarRol(persona: Persona) {
    setError("");
    const haceDueno = !persona.es_dueno;
    // Un dueño ve y edita todo y maneja al equipo: se pregunta antes de dar ese poder.
    if (haceDueno && !window.confirm(`¿Hacer dueño a ${persona.nombre}? Podrá ver y editar todo y agregar o quitar gente.`)) return;
    const respuesta = await cambiarPersona(persona.id, { es_dueno: haceDueno });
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
                WhatsApp
                <Input
                  value={formulario.whatsapp}
                  onChange={(e) => setFormulario({ ...formulario, whatsapp: e.target.value })}
                  placeholder="+52 55 1234 5678"
                  required
                />
              </label>
              <label className="text-sm">
                Usuario (correo electrónico, opcional)
                <Input type="email" value={formulario.email} onChange={(e) => setFormulario({ ...formulario, email: e.target.value })} />
              </label>
              <label className="text-sm">
                Contraseña (opcional)
                <Input
                  type="password"
                  autoComplete="new-password"
                  value={formulario.password}
                  onChange={(e) => setFormulario({ ...formulario, password: e.target.value })}
                />
              </label>
              <SugerirContrasena onSugerida={(frase) => setFormulario({ ...formulario, password: frase })} />
              <p className="text-sm text-gray-500 sm:col-span-2">
                El WhatsApp se escribe con clave de país. Con usuario y contraseña (mínimo 8 caracteres), la persona también puede entrar al panel.
              </p>
              <label className="flex items-start gap-2 text-sm sm:col-span-2">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={formulario.es_dueno}
                  onChange={(e) => setFormulario({ ...formulario, es_dueno: e.target.checked })}
                />
                <span>
                  Dueño de la franquicia
                  <span className="block text-gray-500">
                    Accede a toda la información y administra el equipo. Sin esta opción, la persona es staff y solo ve sus propios viajes.
                  </span>
                </span>
              </label>
              <div className="sm:col-span-2">
                <Button type="submit" disabled={guardando}>
                  {guardando ? "Guardando…" : "Guardar"}
                </Button>
              </div>
            </form>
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
                      <TableCell>{p.activo ? <Badge variant="success">Activo</Badge> : <Badge variant="neutral">Desactivado</Badge>}</TableCell>
                      <TableCell className="text-right">
                        <div className="flex justify-end gap-2">
                          {p.activo && (
                            <Button variant="secondary" onClick={() => abrirClave(p)}>
                              Contraseña
                            </Button>
                          )}
                          {p.activo && (
                            <Button variant="secondary" onClick={() => cambiarRol(p)}>
                              {p.es_dueno ? "Quitar dueño" : "Hacer dueño"}
                            </Button>
                          )}
                          {!p.es_dueno && (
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
