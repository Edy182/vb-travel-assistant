"use client";

/**
 * «+ Agregar opción»: otra cotización del mismo viaje (Edgar, 2026-10-21; así lo hacen TripLoft y Travefy con su «+» al final de las pestañas).
 *
 * Solo se pide lo que cambia entre una opción y otra: proveedor, hotel, precio y comisión. El cliente, el destino y las fechas son los del viaje y
 * los pone el servidor (`panel_create._option_of`), que escribe por la misma vía que el bot: la opción nace ligada al viaje y queda en el historial
 * como «otra opción». Si ya hay una exactamente igual en el viaje (mismo proveedor, precio y salida) avisa y deja registrarla de todos modos.
 */

import { useEffect, useState } from "react";
import { crearOperacion, getProveedores, type RepetidaEncontrada } from "@/lib/api";
import { Button } from "@/components/tremor/Button";
import { DrawerBody, DrawerFooter } from "@/components/tremor/Drawer";
import type { Viaje } from "@/components/tabla/columnas-viajes";

const FORMULARIO = "agregar-opcion";
const CAMPO = "mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-800 dark:bg-gray-950";

export function AgregarOpcion({ viaje, onHecha, onCancelar }: { viaje: Viaje; onHecha: () => void; onCancelar: () => void }) {
  const [valores, setValores] = useState({ supplier: "", hotel: "", price: "", commission: "" });
  const [errores, setErrores] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [repetida, setRepetida] = useState<RepetidaEncontrada | null>(null);
  const [proveedores, setProveedores] = useState<string[]>([]);
  const [guardando, setGuardando] = useState(false);

  useEffect(() => {
    getProveedores()
      .then((p: { nombre: string }[]) => setProveedores(p.map((x) => x.nombre)))
      .catch(() => setProveedores([]));
  }, []);

  function poner(clave: keyof typeof valores, valor: string) {
    setValores((v) => ({ ...v, [clave]: valor }));
    if (errores[clave]) setErrores((e) => ({ ...e, [clave]: "" }));
  }

  async function guardar(evento: React.FormEvent | null, confirmado = false) {
    evento?.preventDefault();
    setError("");
    setRepetida(null);
    setGuardando(true);
    try {
      const cuerpo: Record<string, unknown> = { tipo: "cotizacion", opcion_de: viaje.id, confirmado };
      for (const [clave, valor] of Object.entries(valores)) if (valor.trim() !== "") cuerpo[clave] = valor.trim();
      const respuesta = await crearOperacion(cuerpo);
      if (respuesta.ok) {
        onHecha();
        return;
      }
      if (respuesta.repetida) {
        setRepetida(respuesta.repetida);
        return;
      }
      setErrores(respuesta.errores ?? {});
      setError(respuesta.errores ? "Revisa los datos marcados." : respuesta.error);
    } catch {
      setError("No se pudo guardar. Intenta de nuevo.");
    } finally {
      setGuardando(false);
    }
  }

  return (
    <>
      <DrawerBody>
        <form id={FORMULARIO} onSubmit={(e) => guardar(e)} className="space-y-4">
          <p className="text-sm text-gray-500">
            Otra opción del viaje de {viaje.cliente_nombre} a {viaje.destino}. El cliente, el destino y las fechas son los del viaje; aquí solo va lo que cambia.
          </p>
          <label className="block text-sm">
            Proveedor
            <input className={CAMPO} list="proveedores-opcion" value={valores.supplier} onChange={(e) => poner("supplier", e.target.value)} />
            <datalist id="proveedores-opcion">
              {proveedores.map((p) => (
                <option key={p} value={p} />
              ))}
            </datalist>
            {errores.supplier ? <span className="mt-1 block text-xs text-red-600">{errores.supplier}</span> : null}
          </label>
          <label className="block text-sm">
            Hotel (opcional)
            <input className={CAMPO} value={valores.hotel} onChange={(e) => poner("hotel", e.target.value)} />
          </label>
          <label className="block text-sm">
            Precio total *
            <input className={CAMPO} inputMode="decimal" value={valores.price} onChange={(e) => poner("price", e.target.value)} required />
            {errores.price ? <span className="mt-1 block text-xs text-red-600">{errores.price}</span> : null}
          </label>
          <label className="block text-sm">
            Comisión *
            <input className={CAMPO} inputMode="decimal" value={valores.commission} onChange={(e) => poner("commission", e.target.value)} required />
            {errores.commission ? <span className="mt-1 block text-xs text-red-600">{errores.commission}</span> : null}
          </label>
          {repetida ? (
            <div role="alert" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
              Este viaje ya tiene una opción exactamente igual (mismo proveedor, precio y salida). Si es otra distinta, cámbiale algo; si no, puedes registrarla de todos modos.
              <button type="button" onClick={() => guardar(null, true)} disabled={guardando} className="mt-2 block font-medium underline">
                Registrarla de todos modos
              </button>
            </div>
          ) : null}
          {error ? (
            <p role="alert" className="text-sm text-red-600">
              {error}
            </p>
          ) : null}
        </form>
      </DrawerBody>
      <DrawerFooter>
        <Button type="submit" form={FORMULARIO} disabled={guardando} className="w-full">
          {guardando ? "Guardando…" : "Agregar opción"}
        </Button>
        <Button type="button" variant="secondary" onClick={onCancelar} className="w-full">
          Volver
        </Button>
      </DrawerFooter>
    </>
  );
}
