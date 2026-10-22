"use client";

/**
 * La comisión que el mayorista ya pagó, en el cajón de una venta (documento 52, Edgar 2026-10-21: por venta).
 *
 * Muestra lo esperado, lo cobrado y lo que falta, la lista de cobros con «Anular» (un cobro equivocado no se edita: se anula y se apunta el bueno) y «Cobré la
 * comisión», un formulario chico que ES la confirmación. El servidor es quien decide: solo quien registró la venta o el dueño, nunca más que la comisión, nunca
 * un día futuro. Lo usa el dueño en cualquier venta y cada vendedor en las que él registró (el servidor lo vuelve a revisar: `can_change`).
 */

import { useCallback, useEffect, useState } from "react";
import { anularCobroComision, getCobrosComision, registrarCobroComision, type CobroComision } from "@/lib/api";
import { dinero, fecha } from "@/components/panel";
import { Button } from "@/components/tremor/Button";
import { Divider } from "@/components/tremor/Divider";
import type { Viaje } from "@/components/tabla/columnas-viajes";

const CAMPO = "mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-800 dark:bg-gray-950";
const hoy = () => new Date().toISOString().slice(0, 10);

export function CobrosDeComision({ viaje, puedeCambiar, onCambio }: { viaje: Viaje; puedeCambiar: boolean; onCambio?: () => void }) {
  const [cobros, setCobros] = useState<CobroComision[] | null>(null);
  const [abierto, setAbierto] = useState(false);
  const [valores, setValores] = useState({ monto: "", fecha: hoy(), nota: "" });
  const [error, setError] = useState("");
  const [guardando, setGuardando] = useState(false);
  const moneda = viaje.moneda_comision ?? viaje.moneda;

  const cargar = useCallback(() => {
    getCobrosComision(viaje.id)
      .then(setCobros)
      .catch(() => setCobros(null));   // sin la respuesta (o sin permiso) no se muestra nada: un «por cobrar» inventado sería peor que ninguno
  }, [viaje.id]);

  useEffect(() => {
    setCobros(null);
    setAbierto(false);
    cargar();
  }, [cargar]);

  if (viaje.estatus !== "vendida" || viaje.comision == null || cobros === null) return null;
  const cobrado = cobros.reduce((s, c) => s + c.monto, 0);
  const falta = Math.max(viaje.comision - cobrado, 0);

  async function guardar(evento: React.FormEvent) {
    evento.preventDefault();
    setError("");
    setGuardando(true);
    try {
      const respuesta = await registrarCobroComision(viaje.id, { monto: valores.monto, fecha: valores.fecha, nota: valores.nota });
      if (!respuesta.ok) {
        setError(respuesta.error);
        return;
      }
      setAbierto(false);
      setValores({ monto: "", fecha: hoy(), nota: "" });
      cargar();
      onCambio?.();
    } catch {
      setError("No se pudo guardar. Intenta de nuevo.");
    } finally {
      setGuardando(false);
    }
  }

  async function anular(c: CobroComision) {
    if (!window.confirm(`¿Anular el cobro de ${dinero(c.monto, moneda)}${c.fecha ? ` del ${fecha(c.fecha)}` : ""}? Queda en el historial y la comisión vuelve a estar por cobrar.`)) return;
    const respuesta = await anularCobroComision(c.id);
    if (!respuesta.ok) {
      window.alert(respuesta.error);
      return;
    }
    cargar();
    onCambio?.();
  }

  return (
    <>
      <Divider />
      <p className="text-sm text-gray-500 dark:text-gray-500">Cobro de la comisión</p>
      <dl className="mt-1 divide-y divide-gray-200 dark:divide-gray-800">
        <div className="flex items-start justify-between gap-6 py-2">
          <dt className="text-sm text-gray-500">Cobrado</dt>
          <dd className="text-sm font-medium text-gray-900 dark:text-gray-50">{dinero(cobrado, moneda)}</dd>
        </div>
        <div className="flex items-start justify-between gap-6 py-2">
          <dt className="text-sm text-gray-500">Por cobrar</dt>
          <dd className={`text-sm font-medium ${falta > 0 ? "text-amber-700" : "text-emerald-700"}`}>{falta > 0 ? dinero(falta, moneda) : "Cobrada completa"}</dd>
        </div>
      </dl>
      {cobros.length > 0 ? (
        <ul className="mt-1 divide-y divide-gray-100 dark:divide-gray-900">
          {cobros.map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-3 py-2 text-sm">
              <span className="min-w-0">
                <span className="block text-gray-900 dark:text-gray-50">{dinero(c.monto, moneda)} · {c.fecha ? fecha(c.fecha) : "sin fecha"}</span>
                {c.nota ? <span className="block truncate text-xs text-gray-500">{c.nota}</span> : null}
              </span>
              {puedeCambiar ? (
                <button type="button" onClick={() => anular(c)} className="shrink-0 text-xs font-medium text-red-600 hover:underline">
                  Anular
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
      {puedeCambiar && falta > 0 ? (
        abierto ? (
          <form onSubmit={guardar} className="mt-3 space-y-3 rounded-md border border-gray-200 p-3 dark:border-gray-800">
            <label className="block text-sm">
              ¿Cuánto cobraste? *
              <input className={CAMPO} inputMode="decimal" placeholder={String(falta)} value={valores.monto} onChange={(e) => setValores((v) => ({ ...v, monto: e.target.value }))} required />
            </label>
            <label className="block text-sm">
              ¿Qué día? (opcional)
              <input type="date" className={CAMPO} max={hoy()} value={valores.fecha} onChange={(e) => setValores((v) => ({ ...v, fecha: e.target.value }))} />
            </label>
            {valores.fecha ? (
              <button type="button" onClick={() => setValores((v) => ({ ...v, fecha: "" }))} className="-mt-1 text-xs font-medium text-cyan-700 hover:text-cyan-900">
                No recuerdo la fecha
              </button>
            ) : (
              <p className="-mt-1 text-xs text-gray-500">Sin fecha: queda anotado sin día.</p>
            )}
            <label className="block text-sm">
              Nota (opcional)
              <input className={CAMPO} maxLength={300} value={valores.nota} onChange={(e) => setValores((v) => ({ ...v, nota: e.target.value }))} />
            </label>
            {error ? (
              <p role="alert" className="text-sm text-red-600">
                {error}
              </p>
            ) : null}
            <div className="flex gap-2">
              <Button type="submit" disabled={guardando}>
                {guardando ? "Guardando…" : "Apuntar cobro"}
              </Button>
              <Button type="button" variant="secondary" onClick={() => setAbierto(false)}>
                Cancelar
              </Button>
            </div>
          </form>
        ) : (
          <button type="button" onClick={() => setAbierto(true)} className="mt-2 inline-flex min-h-11 items-center text-sm font-semibold text-cyan-700 hover:text-cyan-900">
            Cobré la comisión
          </button>
        )
      ) : null}
    </>
  );
}
