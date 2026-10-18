"use client";

/**
 * El formulario para registrar una cotización o una venta desde el panel (documento 49, Edgar 2026-10-18).
 *
 * No tiene reglas propias: escribe por la misma vía que el bot (`panel_create.py`: los mismos datos obligatorios, la misma revisión, la misma escritura), así que el panel y el chat no pueden
 * discrepar sobre qué registro es válido. Cualquier persona de la franquicia, dueño o staff, puede usarlo, y la operación queda a su nombre. Lo que el formulario sí hace es lo que un formulario necesita:
 *
 * - Marca en cada campo lo que falta o está mal, con lo que el servidor contestó.
 * - Al escribir el nombre del cliente ofrece los que ya existen, para elegir al mismo en lugar de crear otro (el bot pregunta lo mismo).
 * - Si ya hay una igual (mismo cliente, destino y salida) avisa y deja registrarla de todos modos.
 * - El proveedor se escribe o se elige del directorio; «HotelDO» y «Hotel Do» son el mismo.
 *
 * Lo que NO hace todavía (queda por WhatsApp): archivos, pasajeros extra y marcar una cotización como otra opción del mismo viaje.
 */

import { useEffect, useRef, useState } from "react";
import { crearOperacion, getClientesSimilares, getProveedores, type ClienteSimilar, type RepetidaEncontrada } from "@/lib/api";
import { Button } from "@/components/tremor/Button";
import { Drawer, DrawerBody, DrawerContent, DrawerDescription, DrawerFooter, DrawerHeader, DrawerTitle } from "@/components/tremor/Drawer";
import { Input } from "@/components/tremor/Input";
import { SISTEMA } from "@/components/tremor/shell";

const FORMULARIO = "nueva-operacion";
const CAMPO = "mt-1 w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm dark:border-gray-800 dark:bg-gray-950";
const MONEDAS = ["MXN", "USD", "EUR"];

type Tipo = "cotizacion" | "venta";
const hoy = () => new Date().toISOString().slice(0, 10);   // la fecha de la operación empieza en hoy y se ve: nada se asume en silencio

const VACIO: Record<string, string> = {
  client_name: "", client_phone: "", destination: "", departure_date: "", return_date: "", price: "", currency: "MXN", commission: "", supplier: "",
  payment_due_date: "", operation_date: "", hotel: "", departure_city: "", booking_number: "", adults: "", children: "", notes: "",
};

function Campo({ nombre, etiqueta, error, ancho, children }: { nombre: string; etiqueta: string; error?: string; ancho?: boolean; children: React.ReactNode }) {
  return (
    <label className={`text-sm ${ancho ? "sm:col-span-2" : ""}`} data-campo={nombre}>
      {etiqueta}
      {children}
      {error ? <span className="mt-1 block text-xs text-red-600">{error}</span> : null}
    </label>
  );
}

