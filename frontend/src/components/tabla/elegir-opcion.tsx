"use client";

/**
 * «Elegir esta opción»: la cotización pasa a venta y las demás opciones abiertas del viaje se cierran solas como «Eligió otra opción» (Edgar, 2026-10-21).
 *
 * Solo la ven los dueños, como Editar y Marcar como perdida. Es la misma escritura que cuando le dices al bot que el cliente aceptó
 * (`registration.convert_and_close_options`): se pide lo que una venta todavía no tiene (la fecha límite de pago; el precio, la comisión y el proveedor
 * vienen de la cotización y se pueden corregir) y, como en el bot, el formulario ES la confirmación. La versión vista viaja de vuelta: si la cotización
 * cambió mientras tanto, no se escribe nada.
 *
 * Los precios de un proveedor pueden cambiar en cualquier momento (Gisela): si la cotización tiene un día o más, lo dice antes de confirmar.
 */

import { useEffect, useState } from "react";
import { elegirOpcion, getEdicionVenta, getProveedores } from "@/lib/api";
import { Button } from "@/components/tremor/Button";
import { DrawerBody, DrawerFooter } from "@/components/tremor/Drawer";
import type { Viaje } from "@/components/tabla/columnas-viajes";

const FORMULARIO = "elegir-opcion";
const CAMPO = "mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-800 dark:bg-gray-950";
const hoy = () => new Date().toISOString().slice(0, 10);

/** Los días que tiene la cotización (la fecha en que se hizo contra hoy); null si no se sabe. */
export function diasDeAntiguedad(fechaCotizacion: string | null | undefined): number | null {
  if (!fechaCotizacion) return null;
  const dia = new Date(`${fechaCotizacion.slice(0, 10)}T00:00:00`);
  if (Number.isNaN(dia.getTime())) return null;
  const hoyInicio = new Date(`${hoy()}T00:00:00`);
  return Math.max(Math.round((hoyInicio.getTime() - dia.getTime()) / 86_400_000), 0);
}

export function ElegirOpcion({ viaje, otrasAbiertas, onHecha, onCancelar }: { viaje: Viaje; otrasAbiertas: number; onHecha: () => void; onCancelar: () => void }) {
  const [version, setVersion] = useState<number | null>(null);
  const [valores, setValores] = useState({
    price: viaje.precio_venta != null ? String(viaje.precio_venta) : "",
    commission: viaje.comision != null ? String(viaje.comision) : "",
    supplier: viaje.proveedor || "",
    payment_due_date: "",
    operation_date: hoy(),
  });
  const [proveedores, setProveedores] = useState<string[]>([]);
  const [errores, setErrores] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);
  const [pagada, setPagada] = useState(false);   // «ya está pagada»: la venta nace con su abono completo y no pide fecha límite
  const dias = diasDeAntiguedad(viaje.fecha_cierre);

  useEffect(() => {
    let vivo = true;
    getEdicionVenta(viaje.id)
      .then((o) => vivo && setVersion(o.version))
      .catch(() => vivo && setError("No se pudo abrir. Intenta de nuevo."));
    getProveedores()
      .then((p: { nombre: string }[]) => vivo && setProveedores(p.map((x) => x.nombre)))
      .catch(() => {});
    return () => {
      vivo = false;
    };
  }, [viaje.id]);

  function poner(clave: keyof typeof valores, valor: string) {
    setValores((v) => ({ ...v, [clave]: valor }));
    if (errores[clave]) setErrores((e) => ({ ...e, [clave]: "" }));
  }

  async function guardar(evento: React.FormEvent) {
    evento.preventDefault();
    if (version === null) return;
    setError("");
    setGuardando(true);
    try {
      const cuerpo: Record<string, unknown> = { version, currency: viaje.moneda || "MXN" };
      for (const [clave, valor] of Object.entries(valores)) if (valor.trim() !== "") cuerpo[clave] = valor.trim();
      if (pagada) {
        cuerpo.pagada = true;
        delete cuerpo.payment_due_date;
      }
      const respuesta = await elegirOpcion(viaje.id, cuerpo);
      if (respuesta.ok) {
        onHecha();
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
        <form id={FORMULARIO} onSubmit={guardar} className="space-y-4">
          <p className="text-sm text-gray-500">
            La cotización de {viaje.cliente_nombre} a {viaje.destino} pasa a venta.
            {otrasAbiertas === 1 ? " La otra opción abierta de este viaje se cierra sola como «Eligió otra opción»." : otrasAbiertas > 1 ? ` Las otras ${otrasAbiertas} opciones abiertas de este viaje se cierran solas como «Eligió otra opción».` : ""}
          </p>
          {dias !== null && dias >= 1 ? (
            <p role="status" className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
              Cotizada hace {dias} {dias === 1 ? "día" : "días"}: confirma con el proveedor que el precio sigue igual.
            </p>
          ) : null}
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
          <label className="block text-sm">
            Proveedor *
            <input className={CAMPO} list="proveedores-elegir" value={valores.supplier} onChange={(e) => poner("supplier", e.target.value)} required />
            <datalist id="proveedores-elegir">
              {proveedores.map((p) => (
                <option key={p} value={p} />
              ))}
            </datalist>
            {errores.supplier ? <span className="mt-1 block text-xs text-red-600">{errores.supplier}</span> : null}
          </label>
          <label className="flex min-h-11 items-center gap-2 text-sm">
            <input type="checkbox" checked={pagada} onChange={(e) => setPagada(e.target.checked)} />
            Ya está pagada (se apunta el abono del total)
          </label>
          {pagada ? null : (
            <label className="block text-sm">
              Fecha límite de pago *
              <input type="date" className={CAMPO} value={valores.payment_due_date} onChange={(e) => poner("payment_due_date", e.target.value)} required />
              {errores.payment_due_date ? <span className="mt-1 block text-xs text-red-600">{errores.payment_due_date}</span> : null}
            </label>
          )}
          <label className="block text-sm">
            Fecha de la venta
            <input type="date" className={CAMPO} value={valores.operation_date} onChange={(e) => poner("operation_date", e.target.value)} />
            {errores.operation_date ? <span className="mt-1 block text-xs text-red-600">{errores.operation_date}</span> : null}
          </label>
          {error ? (
            <p role="alert" className="text-sm text-red-600">
              {error}
            </p>
          ) : null}
        </form>
      </DrawerBody>
      <DrawerFooter>
        <Button type="submit" form={FORMULARIO} disabled={guardando || version === null} className="w-full">
          {guardando ? "Guardando…" : "Elegir esta opción"}
        </Button>
        <Button type="button" variant="secondary" onClick={onCancelar} className="w-full">
          Volver
        </Button>
      </DrawerFooter>
    </>
  );
}
