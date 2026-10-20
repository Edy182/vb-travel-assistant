"use client";

/**
 * El formulario para editar una venta o una cotización que sigue abierta. Solo lo ven los dueños.
 *
 * No tiene reglas propias. Escribe por la misma vía que el bot (`panel_edit.py` usa lo mismo que el chat): la
 * lista cerrada de datos que se pueden cambiar, la validación de cada uno, el historial de quién cambió qué y la
 * versión de la operación que se estaba viendo, de modo que si alguien la cambió mientras tanto no se escribe
 * nada. Lo que el formulario sí hace es lo que un formulario necesita:
 *
 * - Pide confirmación antes de cambiar dinero o una fecha límite, mostrando el antes y el después. El servidor no
 *   se fía de esto: si falta, responde que hay que confirmar.
 * - Si el cliente tiene otras ventas y se le cambia el nombre, pregunta si el cambio es para todas o solo para esta.
 * - Manda solo lo que cambió.
 *
 * Una operación cancelada o perdida no se edita: se reactiva desde el cajón (CAN-05 del doc 08).
 */

import { useEffect, useState } from "react";
import { getEdicionVenta, guardarVenta, type CampoEditable, type EdicionVenta } from "@/lib/api";
import { Button } from "@/components/tremor/Button";
import { DrawerBody, DrawerFooter } from "@/components/tremor/Drawer";
import { Input } from "@/components/tremor/Input";

const FORMULARIO = "editar-viaje";
const CAMPO =
  "mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-800 dark:bg-gray-950";
const MONEDAS = ["MXN", "USD", "EUR"];
// Los textos van a lo ancho (el cajón es angosto y un nombre no cabe en media columna); fechas, montos y cantidades van de a dos.
const ANCHO = new Set(["name", "phone", "text", "supplier"]);

function Control({ campo, valor, onCambio, enfocar = false }: { campo: CampoEditable; valor: string; onCambio: (v: string) => void; enfocar?: boolean }) {
  const comunes = { value: valor, required: campo.obligatorio, autoFocus: enfocar, onChange: (e: { target: { value: string } }) => onCambio(e.target.value) };
  if (campo.tipo === "currency") {
    return (
      <select className={CAMPO} {...comunes}>
        {MONEDAS.map((m) => (
          <option key={m} value={m}>
            {m}
          </option>
        ))}
      </select>
    );
  }
  if (campo.clave === "notes") return <textarea className={CAMPO} rows={3} {...comunes} />;
  if (campo.tipo === "date") return <Input type="date" {...comunes} />;
  if (campo.tipo === "money") return <Input inputMode="decimal" {...comunes} />;
  if (campo.tipo === "int") return <Input inputMode="numeric" {...comunes} />;
  return <Input {...comunes} />;
}

