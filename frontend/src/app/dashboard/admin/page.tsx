"use client";

/**
 * Administración de la plataforma: las franquicias y el monitor del Staff Bot.
 *
 * Solo para quien administra la plataforma. Una franquicia es un contenedor de datos: NO tiene correo ni
 * contraseña propios. Todo acceso es de una persona. Al crear una franquicia se crea a su dueño, con su
 * usuario (correo electrónico), su contraseña inicial y su WhatsApp, y queda listo para
 * escribirle al bot. Cada socio que no quiere ver las ventas de otro es una franquicia aparte, con el
 * mismo nombre si hace falta (lo único que no se repite es el identificador).
 *
 * Por ahora aquí, y solo aquí, se agregan las demás personas de una franquicia (staff o dueños): el dueño de una
 * franquicia no agrega gente ni hace dueños desde su panel.
 */

import Link from "next/link";
import { useState } from "react";
import {
  activarPersona,
  agregarNumero,
  agregarPersona,
  crearFranquicia,
  getFranquicias,
  getPersonasDeFranquicia,
  quitarNumero,
  restablecerDueno,
  verComo,
  type Franquicia,
  type NumeroPersona,
  type PersonaDeFranquicia,
} from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, Fondo, Vacio } from "@/components/tremor/shell";
import { Button } from "@/components/tremor/Button";
import { Input } from "@/components/tremor/Input";
import { SugerirContrasena } from "@/components/sugerir-contrasena";
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRoot, TableRow } from "@/components/tremor/Table";