export function NuevaOperacion({ abierto, onCambio }: { abierto: boolean; onCambio: (abierto: boolean) => void }) {
  const [tipo, setTipo] = useState<Tipo>("cotizacion");
  const [valores, setValores] = useState<Record<string, string>>({ ...VACIO, operation_date: hoy() });
  const [pagada, setPagada] = useState(false);
  const [clienteId, setClienteId] = useState<number | null>(null);
  const [similares, setSimilares] = useState<ClienteSimilar[]>([]);
  const [proveedores, setProveedores] = useState<string[]>([]);
  const [errores, setErrores] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [repetida, setRepetida] = useState<RepetidaEncontrada | null>(null);
  const [guardando, setGuardando] = useState(false);
  const [hecha, setHecha] = useState<{ folio: number | null } | null>(null);
  const buscando = useRef(0);

  // El directorio de proveedores, una vez al abrir, para sugerirlos mientras se escribe.
  useEffect(() => {
    if (!abierto) return;
    getProveedores()
      .then((p: { nombre: string }[]) => setProveedores(p.map((x) => x.nombre)))
      .catch(() => setProveedores([]));
  }, [abierto]);

  // Los clientes que se parecen al nombre que se escribe, a medio segundo de dejar de teclear.
  useEffect(() => {
    const nombre = valores.client_name.trim();
    if (clienteId !== null || nombre.length < 3) {
      setSimilares([]);
      return;
    }
    const turno = ++buscando.current;
    const id = setTimeout(() => {
      getClientesSimilares(nombre, valores.client_phone.trim())
        .then((c) => turno === buscando.current && setSimilares(c))
        .catch(() => turno === buscando.current && setSimilares([]));
    }, 500);
    return () => clearTimeout(id);
  }, [valores.client_name, valores.client_phone, clienteId]);

  function poner(clave: string, valor: string) {
    setValores((v) => ({ ...v, [clave]: valor }));
    if (errores[clave]) setErrores((e) => ({ ...e, [clave]: "" }));
    if (clave === "client_name") setClienteId(null);   // otro nombre: ya no es el cliente que se había elegido
  }

  function reiniciar() {
    setTipo("cotizacion");
    setValores({ ...VACIO, operation_date: hoy() });
    setPagada(false);
    setClienteId(null);
    setSimilares([]);
    setErrores({});
    setError("");
    setRepetida(null);
    setHecha(null);
  }

  async function guardar(evento: React.FormEvent | null, confirmado = false) {
    evento?.preventDefault();
    setError("");
    setRepetida(null);
    setGuardando(true);
    try {
      const cuerpo: Record<string, unknown> = { tipo, confirmado };
      for (const [clave, valor] of Object.entries(valores)) if (valor.trim() !== "") cuerpo[clave] = valor.trim();
      if (tipo === "venta" && pagada) cuerpo.pagada = true;
      if (clienteId !== null) cuerpo.cliente_id = clienteId;
      const respuesta = await crearOperacion(cuerpo);
      if (respuesta.ok) {
        setHecha({ folio: respuesta.operacion.folio });
        return;
      }
      if (respuesta.repetida) {
        setRepetida(respuesta.repetida);
        return;
      }
      setErrores(respuesta.errores ?? {});
      setError(respuesta.error);
      if (respuesta.errores) {
        const primero = Object.keys(respuesta.errores)[0];
        document.querySelector<HTMLElement>(`[data-campo="${primero}"] input, [data-campo="${primero}"] select`)?.focus();
      }
    } catch {
      setError("No se pudo registrar. Intenta de nuevo.");
    } finally {
      setGuardando(false);
    }
  }

  function cerrar(valor: boolean) {
    onCambio(valor);
    if (!valor) {
      const registro = hecha !== null;
      reiniciar();
      if (registro) window.location.reload();   // lo recién registrado aparece en la pantalla que se estaba viendo
    }
  }

  return (
    <Drawer open={abierto} onOpenChange={cerrar}>
      <DrawerContent className="sm:max-w-lg" style={SISTEMA}>
        <DrawerHeader>
          <DrawerTitle>{hecha ? "Registrada" : "Nueva operación"}</DrawerTitle>
          <DrawerDescription className="mt-1 text-sm">{hecha ? "" : "Queda a tu nombre, igual que si la mandaras por WhatsApp."}</DrawerDescription>
        </DrawerHeader>
        <DrawerBody>
          {hecha ? (
            <div className="space-y-4">
              <p className="text-sm text-slate-700">
                {tipo === "venta" ? "La venta quedó registrada" : "La cotización quedó registrada"}
                {hecha.folio ? ` con la referencia ${hecha.folio}.` : "."}
              </p>
              <div className="flex gap-2">
                <Button type="button" onClick={reiniciar}>
                  Registrar otra
                </Button>
                <Button type="button" variant="secondary" onClick={() => cerrar(false)}>
                  Cerrar
                </Button>
              </div>
            </div>
          ) : (
            <form id={FORMULARIO} onSubmit={(e) => guardar(e)} className="grid grid-cols-1 gap-4 sm:grid-cols-2" noValidate>
              <div className="flex gap-2 sm:col-span-2" role="group" aria-label="Qué se registra">
                {(["cotizacion", "venta"] as Tipo[]).map((t) => (
                  <button
                    key={t}
                    type="button"
                    onClick={() => setTipo(t)}
                    aria-pressed={tipo === t}
                    className={`rounded-full border px-3 py-1 text-sm font-medium ${tipo === t ? "border-slate-950 bg-slate-950 text-white" : "border-gray-300 text-gray-600 hover:bg-gray-100"}`}
                  >
                    {t === "cotizacion" ? "Cotización" : "Venta"}
                  </button>
                ))}
              </div>

              <Campo nombre="client_name" etiqueta="Nombre completo del cliente *" error={errores.client_name} ancho>
                <Input value={valores.client_name} onChange={(e) => poner("client_name", e.target.value)} autoComplete="off" />
                {clienteId !== null ? (
                  <span className="mt-1 block text-xs text-emerald-700">Cliente que ya existe: se le agrega esta operación.</span>
                ) : similares.length > 0 ? (
                  <span className="mt-1 block rounded-md border border-amber-200 bg-amber-50 p-2 text-xs text-amber-900">
                    ¿Es alguno de estos clientes?
                    <span className="mt-1 flex flex-wrap gap-1.5">
                      {similares.map((c) => (
                        <button
                          key={c.id}
                          type="button"
                          onClick={() => {
                            setValores((v) => ({ ...v, client_name: c.nombre }));
                            setClienteId(c.id);
                            setSimilares([]);
                          }}
                          className="rounded-full border border-amber-300 bg-white px-2.5 py-1 hover:bg-amber-100"
                        >
                          {c.nombre} · {c.operaciones} {c.operaciones === 1 ? "operación" : "operaciones"}
                        </button>
                      ))}
                    </span>
                  </span>
                ) : null}
              </Campo>
              <Campo nombre="client_phone" etiqueta="Teléfono (opcional)" error={errores.client_phone}>
                <Input inputMode="tel" value={valores.client_phone} onChange={(e) => poner("client_phone", e.target.value)} placeholder="55 1234 5678" />
              </Campo>
              <Campo nombre="destination" etiqueta="Destino *" error={errores.destination}>
                <Input value={valores.destination} onChange={(e) => poner("destination", e.target.value)} />
              </Campo>
              <Campo nombre="departure_date" etiqueta="Salida *" error={errores.departure_date}>
                <Input type="date" value={valores.departure_date} onChange={(e) => poner("departure_date", e.target.value)} />
              </Campo>
              <Campo nombre="return_date" etiqueta="Regreso *" error={errores.return_date}>
                <Input type="date" value={valores.return_date} onChange={(e) => poner("return_date", e.target.value)} />
              </Campo>
              <Campo nombre="price" etiqueta={tipo === "venta" ? "Precio de venta *" : "Precio cotizado *"} error={errores.price}>
                <Input inputMode="decimal" value={valores.price} onChange={(e) => poner("price", e.target.value)} placeholder="48000" />
              </Campo>
              <Campo nombre="currency" etiqueta="Moneda" error={errores.currency}>
                <select className={CAMPO} value={valores.currency} onChange={(e) => poner("currency", e.target.value)}>
                  {MONEDAS.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </Campo>
              <Campo nombre="commission" etiqueta="Comisión (monto) *" error={errores.commission}>
                <Input inputMode="decimal" value={valores.commission} onChange={(e) => poner("commission", e.target.value)} placeholder="3000" />
              </Campo>
              <Campo nombre="supplier" etiqueta="Proveedor *" error={errores.supplier}>
                <Input list="proveedores-del-directorio" value={valores.supplier} onChange={(e) => poner("supplier", e.target.value)} autoComplete="off" />
                <datalist id="proveedores-del-directorio">
                  {proveedores.map((p) => (
                    <option key={p} value={p} />
                  ))}
                </datalist>
              </Campo>

              {tipo === "venta" ? (
                <>
                  <Campo nombre="payment_due_date" etiqueta={pagada ? "Límite de pago" : "Límite de pago *"} error={errores.payment_due_date}>
                    <Input type="date" value={valores.payment_due_date} disabled={pagada} onChange={(e) => poner("payment_due_date", e.target.value)} />
                  </Campo>
                  <label className="flex items-center gap-2 self-end pb-2 text-sm">
                    <input type="checkbox" checked={pagada} onChange={(e) => setPagada(e.target.checked)} />
                    Ya está pagada
                  </label>
                </>
              ) : null}
              <Campo nombre="operation_date" etiqueta={tipo === "venta" ? "Día de la venta" : "Día de cotización"} error={errores.operation_date}>
                <Input type="date" value={valores.operation_date} onChange={(e) => poner("operation_date", e.target.value)} />
              </Campo>

              <details className="sm:col-span-2">
                <summary className="cursor-pointer text-sm text-slate-600">Más datos (opcionales)</summary>
                <div className="mt-3 grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <Campo nombre="hotel" etiqueta="Hotel" error={errores.hotel}>
                    <Input value={valores.hotel} onChange={(e) => poner("hotel", e.target.value)} />
                  </Campo>
                  <Campo nombre="departure_city" etiqueta="Ciudad de salida" error={errores.departure_city}>
                    <Input value={valores.departure_city} onChange={(e) => poner("departure_city", e.target.value)} />
                  </Campo>
                  <Campo nombre="booking_number" etiqueta="Número de reserva" error={errores.booking_number}>
                    <Input value={valores.booking_number} onChange={(e) => poner("booking_number", e.target.value)} />
                  </Campo>
                  <Campo nombre="adults" etiqueta="Adultos" error={errores.adults}>
                    <Input inputMode="numeric" value={valores.adults} onChange={(e) => poner("adults", e.target.value)} />
                  </Campo>
                  <Campo nombre="children" etiqueta="Niños" error={errores.children}>
                    <Input inputMode="numeric" value={valores.children} onChange={(e) => poner("children", e.target.value)} />
                  </Campo>
                  <Campo nombre="notes" etiqueta="Notas" error={errores.notes} ancho>
                    <textarea className={CAMPO} rows={3} value={valores.notes} onChange={(e) => poner("notes", e.target.value)} />
                  </Campo>
                </div>
              </details>

              {repetida ? (
                <div role="alert" className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 sm:col-span-2">
                  Ya hay {repetida.tipo === "sale" ? "una venta" : "una cotización"} de {repetida.cliente} a {repetida.destino} con esa salida
                  {repetida.folio ? ` (referencia ${repetida.folio})` : ""}.
                  <span className="mt-2 flex gap-2">
                    <Button type="button" variant="secondary" disabled={guardando} onClick={() => guardar(null, true)}>
                      Registrar de todos modos
                    </Button>
                    <Button type="button" variant="ghost" onClick={() => setRepetida(null)}>
                      Revisar
                    </Button>
                  </span>
                </div>
              ) : null}
              {error ? (
                <p role="alert" className="text-sm text-red-600 sm:col-span-2">
                  {error}
                </p>
              ) : null}
            </form>
          )}
        </DrawerBody>
        {hecha ? null : (
          <DrawerFooter>
            <Button type="submit" form={FORMULARIO} disabled={guardando} className="w-full">
              {guardando ? "Registrando…" : tipo === "venta" ? "Registrar venta" : "Registrar cotización"}
            </Button>
            <Button type="button" variant="secondary" onClick={() => cerrar(false)} className="w-full">
              Cancelar
            </Button>
          </DrawerFooter>
        )}
      </DrawerContent>
    </Drawer>
  );
}
