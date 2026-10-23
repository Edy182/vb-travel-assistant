"use client";

/**
 * El cajón que se abre al tocar un renglón: la venta completa.
 *
 * La tabla enseña siete columnas porque más no caben; una venta tiene
 * dieciocho campos. Antes, para ver el número de reserva o las notas había
 * que ir a preguntarle al bot por WhatsApp.
 *
 * Los dueños pueden editar una venta abierta o reactivar una cancelada o
 * perdida desde aquí (2026-10-06, Edgar). La escritura es la misma que la del
 * bot —la reja del dinero, la del motivo y el historial son las suyas—, así que
 * el panel y el chat no pueden discrepar sobre qué cambio es válido. El
 * personal (staff) y el administrador en «Ver como» solo miran.
 */

import { useEffect, useState } from "react";
import { RiFileTextLine, RiDeleteBinLine } from "@remixicon/react";
import { getDocumentos, eliminarDocumento, getEdicionVenta, reactivarVenta } from "@/lib/api";
import { useSesion } from "@/hooks/useSesion";
import { EditarViaje } from "@/components/tabla/editar-viaje";
import { AgregarOpcion } from "@/components/tabla/agregar-opcion";
import { ElegirOpcion } from "@/components/tabla/elegir-opcion";
import { CompararOpciones } from "@/components/tabla/comparar-opciones";
import { CobrosDeComision } from "@/components/tabla/cobros-comision";
import { enlaceWhatsApp } from "@/components/inicio";
import { CerrarViaje } from "@/components/tabla/cerrar-viaje";
import {
  Drawer,
  DrawerBody,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
} from "@/components/tremor/Drawer";
import { Button } from "@/components/tremor/Button";
import { Badge } from "@/components/tremor/Badge";
import { Divider } from "@/components/tremor/Divider";
import { cuando, dinero, equivalente, equivalentePrecio, fecha, mes } from "@/components/panel";
import { SISTEMA } from "@/components/tremor/shell";
import type { Viaje } from "@/components/tabla/columnas-viajes";
import { EtiquetaOpcion, IconoOpcion, esPrincipal, mensajeParaElCliente, numeroDeOpcion, opcionesDe } from "@/components/opciones-viaje";

const VARIANTE: Record<string, "success" | "warning" | "error" | "neutral"> = {
  vendida: "success",
  cotizada: "warning",
  perdida: "error",
  cancelada: "error",
};

/**
 * El costo (lo que la agencia le paga al mayorista) solo se muestra si existe.
 * El bot no lo pide al registrar, así que casi siempre no hay: no se calcula
 * como precio menos comisión porque eso solo vale si la comisión se descuenta
 * del pago al mayorista (Edgar, 2026-10-04: por ahora no se muestra).
 */
function costoDe(v: Viaje): string | null {
  return v.costo !== null && v.costo !== undefined ? dinero(v.costo, v.moneda) : null;
}

function Dato({ etiqueta, valor }: { etiqueta: string; valor?: string | null }) {
  if (!valor) return null;
  return (
    <div className="flex items-start justify-between gap-6 py-2">
      <dt className="text-sm text-gray-500 dark:text-gray-500">{etiqueta}</dt>
      <dd className="text-right text-sm font-medium text-gray-900 dark:text-gray-50">
        {valor}
      </dd>
    </div>
  );
}

/** El día en que se vendió o se cotizó, con el año; de un mes solo se sabe el mes y se dice (el cliente no se acordaba del día). */
function fechaDeLaOperacion(v: Viaje): string | null {
  if (!v.fecha_cierre) return null;
  if (v.precision_fecha === "month") return `${mes(v.fecha_cierre.slice(0, 7))} (solo el mes)`;
  return `${fecha(v.fecha_cierre)} ${v.fecha_cierre.slice(0, 4)}`;
}

interface Documento {
  id: number;
  tipo: string;
  nombre_archivo: string;
  descarga: string;
  created_at: string;
}

/**
 * Los archivos de la venta.
 *
 * Se piden al abrir el cajón y no con la lista: son cinco o seis por venta y
 * traerlos para todas las que hay en pantalla sería pedir cien consultas
 * para enseñar ninguna.
 */