const VACIO = { franquicia: "", slug: "", dueno: "", whatsapp: "", email: "", password: "" };
const PERSONA_VACIA = { nombre: "", whatsapp: "", email: "", password: "", es_dueno: false };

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

  // Agregar a una persona (staff o dueño) a una franquicia: por ahora solo el administrador lo hace.
  const [conPersona, setConPersona] = useState<Franquicia | null>(null);
  const [personaNueva, setPersonaNueva] = useState(PERSONA_VACIA);

  function abrirPersona(franquicia: Franquicia) {
    setError("");
    setConClave(null);
    setConPersonas(null);
    setConPersona(franquicia);
    setPersonaNueva(PERSONA_VACIA);
  }

  async function guardarPersona(evento: React.FormEvent) {
    evento.preventDefault();
    if (!conPersona) return;
    setError("");
    setGuardando(true);
    const cuerpo: Record<string, unknown> = { nombre: personaNueva.nombre, whatsapp: personaNueva.whatsapp, es_dueno: personaNueva.es_dueno };
    if (personaNueva.email) cuerpo.email = personaNueva.email;
    if (personaNueva.password) cuerpo.password = personaNueva.password;
    const respuesta = await agregarPersona(conPersona.id, cuerpo);
    setGuardando(false);
    if (!respuesta.ok) {
      setError(respuesta.error);
      return;
    }
    setConPersona(null);
    setPersonaNueva(PERSONA_VACIA);
    recargar();
  }

  // Las personas de una franquicia y todos sus números: agregar o quitar un número, desactivar o reactivar a alguien.
  const [conPersonas, setConPersonas] = useState<Franquicia | null>(null);
  const [personas, setPersonas] = useState<PersonaDeFranquicia[]>([]);
  const [numeroNuevo, setNumeroNuevo] = useState<Record<number, string>>({});

  async function cargarPersonas(franquicia: Franquicia) {
    try {
      setPersonas(await getPersonasDeFranquicia(franquicia.id));
    } catch {
      setError("No se pudieron cargar las personas de esa franquicia.");
    }
  }

  async function abrirPersonas(franquicia: Franquicia) {
    setError("");
    setConPersona(null);
    setConClave(null);
    setConPersonas(franquicia);
    setNumeroNuevo({});
    await cargarPersonas(franquicia);
  }

  async function agregarOtroNumero(persona: PersonaDeFranquicia) {
    if (!conPersonas) return;
    setError("");
    const respuesta = await agregarNumero(conPersonas.id, persona.id, numeroNuevo[persona.id] ?? "");
    if (!respuesta.ok) {
      setError(respuesta.error);
      return;
    }
    setNumeroNuevo({ ...numeroNuevo, [persona.id]: "" });
    await cargarPersonas(conPersonas);
  }

  async function quitar(persona: PersonaDeFranquicia, numero: NumeroPersona) {
    if (!conPersonas) return;
    if (!window.confirm(`¿Quitar ${numero.whatsapp} de ${persona.nombre}? El bot dejará de contestarle a ese número.`)) return;
    setError("");
    const respuesta = await quitarNumero(conPersonas.id, persona.id, numero.id ?? "principal");
    if (!respuesta.ok) {
      setError(respuesta.error);
      return;
    }
    await cargarPersonas(conPersonas);
  }

  async function cambiarActivo(persona: PersonaDeFranquicia) {
    if (!conPersonas) return;
    if (persona.activo && !window.confirm(`¿Desactivar a ${persona.nombre}? Ni el bot ni el panel le responderán hasta que la reactives.`)) return;
    setError("");
    const respuesta = await activarPersona(conPersonas.id, persona.id, !persona.activo);
    if (!respuesta.ok) {
      setError(respuesta.error);
      return;
    }
    await cargarPersonas(conPersonas);
    recargar();
  }

  // Restablecer la contraseña de un dueño: la vía de recuperación cuando perdió la suya.
  const [conClave, setConClave] = useState<Franquicia | null>(null);
  const [duenoElegido, setDuenoElegido] = useState<number | null>(null);
  const [claveNueva, setClaveNueva] = useState({ email: "", password: "" });

  function abrirClave(franquicia: Franquicia) {
    setError("");
    setConPersona(null);
    setConPersonas(null);
    setConClave(franquicia);
    setDuenoElegido(franquicia.lista_duenos[0]?.id ?? null);
    setClaveNueva({ email: franquicia.lista_duenos[0]?.email ?? "", password: "" });
  }

  // El usuario se ve siempre, ya llenado con el que tiene guardado (puede venir de antes): se puede corregir.
  function elegirDueno(id: number) {
    setDuenoElegido(id);
    setClaveNueva({ email: conClave?.lista_duenos.find((d) => d.id === id)?.email ?? "", password: "" });
  }

  async function guardarClave(evento: React.FormEvent) {
    evento.preventDefault();
    if (!conClave || duenoElegido === null) return;
    setError("");
    const respuesta = await restablecerDueno(conClave.id, duenoElegido, claveNueva.password, claveNueva.email);
    if (!respuesta.ok) {
      setError(respuesta.error);
      return;
    }
    setConClave(null);
    recargar();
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
              {campo("slug", "Identificador", { placeholder: "polaris-sur" })}
              {campo("dueno", "Nombre del dueño", { required: "true" })}
              {campo("whatsapp", "WhatsApp del dueño", { placeholder: "+52 55 1234 5678", required: "true" })}
              {campo("email", "Usuario (correo electrónico)", { type: "email", required: "true" })}
              {campo("password", "Contraseña inicial", { type: "password", autoComplete: "new-password", required: "true" })}
              <SugerirContrasena onSugerida={(frase) => setFormulario({ ...formulario, password: frase })} />
              <p className="text-sm text-gray-500 sm:col-span-2">
                El identificador es opcional y no puede repetirse. El usuario debe tener formato de correo electrónico. La contraseña tiene un mínimo de 8 caracteres y el
                dueño puede cambiarla en «Mi contraseña».
              </p>
              <div className="sm:col-span-2">
                <Button type="submit" disabled={guardando}>
                  {guardando ? "Creando…" : "Crear franquicia"}
                </Button>
              </div>
            </form>
          )}

          {conPersona && (
            <form onSubmit={guardarPersona} className="grid grid-cols-1 gap-4 rounded-lg border border-gray-200 p-4 sm:grid-cols-2 dark:border-gray-800">
              <p className="text-sm sm:col-span-2">
                Agregar a una persona a <strong>{conPersona.nombre}</strong>. Desde que se guarda, el bot le contesta a ese WhatsApp.
              </p>
              <label className="text-sm">
                Nombre completo
                <Input value={personaNueva.nombre} onChange={(e) => setPersonaNueva({ ...personaNueva, nombre: e.target.value })} required />
              </label>
              <label className="text-sm">
                WhatsApp
                <Input
                  value={personaNueva.whatsapp}
                  onChange={(e) => setPersonaNueva({ ...personaNueva, whatsapp: e.target.value })}
                  placeholder="+52 55 1234 5678"
                  required
                />
              </label>
              <label className="text-sm">
                Usuario (correo electrónico, opcional)
                <Input type="email" value={personaNueva.email} onChange={(e) => setPersonaNueva({ ...personaNueva, email: e.target.value })} />
              </label>
              <label className="text-sm">
                Contraseña (opcional)
                <Input
                  type="password"
                  autoComplete="new-password"
                  value={personaNueva.password}
                  onChange={(e) => setPersonaNueva({ ...personaNueva, password: e.target.value })}
                />
              </label>
              <SugerirContrasena onSugerida={(frase) => setPersonaNueva({ ...personaNueva, password: frase })} />
              <p className="text-sm text-gray-500 sm:col-span-2">
                El WhatsApp se escribe con clave de país. Con usuario y contraseña (mínimo 8 caracteres), la persona también puede entrar al panel.
              </p>
              <label className="flex items-start gap-2 text-sm sm:col-span-2">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={personaNueva.es_dueno}
                  onChange={(e) => setPersonaNueva({ ...personaNueva, es_dueno: e.target.checked })}
                />
                <span>
                  Dueño de la franquicia
                  <span className="block text-gray-500">
                    Accede a toda la información y administra el equipo. Sin esta opción, la persona es staff y solo ve sus propios viajes.
                  </span>
                </span>
              </label>
              <div className="flex gap-2 sm:col-span-2">
                <Button type="submit" disabled={guardando}>
                  {guardando ? "Guardando…" : "Guardar"}
                </Button>
                <Button type="button" variant="secondary" onClick={() => setConPersona(null)}>
                  Cancelar
                </Button>
              </div>
            </form>
          )}

          {conPersonas && (
            <div className="space-y-4 rounded-lg border border-gray-200 p-4 dark:border-gray-800">
              <div className="flex items-center justify-between gap-2">
                <p className="text-sm">
                  Personas de <strong>{conPersonas.nombre}</strong> <span className="text-gray-500">({conPersonas.slug})</span>
                </p>
                <Button type="button" variant="secondary" onClick={() => setConPersonas(null)}>
                  Cerrar
                </Button>
              </div>
              {personas.length === 0 ? (
                <p className="text-sm text-gray-500">Esta franquicia no tiene personas.</p>
              ) : (
                <ul className="divide-y divide-gray-100 dark:divide-gray-800">
                  {personas.map((p) => (
                    <li key={p.id} className="space-y-2 py-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-sm font-medium text-slate-900">
                          {p.nombre}
                          <span className="ml-2 font-normal text-gray-500">
                            {p.es_dueno ? "Dueño" : "Staff"}
                            {p.activo ? "" : " · desactivada"}
                          </span>
                        </span>
                        <Button variant="secondary" onClick={() => cambiarActivo(p)} className="max-md:min-h-11">
                          {p.activo ? "Desactivar" : "Reactivar"}
                        </Button>
                      </div>
                      <ul className="space-y-1">
                        {p.numeros.map((n) => (
                          <li key={n.id ?? "principal"} className="flex flex-wrap items-center gap-2 text-sm">
                            <span className="font-mono">{n.whatsapp}</span>
                            {n.principal ? <span className="text-xs text-gray-500">principal</span> : null}
                            {p.numeros.length > 1 ? (
                              <button type="button" onClick={() => quitar(p, n)} className="text-xs text-red-600 underline hover:text-red-800 max-md:inline-flex max-md:min-h-11 max-md:items-center max-md:px-2">
                                Quitar
                              </button>
                            ) : null}
                          </li>
                        ))}
                      </ul>
                      <form
                        onSubmit={(e) => {
                          e.preventDefault();
                          agregarOtroNumero(p);
                        }}
                        className="flex flex-wrap items-center gap-2"
                      >
                        <Input
                          value={numeroNuevo[p.id] ?? ""}
                          onChange={(e) => setNumeroNuevo({ ...numeroNuevo, [p.id]: e.target.value })}
                          placeholder="Otro WhatsApp: +52 55 1234 5678"
                          aria-label={`Otro WhatsApp de ${p.nombre}`}
                          className="max-w-xs"
                        />
                        <Button type="submit" variant="secondary" disabled={!(numeroNuevo[p.id] ?? "").trim()} className="max-md:min-h-11">
                          Agregar número
                        </Button>
                      </form>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {conClave && (
            <form onSubmit={guardarClave} className="grid grid-cols-1 gap-4 rounded-lg border border-gray-200 p-4 sm:grid-cols-2 dark:border-gray-800">
              <p className="text-sm sm:col-span-2">
                Restablecer la contraseña de un dueño de <strong>{conClave.nombre}</strong>. El dueño puede cambiarla después en «Mi contraseña».
              </p>
              {conClave.lista_duenos.length === 0 ? (
                <p className="text-sm text-red-600 sm:col-span-2">Esta franquicia no tiene dueños activos.</p>
              ) : (
                <>
                  {conClave.lista_duenos.length > 1 && (
                    <label className="text-sm">
                      ¿De quién?
                      <select
                        className="mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-800 dark:bg-gray-950"
                        value={duenoElegido ?? ""}
                        onChange={(e) => elegirDueno(Number(e.target.value))}
                      >
                        {conClave.lista_duenos.map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.nombre}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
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
                </>
              )}
              <div className="flex items-end gap-2 sm:col-span-2">
                {conClave.lista_duenos.length > 0 && <Button type="submit">Guardar contraseña</Button>}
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
            <>
              {/* En el celular: una tarjeta por franquicia, con sus cuatro acciones a un toque. */}
              <ul className="space-y-2.5 md:hidden">
                {franquicias.map((f) => (
                  <li key={f.id} className="rounded-xl border border-gray-200/70 bg-white p-3.5 shadow-sm">
                    <p className="text-sm font-medium text-slate-950">{f.nombre}</p>
                    <p className="mt-0.5 text-xs text-slate-500">
                      {f.slug} · {f.personas} {f.personas === 1 ? "persona" : "personas"}
                    </p>
                    <p className="text-xs text-slate-500">
                      {f.lista_duenos.length === 0 ? "Sin dueños" : f.lista_duenos.map((d) => `${d.nombre}${d.acceso_panel ? "" : " · sin acceso al panel"}`).join(", ")}
                    </p>
                    <div className="mt-2.5 grid grid-cols-2 gap-2">
                      <Button variant="secondary" onClick={() => abrirPersonas(f)} className="min-h-11">
                        Personas
                      </Button>
                      <Button variant="secondary" onClick={() => abrirPersona(f)} className="min-h-11">
                        Agregar persona
                      </Button>
                      <Button variant="secondary" onClick={() => abrirClave(f)} className="min-h-11">
                        Contraseña
                      </Button>
                      <Button variant="secondary" onClick={() => ver(f)} className="min-h-11">
                        Ver como
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            <TableRoot className="max-md:hidden">
              <Table>
                <caption className="sr-only">Franquicias de la plataforma</caption>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>Franquicia</TableHeaderCell>
                    <TableHeaderCell className="hidden md:table-cell">Identificador</TableHeaderCell>
                    <TableHeaderCell className="hidden md:table-cell">Dueños</TableHeaderCell>
                    <TableHeaderCell className="text-right">Personas</TableHeaderCell>
                    <TableHeaderCell className="text-right">Tablero</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {franquicias.map((f) => (
                    <TableRow key={f.id}>
                      <TableCell>{f.nombre}</TableCell>
                      <TableCell className="hidden md:table-cell">{f.slug}</TableCell>
                      <TableCell className="hidden md:table-cell">
                        {f.lista_duenos.length === 0
                          ? "—"
                          : f.lista_duenos.map((d) => `${d.nombre}${d.acceso_panel ? "" : " · sin acceso al panel"}`).join(", ")}
                      </TableCell>
                      <TableCell className="text-right">{f.personas}</TableCell>
                      <TableCell className="text-right">
                        <div className="flex flex-wrap justify-end gap-2">
                          <Button variant="secondary" onClick={() => abrirPersonas(f)}>
                            Personas
                          </Button>
                          <Button variant="secondary" onClick={() => abrirPersona(f)}>
                            Agregar persona
                          </Button>
                          <Button variant="secondary" onClick={() => abrirClave(f)}>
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
            </>
          )}
        </div>
      </Fondo>
    </PageTransition>
  );
}
