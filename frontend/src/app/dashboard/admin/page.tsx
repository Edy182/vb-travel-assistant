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
import { agregarPersona, crearFranquicia, getFranquicias, restablecerDueno, verComo, type Franquicia } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { PageTransition } from "@/components/page-transition";
import { CRISTAL, Encabezado, Fondo, Vacio } from "@/components/tremor/shell";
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

  // Restablecer la contraseña de un dueño: la vía de recuperación cuando perdió la suya.
  const [conClave, setConClave] = useState<Franquicia | null>(null);
  const [duenoElegido, setDuenoElegido] = useState<number | null>(null);
  const [claveNueva, setClaveNueva] = useState({ email: "", password: "" });

  function abrirClave(franquicia: Franquicia) {
    setError("");
    setConPersona(null);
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
        <div className={`mt-6 space-y-6 lg:mt-10 ${CRISTAL}`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Link href="/dashboard/monitor" className="text-sm text-gray-700 underline hover:text-gray-900 dark:text-gray-300 dark:hover:text-white">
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
                        className="mt-1 w-full rounded-md border border-gray-300 bg-white/70 px-3 py-2 text-sm dark:border-white/20 dark:bg-white/10"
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
            <p role="alert" className="text-sm text-red-600 dark:text-red-400">
              {error}
            </p>
          )}

          {!cargando && franquicias.length === 0 ? (
            <Vacio texto="Todavía no hay franquicias." />
          ) : (
            <TableRoot>
              <Table className="tabla-tarjetas">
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
                      <TableCell data-label="Identificador" className="hidden md:table-cell">{f.slug}</TableCell>
                      <TableCell data-label="Dueños" className="hidden md:table-cell">
                        {f.lista_duenos.length === 0
                          ? "—"
                          : f.lista_duenos.map((d) => `${d.nombre}${d.acceso_panel ? "" : " · sin acceso al panel"}`).join(", ")}
                      </TableCell>
                      <TableCell data-label="Personas" className="text-right">{f.personas}</TableCell>
                      <TableCell data-label="Tablero" className="text-right">
                        <div className="flex flex-wrap justify-end gap-2">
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
          )}
        </div>
      </Fondo>
    </PageTransition>
  );
}
