/**
 * Las opciones de un viaje: varias cotizaciones del mismo viaje de un cliente.
 *
 * Así se llaman y se ven (Edgar, 2026-10-21, después de mirar cómo lo hacen los CRM de agencias de viajes): el viaje es
 * el contenedor, cada cotización es «Opción 1», «Opción 2»… en el orden en que se registraron, con un ícono de estado
 * (abierta, elegida, cerrada) y sin números internos a la vista. La lista muestra UNA fila por viaje, con la opción
 * principal, como HubSpot con su cotización principal; las demás van en una tarjeta del cajón (la ayuda de HubSpot lo
 * describe así; la de Travefy habla de propuestas lado a lado). Los íconos de estado son nuestros: no los copiamos de
 * ningún CRM de viajes (2026-10-22: de TripLoft no se pudo leer nada).
 *
 * Todo sale de los datos que el panel ya tiene (`grupo_viaje`, `hermanas`, `estatus`): nada de esto es una regla nueva
 * del servidor.
 */

import { dinero, fecha } from "@/components/panel";
import type { Viaje } from "@/components/tabla/columnas-viajes";

/** Las opciones del viaje de esta cotización (ella incluida), de la más vieja a la más nueva, con su número. */
export function opcionesDe(viaje: Viaje): { viaje: Viaje; numero: number }[] {
  return [viaje, ...(viaje.hermanas ?? [])]
    .sort((a, b) => a.id - b.id)
    .map((v, i) => ({ viaje: v, numero: i + 1 }));
}

export function numeroDeOpcion(viaje: Viaje): number {
  return opcionesDe(viaje).find((o) => o.viaje.id === viaje.id)?.numero ?? 1;
}

/** La opción principal del viaje: la misma que representa al viaje en la lista (la elegida si ya hay, si no la abierta más reciente, si no la más reciente). Como la cotización principal de HubSpot: el viaje cuenta con sus datos. */
export function esPrincipal(viaje: Viaje): boolean {
  const todas = opcionesDe(viaje).map((o) => o.viaje);
  return todas.length > 1 && representanteDe(todas).id === viaje.id;
}

/**
 * El mensaje que la agente le manda al cliente con las opciones abiertas del viaje (en lugar de una vista del cliente, que Voyage no tiene): sale ya escrito, ella lo revisa y le da enviar.
 * No lleva proveedor ni comisión (son datos de la agencia); con hotel dice el hotel. Sin dos opciones abiertas no hay nada que comparar y devuelve null.
 */
export function mensajeParaElCliente(viaje: Viaje): string | null {
  const abiertas = opcionesDe(viaje).filter((o) => o.viaje.estatus === "cotizada");
  if (abiertas.length < 2) return null;
  const nombre = (viaje.cliente_nombre || "").split(" ")[0];
  const fechas = viaje.fecha_ida ? ` (${fecha(viaje.fecha_ida)}${viaje.fecha_vuelta ? ` al ${fecha(viaje.fecha_vuelta)}` : ""})` : "";
  const lineas = abiertas.map(({ viaje: o, numero }) => `Opción ${numero}: ${dinero(o.precio_venta, o.moneda)}${o.hotel ? ` · ${o.hotel}` : ""}`);
  return `Hola ${nombre}, te comparto las opciones para tu viaje a ${viaje.destino}${fechas}:\n${lineas.join("\n")}\n¿Cuál prefieres?`;
}

type DeUnViaje = { id: number; estatus: string; grupo_viaje?: number | null };

/** Quién representa al viaje en una lista de una fila por viaje: la venta si ya hay, si no la cotización abierta más reciente, si no la más reciente. */
export function representanteDe<T extends DeUnViaje>(grupo: T[]): T {
  return (
    grupo.find((v) => v.estatus === "vendida") ??
    [...grupo].filter((v) => v.estatus === "cotizada").sort((a, b) => b.id - a.id)[0] ??
    [...grupo].sort((a, b) => b.id - a.id)[0]
  );
}

/** La lista con una sola fila por viaje (el orden de entrada se conserva) y cuántas opciones tiene cada viaje que tiene más de una. */
export function unoPorViaje<T extends DeUnViaje>(viajes: T[]): { filas: T[]; opciones: Map<number, number> } {
  const grupos = new Map<number, T[]>();
  for (const v of viajes) {
    if (v.grupo_viaje == null) continue;
    grupos.set(v.grupo_viaje, [...(grupos.get(v.grupo_viaje) ?? []), v]);
  }
  const representantes = new Set<number>();
  const opciones = new Map<number, number>();
  for (const [clave, grupo] of grupos) {
    representantes.add(representanteDe(grupo).id);
    if (grupo.length > 1) opciones.set(clave, grupo.length);
  }
  return { filas: viajes.filter((v) => v.grupo_viaje == null || representantes.has(v.id)), opciones };
}

/** El ícono de estado de una opción: círculo vacío (abierta), palomita verde (elegida: ya es venta) o círculo tachado y rojo (cerrada; a Edgar le gusta, y en la tabla va con la palabra «Cerrada» al lado). */
export function IconoOpcion({ estatus, className = "size-4" }: { estatus: string; className?: string }) {
  if (estatus === "vendida") {
    return (
      <svg viewBox="0 0 18 18" role="img" aria-label="Elegida" className={className}>
        <circle cx="9" cy="9" r="8" fill="#10b981" />
        <path d="M5.2 9.3l2.5 2.5 5-5.2" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  }
  if (estatus === "perdida" || estatus === "cancelada") {
    return (
      <svg viewBox="0 0 18 18" role="img" aria-label="Cerrada" className={className}>
        <circle cx="9" cy="9" r="7" fill="#fff" stroke="#dc2626" strokeWidth="1.6" />
        <path d="M4.5 13.5l9-9" stroke="#dc2626" strokeWidth="1.6" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 18 18" role="img" aria-label="Abierta" className={className}>
      <circle cx="9" cy="9" r="7" fill="#fff" stroke="#64748b" strokeWidth="1.6" />
    </svg>
  );
}


/** El estado de una opción, dicho con palabras (un ícono solo no se entiende): en la tabla va debajo del nombre de la opción. */
export function EtiquetaOpcion({ estatus }: { estatus: string }) {
  if (estatus === "vendida") return <span className="block text-xs font-medium text-emerald-700">Elegida</span>;
  if (estatus === "perdida" || estatus === "cancelada") return <span className="block text-xs font-normal text-gray-500">Cerrada</span>;
  return <span className="block text-xs font-normal text-gray-400">Abierta</span>;
}
