"use client";

/**
 * Cerrar una operación abierta: una cotización queda «perdida» y una venta «cancelada», con el motivo de la lista.
 * Solo lo ven los dueños.
 *
 * Es la misma escritura que la del bot (`panel_edit.close` usa `cancel_operation`): el motivo sale de la misma lista de
 * nueve, se apagan los recordatorios y los seguimientos, los documentos se quedan y nada se borra. Se pide el motivo y
 * se confirma antes de escribir; una operación cerrada sale de lo vendido del mes, y se puede reactivar desde el cajón.
 */

import { useEffect, useState } from "react";
import { cerrarVenta, getEdicionVenta, type EdicionVenta } from "@/lib/api";
import { Button } from "@/components/tremor/Button";
import { DrawerBody, DrawerFooter } from "@/components/tremor/Drawer";

const FORMULARIO = "cerrar-viaje";
const CAMPO =
  "mt-1 w-full rounded-md border border-gray-300 bg-white/70 px-3 py-2 text-sm dark:border-white/20 dark:bg-white/10";

export function CerrarViaje({ ventaId, cliente, onCerrada, onCancelar }: { ventaId: number; cliente: string; onCerrada: () => void; onCancelar: () => void }) {
  const [operacion, setOperacion] = useState<EdicionVenta | null>(null);
  const [motivo, setMotivo] = useState("");
  const [detalle, setDetalle] = useState("");
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);

  useEffect(() => {
    let vivo = true;
    getEdicionVenta(ventaId)
      .then((o) => vivo && setOperacion(o))
      .catch(() => vivo && setError("No se pudo abrir. Intenta de nuevo."));
    return () => {
      vivo = false;
    };
  }, [ventaId]);

  const esVenta = operacion?.tipo === "sale";

  async function guardar(evento: React.FormEvent) {
    evento.preventDefault();
    if (!operacion) return;
    setError("");
    const que = esVenta ? `Cancelar la venta de ${cliente}` : `Marcar como perdida la cotización de ${cliente}`;
    if (!window.confirm(`${que}? Motivo: ${motivo}. Sale de lo vendido del mes y se puede reactivar después.`)) return;
    setGuardando(true);
    try {
      const respuesta = await cerrarVenta(ventaId, operacion.version, motivo, detalle);
      if (!respuesta.ok) {
        setError(respuesta.error);
        return;
      }
      onCerrada();
    } catch {
      setError("No se pudo guardar. Intenta de nuevo.");
    } finally {
      setGuardando(false);
    }
  }

  return (
    <>
      <DrawerBody>
        {!operacion ? (
          <p className={error ? "text-sm text-red-600" : "text-sm text-gray-500"} role={error ? "alert" : undefined}>
            {error || "Cargando…"}
          </p>
        ) : (
          <form id={FORMULARIO} onSubmit={guardar} className="space-y-4">
            <p className="text-sm text-gray-500">
              {esVenta ? "La venta queda cancelada" : "La cotización queda perdida"}. Se apagan sus recordatorios y seguimientos, los documentos se conservan y nada se borra.
            </p>
            <label className="block text-sm">
              Motivo *
              <select className={CAMPO} value={motivo} onChange={(e) => setMotivo(e.target.value)} required>
                <option value="">Elige un motivo</option>
                {operacion.motivos.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-sm">
              Detalle (opcional)
              <textarea className={CAMPO} rows={3} maxLength={200} value={detalle} onChange={(e) => setDetalle(e.target.value)} />
            </label>
            {error && (
              <p role="alert" className="text-sm text-red-600">
                {error}
              </p>
            )}
          </form>
        )}
      </DrawerBody>
      <DrawerFooter>
        <Button type="submit" form={FORMULARIO} disabled={guardando || !operacion || !motivo} className="w-full">
          {guardando ? "Guardando…" : esVenta ? "Cancelar la venta" : "Marcar como perdida"}
        </Button>
        <Button type="button" variant="secondary" onClick={onCancelar} className="w-full">
          Volver
        </Button>
      </DrawerFooter>
    </>
  );
}