function Documentos({ ventaId }: { ventaId: number }) {
  const [docs, setDocs] = useState<Documento[]>([]);
  const [borrando, setBorrando] = useState<number | null>(null);

  useEffect(() => {
    let vivo = true;
    getDocumentos(ventaId)
      .then((d) => vivo && setDocs(d))
      .catch(() => {});
    return () => {
      vivo = false;
    };
  }, [ventaId]);

  async function borrar(d: Documento) {
    // Sin deshacer: el archivo se va del disco al confirmar. Un solo
    // confirm() basta para esto —es corregir un adjunto equivocado, no
    // cancelar una venta— pero sí hace falta preguntar antes de un borrado
    // real.
    if (!window.confirm(`¿Borrar "${d.nombre_archivo}"? No se puede deshacer.`)) {
      return;
    }
    setBorrando(d.id);
    try {
      await eliminarDocumento(d.id);
      setDocs((prev) => prev.filter((x) => x.id !== d.id));
    } catch {
      window.alert("No se pudo borrar. Intenta de nuevo.");
    } finally {
      setBorrando(null);
    }
  }

  if (!docs.length) return null;
  return (
    <>
      <Divider />
      <p className="text-sm text-gray-500 dark:text-gray-500">Documentos</p>
      <ul className="mt-2 space-y-1">
        {docs.map((d) => (
          <li key={d.id} className="group flex items-center gap-2 rounded-md p-1.5 hover:bg-gray-50 dark:hover:bg-gray-900">
            <a
              href={d.descarga}
              target="_blank"
              rel="noreferrer"
              className="flex min-w-0 flex-1 items-center gap-2 text-sm text-gray-900 dark:text-gray-50"
            >
              <RiFileTextLine className="size-4 shrink-0 text-gray-400" />
              <span className="truncate">{d.nombre_archivo}</span>
              {d.tipo && d.tipo !== "otro" ? (
                <span className="shrink-0 text-xs text-gray-400">{d.tipo}</span>
              ) : null}
            </a>
            <button
              type="button"
              onClick={() => borrar(d)}
              disabled={borrando === d.id}
              aria-label={`Borrar ${d.nombre_archivo}`}
              className="shrink-0 rounded p-1 text-gray-300 opacity-0 hover:bg-red-50 hover:text-red-600 group-hover:opacity-100 disabled:opacity-50 dark:text-gray-700 dark:hover:bg-red-950 dark:hover:text-red-400"
            >
              <RiDeleteBinLine className="size-4" />
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

export function CajonViaje({
  viaje,
  abierto,
  onCambio,
  onGuardado,
  onElegirOtra,
}: {
  viaje: Viaje | null;
  abierto: boolean;
  onCambio: (v: boolean) => void;
  onGuardado?: () => void;
  onElegirOtra?: (v: Viaje) => void;   // abre otra cotización del mismo viaje
}) {
  const { es_dueno: esDueno, ver_como: verComo, vendedor_id: yo } = useSesion();
  const [editando, setEditando] = useState(false);
  const [cerrando, setCerrando] = useState(false);
  const [reactivando, setReactivando] = useState(false);
  const [agregando, setAgregando] = useState(false);
  const [eligiendo, setEligiendo] = useState(false);
  const [comparando, setComparando] = useState(false);
  const idDelViaje = viaje?.id;

  // Al cerrar el cajón, o al abrir otra venta, se vuelve a la vista de lectura.
  useEffect(() => {
    setEditando(false);
    setCerrando(false);
    setAgregando(false);
    setEligiendo(false);
  }, [abierto, idDelViaje]);
  useEffect(() => {
    if (!abierto) setComparando(false);   // al cambiar de opción desde la comparación se vuelve a la lectura: «onVer» lo apaga a mano
  }, [abierto]);

  if (!viaje) return null;
  const puedeCambiar = esDueno && !verComo;
  const opciones = opcionesDe(viaje);
  const puedeAgregar = !verComo && viaje.estatus === "cotizada";   // cualquier persona registra: la opción queda a su nombre
  const otrasAbiertas = opciones.filter((o) => o.viaje.id !== viaje.id && o.viaje.estatus === "cotizada").length;
  const mensaje = mensajeParaElCliente(viaje);
  const enlaceMensaje = mensaje ? enlaceWhatsApp(viaje.cliente_telefono || "", mensaje) : null;
  const abierta = viaje.estatus === "vendida" || viaje.estatus === "cotizada";
  const cerrada = viaje.estatus === "perdida" || viaje.estatus === "cancelada";

  async function reactivar() {
    if (!viaje) return;
    setReactivando(true);
    try {
      const actual = await getEdicionVenta(viaje.id);
      const que = actual.tipo === "sale" ? "venta" : "cotización";
      if (
        !window.confirm(
          `¿Reactivar la ${que} de ${viaje.cliente_nombre}? Vuelve a estar activa y se borra el motivo de cierre. Los recordatorios que se apagaron al cerrarla no se encienden otra vez.`
        )
      ) {
        return;
      }
      const respuesta = await reactivarVenta(viaje.id, actual.version);
      if (!respuesta.ok) {
        window.alert(respuesta.error);
        return;
      }
      onCambio(false);
      onGuardado?.();
    } catch {
      window.alert("No se pudo reactivar. Intenta de nuevo.");
    } finally {
      setReactivando(false);
    }
  }
  const falta = (viaje.precio_venta || 0) - (viaje.abonado || 0);
  const c = cuando(viaje.fecha_limite_pago);

  return (
    <Drawer open={abierto} onOpenChange={onCambio}>
      {/* El Drawer se porta fuera de <DashboardShell> —a document.body—, así
          que no hereda el SISTEMA que compensa el font-size:62.5% de la
          raíz. Sin esto, las letras del cajón salen minúsculas aunque el
          resto del panel se vea bien: es el mismo bug de siempre, en una
          pantalla nueva que nadie se acordó de compensar. */}
      <DrawerContent className={comparando ? "sm:max-w-[64rem]" : "sm:max-w-lg"} style={SISTEMA} onOpenAutoFocus={(e) => { e.preventDefault(); (e.currentTarget as HTMLElement | null)?.focus(); }}>   {/* el foco entra al cajón, no a la primera pestaña (que se veía como seleccionada) */}
        <DrawerHeader>
          <DrawerTitle className="flex items-center gap-3">
            {viaje.cliente_nombre}
            <Badge variant={VARIANTE[viaje.estatus] || "neutral"}>
              {viaje.estatus}
            </Badge>
          </DrawerTitle>
          <DrawerDescription className="mt-1 text-sm">
            {viaje.destino}
            {opciones.length > 1 ? ` · Opción ${numeroDeOpcion(viaje)}` : ""}
          </DrawerDescription>
        </DrawerHeader>
      {!editando && !cerrando && !agregando && !eligiendo && !comparando && (opciones.length > 1 || puedeAgregar) ? (
        <div className="mt-4">
          {opciones.length > 1 ? (
            <div className="mb-1">
              <p className="font-mono text-[11px] uppercase tracking-[.14em] text-gray-500">Opciones del viaje · {opciones.length}</p>
              <ul aria-label="Opciones de este viaje" className="mt-2 max-h-64 space-y-2 overflow-y-auto">
                {opciones.map(({ viaje: o, numero }) => (
                  <li key={o.id}>
                    <button
                      type="button"
                      aria-current={o.id === viaje.id ? "true" : undefined}
                      onClick={() => (o.id !== viaje.id ? onElegirOtra?.(o) : undefined)}
                      className={`grid min-h-11 w-full grid-cols-[1.25rem_1fr_auto] items-center gap-3 rounded-lg border px-3 py-2 text-left ${
                        o.id === viaje.id ? "border-cyan-600 bg-cyan-50 dark:bg-cyan-950/40" : "border-gray-200 hover:bg-gray-50 dark:border-gray-800 dark:hover:bg-gray-900"
                      }`}
                    >
                      <IconoOpcion estatus={o.estatus} className="size-5" />
                      <span className="min-w-0">
                        <span className="block text-sm font-semibold text-gray-900 dark:text-gray-50">
                          Opción {numero}
                          {o.proveedor ? ` · ${o.proveedor}` : ""}
                          {esPrincipal(o) ? <Badge variant="neutral" className="ml-2">Principal</Badge> : null}
                        </span>
                        {o.hotel ? <span className="block text-xs text-gray-500">{o.hotel}</span> : null}
                        <EtiquetaOpcion estatus={o.estatus} />
                      </span>
                      <span className="text-right text-sm font-semibold tabular-nums text-gray-900 dark:text-gray-50">{dinero(o.precio_venta, o.moneda)}</span>
                    </button>
                  </li>
                ))}
              </ul>
              <p className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-gray-500">
                <span className="inline-flex items-center gap-1.5"><IconoOpcion estatus="perdida" className="size-4" /> cerrada</span>
                <span className="inline-flex items-center gap-1.5"><IconoOpcion estatus="cotizada" className="size-4" /> abierta</span>
                <span className="inline-flex items-center gap-1.5"><IconoOpcion estatus="vendida" className="size-4" /> elegida</span>
              </p>
            </div>
          ) : null}
          <div className="flex flex-wrap items-center gap-x-4">
            {opciones.length > 1 ? (
              <button type="button" onClick={() => setComparando(true)} className="inline-flex min-h-11 items-center whitespace-nowrap text-sm font-semibold text-cyan-700 hover:text-cyan-900">
                Comparar
              </button>
            ) : null}
            {puedeAgregar ? (
              <button type="button" onClick={() => setAgregando(true)} className="inline-flex min-h-11 items-center whitespace-nowrap text-sm font-semibold text-cyan-700 hover:text-cyan-900">
                + Agregar opción
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

        {comparando ? (
          <CompararOpciones
            viaje={viaje}
            onVolver={() => setComparando(false)}
            onVer={(o) => {
              setComparando(false);
              if (o.id !== viaje.id) onElegirOtra?.(o);
            }}
          />
        ) : agregando ? (
          <AgregarOpcion
            viaje={viaje}
            onCancelar={() => setAgregando(false)}
            onHecha={() => {
              setAgregando(false);
              onCambio(false);
              onGuardado?.();
            }}
          />
        ) : eligiendo ? (
          <ElegirOpcion
            viaje={viaje}
            otrasAbiertas={otrasAbiertas}
            onCancelar={() => setEligiendo(false)}
            onHecha={() => {
              setEligiendo(false);
              onCambio(false);
              onGuardado?.();
            }}
          />
        ) : cerrando ? (
          <CerrarViaje
            ventaId={viaje.id}
            cliente={viaje.cliente_nombre}
            onCancelar={() => setCerrando(false)}
            onCerrada={() => {
              setCerrando(false);
              onCambio(false);
              onGuardado?.();
            }}
          />
        ) : editando ? (
          <EditarViaje
            ventaId={viaje.id}
            onCancelar={() => setEditando(false)}
            onGuardado={() => {
              setEditando(false);
              onCambio(false);
              onGuardado?.();
            }}
          />
        ) : (
          <>
        <DrawerBody>
          {viaje.falta_comision || viaje.falta_proveedor ? (
            <p role="status" className="mb-4 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
              Esta venta se guardó sin {[viaje.falta_comision ? "la comisión" : "", viaje.falta_proveedor ? "el proveedor" : ""].filter(Boolean).join(" ni ")}.{" "}
              {puedeCambiar ? "Usa Editar para completarlo." : "Pídele al dueño de la franquicia que lo complete."}
            </p>
          ) : null}
          <dl className="divide-y divide-gray-200 dark:divide-gray-800">
            <Dato etiqueta="Teléfono" valor={viaje.cliente_telefono} />
            <Dato etiqueta="Hotel" valor={viaje.hotel} />
            <Dato
              etiqueta="Fechas"
              valor={
                viaje.fecha_ida
                  ? `${fecha(viaje.fecha_ida)}${
                      viaje.fecha_vuelta ? ` – ${fecha(viaje.fecha_vuelta)}` : ""
                    }`
                  : null
              }
            />
            <Dato etiqueta={viaje.estatus === "cotizada" || viaje.estatus === "perdida" ? "Fecha de la cotización" : "Fecha de venta"} valor={fechaDeLaOperacion(viaje)} />
            <Dato etiqueta="Proveedor" valor={viaje.proveedor} />
            <Dato etiqueta="Reserva" valor={viaje.numero_reserva} />
            <Dato etiqueta="Staff" valor={viaje.vendedor_nombre} />
          </dl>

          <Divider />

          <dl className="divide-y divide-gray-200 dark:divide-gray-800">
            <Dato
              etiqueta="Precio"
              valor={[dinero(viaje.precio_venta, viaje.moneda), equivalentePrecio(viaje.precio_venta, viaje.moneda, viaje.tipo_cambio, viaje.pesos_pagados ?? 0, viaje.cubierto_en_pesos ?? 0)].filter(Boolean).join("  ")}
            />
            <Dato etiqueta="Costo" valor={costoDe(viaje)} />
            <Dato
              etiqueta="Comisión"
              valor={[dinero(viaje.comision, viaje.moneda_comision ?? viaje.moneda), equivalente(viaje.comision, viaje.moneda_comision ?? viaje.moneda, viaje.tipo_cambio_comision)].filter(Boolean).join("  ")}
            />
            {viaje.abonado > 0 || viaje.fecha_limite_pago ? (
              <>
                <Dato
                  etiqueta="Abonado"
                  valor={[dinero(viaje.abonado, viaje.moneda), equivalente(viaje.abonado, viaje.moneda, viaje.tipo_cambio)].filter(Boolean).join("  ")}
                />
                <Dato
                  etiqueta="Saldo"
                  valor={falta > 0 ? [dinero(falta, viaje.moneda), equivalente(falta, viaje.moneda, viaje.tipo_cambio_hoy)].filter(Boolean).join("  ") : "pagado"}
                />
                <Dato
                  etiqueta="Liquidar antes del"
                  valor={
                    viaje.fecha_limite_pago
                      ? `${fecha(viaje.fecha_limite_pago)} · ${c.texto}`
                      : null
                  }
                />
              </>
            ) : null}
          </dl>

          <CobrosDeComision viaje={viaje} puedeCambiar={!verComo && (esDueno || (yo !== null && viaje.vendedor_id === yo))} onCambio={onGuardado} />

          {viaje.motivo_cancelacion ? (
            <>
              <Divider />
              <dl>
                <Dato etiqueta="Motivo" valor={viaje.motivo_cancelacion} />
              </dl>
            </>
          ) : null}

          {mensaje && enlaceMensaje ? (
            <>
              <Divider />
              <p className="text-sm text-gray-500 dark:text-gray-500">Mensaje para el cliente</p>
              <p className="mt-1 text-xs text-gray-500">Se abre en WhatsApp ya escrito; tú lo revisas y le das enviar. No lleva proveedor ni comisión.</p>
              <pre className="mt-2 whitespace-pre-wrap rounded-md bg-gray-50 p-3 font-sans text-sm text-gray-900 dark:bg-gray-900 dark:text-gray-50">{mensaje}</pre>
              <a href={enlaceMensaje} target="_blank" rel="noopener noreferrer" className="mt-2 inline-flex min-h-11 items-center rounded-md border border-cyan-600 px-4 text-sm font-medium text-cyan-700 hover:bg-cyan-50">
                Enviar opciones por WhatsApp
              </a>
            </>
          ) : null}

          <Documentos ventaId={viaje.id} />

          {viaje.notas ? (
            <>
              <Divider />
              <p className="text-sm text-gray-500 dark:text-gray-500">Notas</p>
              <p className="mt-1 whitespace-pre-wrap text-sm text-gray-900 dark:text-gray-50">
                {viaje.notas}
              </p>
            </>
          ) : null}
        </DrawerBody>

        <DrawerFooter>
          {puedeCambiar && viaje.estatus === "cotizada" ? (
            <Button className="w-full" onClick={() => setEligiendo(true)}>
              {opciones.length > 1 ? "Elegir esta opción" : "Convertir en venta"}
            </Button>
          ) : null}
          {puedeCambiar && abierta ? (
            <Button className="w-full" variant={viaje.estatus === "cotizada" ? "secondary" : undefined} onClick={() => setEditando(true)}>
              Editar
            </Button>
          ) : null}
          {puedeCambiar && abierta ? (
            <Button variant="secondary" className="w-full" onClick={() => setCerrando(true)}>
              {viaje.estatus === "cotizada" ? "Marcar como perdida" : "Cancelar venta"}
            </Button>
          ) : null}
          {puedeCambiar && cerrada ? (
            <Button className="w-full" onClick={reactivar} disabled={reactivando}>
              {reactivando ? "Reactivando…" : "Reactivar"}
            </Button>
          ) : null}
          <DrawerClose asChild>
            <Button variant="secondary" className="w-full">
              Cerrar
            </Button>
          </DrawerClose>
        </DrawerFooter>
          </>
        )}
      </DrawerContent>
    </Drawer>
  );
}