export function EditarViaje({ ventaId, onGuardado, onCancelar, enfocar }: { ventaId: number; onGuardado: () => void; onCancelar: () => void; enfocar?: string }) {
  const [edicion, setEdicion] = useState<EdicionVenta | null>(null);
  const [valores, setValores] = useState<Record<string, string>>({});
  const [alcance, setAlcance] = useState<"" | "operation" | "client">("");
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);

  useEffect(() => {
    let vivo = true;
    getEdicionVenta(ventaId)
      .then((e) => {
        if (!vivo) return;
        setEdicion(e);
        setValores(e.valores);
      })
      .catch(() => vivo && setError("No se pudo abrir la edición. Intenta de nuevo."));
    return () => {
      vivo = false;
    };
  }, [ventaId]);

  async function guardar(evento: React.FormEvent) {
    evento.preventDefault();
    if (!edicion) return;
    setError("");
    const cambios: Record<string, string | null> = {};
    for (const campo of edicion.campos) {
      const nuevo = (valores[campo.clave] ?? "").trim();
      if (nuevo !== (edicion.valores[campo.clave] ?? "")) cambios[campo.clave] = nuevo === "" ? null : nuevo;
    }
    if (Object.keys(cambios).length === 0) {
      setError("No hay nada que cambiar.");
      return;
    }
    const cambiaNombre = "client_name" in cambios;
    if (cambiaNombre && edicion.otras_ventas_del_cliente > 0 && !alcance) {
      setError("Indica si el nombre cambia en todas las ventas de este cliente o solo en esta.");
      return;
    }
    const detalle = (campos: CampoEditable[]) =>
      campos.map((c) => `${c.etiqueta}: ${edicion.valores[c.clave] || "vacío"} → ${cambios[c.clave] ?? "vacío"}`).join("\n");
    const riesgosos = edicion.campos.filter((c) => c.riesgoso && c.clave in cambios);
    // Dinero y fechas límite: se ve el antes y el después antes de escribir.
    if (riesgosos.length > 0 && !window.confirm(`Estos cambios tocan dinero o fechas límite:\n\n${detalle(riesgosos)}\n\n¿Guardarlos?`)) return;
    setGuardando(true);
    try {
      const pedido = { version: edicion.version, cambios, alcance: cambiaNombre && alcance ? alcance : undefined };
      let respuesta = await guardarVenta(ventaId, { ...pedido, confirmado: riesgosos.length > 0 });
      if (!respuesta.ok && respuesta.necesitaConfirmacion && riesgosos.length === 0) {
        // El servidor decide qué es dinero o fecha límite: si lo pide y el formulario no lo sabía, se pregunta aquí.
        if (window.confirm("Este cambio toca dinero o una fecha límite. ¿Guardarlo?")) respuesta = await guardarVenta(ventaId, { ...pedido, confirmado: true });
      }
      if (!respuesta.ok) {
        setError(respuesta.error);
        return;
      }
      onGuardado();
    } catch {
      setError("No se pudo guardar. Intenta de nuevo.");
    } finally {
      setGuardando(false);
    }
  }

  return (
    <>
      <DrawerBody>
        {!edicion ? (
          <p className={error ? "text-sm text-red-600" : "text-sm text-gray-500"} role={error ? "alert" : undefined}>
            {error || "Cargando…"}
          </p>
        ) : (
          <form id={FORMULARIO} onSubmit={guardar} className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <p className="text-sm text-gray-500 sm:col-span-2">
              Los cambios de dinero y de fechas límite piden confirmación. Todo cambio queda en el historial de la operación.
            </p>
            {edicion.campos.map((campo) => (
              <label key={campo.clave} className={`text-sm ${ANCHO.has(campo.tipo) ? "sm:col-span-2" : ""}`}>
                {campo.etiqueta}
                {campo.obligatorio ? " *" : ""}
                <Control campo={campo} valor={valores[campo.clave] ?? ""} enfocar={campo.clave === enfocar} onCambio={(v) => setValores({ ...valores, [campo.clave]: v })} />
              </label>
            ))}
            {edicion.otras_ventas_del_cliente > 0 && (valores.client_name ?? "").trim() !== (edicion.valores.client_name ?? "") && (
              <label className="text-sm sm:col-span-2">
                Este cliente tiene {edicion.otras_ventas_del_cliente} {edicion.otras_ventas_del_cliente === 1 ? "venta más" : "ventas más"}. El nuevo nombre aplica a:
                <select className={CAMPO} value={alcance} onChange={(e) => setAlcance(e.target.value as "" | "operation" | "client")} required>
                  <option value="">Elige una opción</option>
                  <option value="client">Todas sus ventas</option>
                  <option value="operation">Solo esta</option>
                </select>
              </label>
            )}
            {error && (
              <p role="alert" className="text-sm text-red-600 sm:col-span-2">
                {error}
              </p>
            )}
          </form>
        )}
      </DrawerBody>
      <DrawerFooter>
        <Button type="submit" form={FORMULARIO} disabled={guardando || !edicion} className="w-full">
          {guardando ? "Guardando…" : "Guardar cambios"}
        </Button>
        <Button type="button" variant="secondary" onClick={onCancelar} className="w-full">
          Cancelar
        </Button>
      </DrawerFooter>
    </>
  );
}
