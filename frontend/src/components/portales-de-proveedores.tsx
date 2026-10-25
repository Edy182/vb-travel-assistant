"use client";

/**
 * Los portales de los proveedores (2026-10-25, Edgar): un botón por cada página que el equipo abre todos los días (HotelDO, Travel Inn, Xiinbal, Euromundo, Expedia TAAP...), arriba del directorio de proveedores.
 *
 * Cada franquicia guarda los suyos: las direcciones son de la agencia (la de HotelDO lleva el código de la agencia). Todos los ven; solo un dueño agrega, cambia o quita (el servidor lo exige aunque aquí
 * se oculte). Quien mira otra franquicia como administrador solo mira. Se abren en una pestaña nueva con `noopener noreferrer`; el servidor ya refusó cualquier dirección que no sea http o https.
 */

import { useState } from "react";
import { RiAddLine, RiCloseLine, RiDeleteBinLine, RiEditLine, RiExternalLinkLine } from "@remixicon/react";
import { borrarPortal, cambiarPortal, crearPortal, getPortales, type Portal } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { Button } from "@/components/tremor/Button";
import { Input } from "@/components/tremor/Input";
import { AvisoError } from "@/components/inicio";

type Formulario = { id: number | null; nombre: string; url: string };
const VACIO: Formulario = { id: null, nombre: "", url: "" };

export function PortalesDeProveedores() {
  const { datos: portales, cargando, error, recargar } = useDatos<Portal[]>(getPortales, []);
  const { restringido, ver_como: verComo } = useSesion();
  const puedeEditar = !restringido && !verComo;
  const [editando, setEditando] = useState(false);
  const [formulario, setFormulario] = useState<Formulario>(VACIO);
  const [quitando, setQuitando] = useState<number | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);

  if (cargando) return null;
  if (error) return <AvisoError fallos={["los portales"]} alReintentar={recargar} />;
  if (portales.length === 0 && !puedeEditar) return null;   // sin nada que mostrar, quien no puede agregar no ve una sección vacía

  const modoEdicion = puedeEditar && (editando || portales.length === 0);

  async function guardar(e: React.FormEvent) {
    e.preventDefault();
    setOcupado(true);
    setAviso(null);
    const r = formulario.id === null ? await crearPortal(formulario.nombre, formulario.url) : await cambiarPortal(formulario.id, { nombre: formulario.nombre, url: formulario.url });
    setOcupado(false);
    if (!r.ok) {
      setAviso(r.error);
      return;
    }
    setFormulario(VACIO);
    recargar();
  }

  async function quitar(id: number) {
    setOcupado(true);
    setAviso(null);
    const r = await borrarPortal(id);
    setOcupado(false);
    setQuitando(null);
    if (!r.ok) {
      setAviso(r.error);
      return;
    }
    if (formulario.id === id) setFormulario(VACIO);
    recargar();
  }

  return (
    <section aria-label="Portales de proveedores" className="mb-6 space-y-3">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-semibold text-slate-900">Portales</h2>
        {puedeEditar && portales.length > 0 ? (
          <Button variant="secondary" onClick={() => { setEditando((v) => !v); setFormulario(VACIO); setQuitando(null); setAviso(null); }} className="max-md:min-h-11">
            {editando ? "Listo" : "Editar portales"}
          </Button>
        ) : null}
      </div>

      {portales.length > 0 ? (
        <ul className="flex flex-wrap gap-2">
          {portales.map((p) => (
            <li key={p.id}>
              {modoEdicion ? (
                <span className="inline-flex min-h-11 items-center gap-1 rounded-lg border border-gray-300 bg-white pl-3 text-sm font-medium text-slate-900 shadow-sm">
                  {p.nombre}
                  {quitando === p.id ? (
                    <>
                      <span className="ml-2 text-slate-500">¿Quitar?</span>
                      <button type="button" onClick={() => quitar(p.id)} disabled={ocupado} className="min-h-11 px-2.5 font-semibold text-rose-700 disabled:opacity-50">Sí</button>
                      <button type="button" onClick={() => setQuitando(null)} className="min-h-11 pr-3 pl-1 text-slate-600">No</button>
                    </>
                  ) : (
                    <>
                      <button type="button" aria-label={`Cambiar ${p.nombre}`} onClick={() => { setFormulario({ id: p.id, nombre: p.nombre, url: p.url }); setAviso(null); }} className="flex size-11 items-center justify-center text-slate-500 hover:text-slate-900">
                        <RiEditLine className="size-4" aria-hidden />
                      </button>
                      <button type="button" aria-label={`Quitar ${p.nombre}`} onClick={() => setQuitando(p.id)} className="flex size-11 items-center justify-center text-slate-500 hover:text-rose-700">
                        <RiDeleteBinLine className="size-4" aria-hidden />
                      </button>
                    </>
                  )}
                </span>
              ) : (
                <a href={p.url} target="_blank" rel="noopener noreferrer" className="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-3 text-sm font-medium text-slate-900 shadow-sm transition hover:bg-gray-50">
                  {p.nombre}
                  <RiExternalLinkLine className="size-4 text-slate-400" aria-hidden />
                </a>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-slate-500">Agrega los portales que usa tu equipo (HotelDO, Travel Inn…) para abrirlos desde aquí.</p>
      )}

      {modoEdicion ? (
        <form onSubmit={guardar} className="flex flex-col gap-2 sm:flex-row sm:items-start">
          <Input value={formulario.nombre} onChange={(e) => setFormulario({ ...formulario, nombre: e.target.value })} placeholder="Nombre (HotelDO)" aria-label="Nombre del portal" maxLength={60} required className="sm:max-w-[14rem]" />
          <Input value={formulario.url} onChange={(e) => setFormulario({ ...formulario, url: e.target.value })} placeholder="Enlace (https://…)" aria-label="Enlace del portal" inputMode="url" maxLength={500} required className="sm:max-w-md" />
          <div className="flex gap-2">
            <Button type="submit" disabled={ocupado} className="max-md:min-h-11">
              {formulario.id === null ? <><RiAddLine className="mr-1 size-4" aria-hidden />Agregar</> : "Guardar"}
            </Button>
            {formulario.id !== null ? (
              <Button type="button" variant="secondary" onClick={() => { setFormulario(VACIO); setAviso(null); }} className="max-md:min-h-11">
                <RiCloseLine className="mr-1 size-4" aria-hidden />Cancelar
              </Button>
            ) : null}
          </div>
        </form>
      ) : null}
      {aviso ? <p role="alert" className="text-sm text-rose-700">{aviso}</p> : null}
    </section>
  );
}
