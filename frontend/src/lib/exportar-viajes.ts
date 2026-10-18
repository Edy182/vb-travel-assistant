/**
 * Los viajes que se ven en pantalla, en un archivo de Excel (.xlsx).
 *
 * Antes era un CSV con «;» y comillas: Excel lo abría según el idioma del equipo, las fechas llegaban como texto y los
 * montos como texto con comillas, y los acentos dependían de la codificación. Un .xlsx lleva cada dato con su tipo: las
 * fechas son fechas (se ordenan y se filtran), los montos son números con formato, el encabezado va en negritas y fijo
 * al desplazarse, y las columnas ya traen su ancho.
 *
 * Lo que se exporta es lo que la persona está viendo (con sus filtros), con la fecha de venta o de cotización, que es la que
 * decide en qué mes cae cada fila.
 */

import type { CellObject, SheetData } from "write-excel-file/browser";
import type { Viaje } from "@/components/tabla/columnas-viajes";

type Celda = CellObject | null;   // una celda vacía es null: la librería no acepta `value: null`

/** «2026-09-10» → una fecha al mediodía UTC (no se corre de día al abrirla en otra zona horaria); vacío si no hay. */
function dia(valor: string | null | undefined): Date | null {
  const texto = (valor ?? "").slice(0, 10);
  const [y, m, d] = texto.split("-").map(Number);
  if (!y || !m || !d) return null;
  return new Date(Date.UTC(y, m - 1, d, 12));
}

const FORMATO_FECHA = "dd/mm/yyyy";
const FORMATO_MONTO = "#,##0.00";

function fecha(valor: string | null | undefined): Celda {
  const d = dia(valor);
  return d ? { value: d, type: Date, format: FORMATO_FECHA, align: "left" } : null;
}

function texto(valor: string | null | undefined): Celda {
  return valor ? { value: String(valor), type: String } : null;
}

function monto(valor: number | null | undefined): Celda {
  return valor === null || valor === undefined ? null : { value: Number(valor), type: Number, format: FORMATO_MONTO };
}

/** La fecha de venta (o de cotización) como se ve en el cajón; de un mes solo se sabe el mes: se exporta como el día 1 y la columna siguiente lo dice. */
function esSoloElMes(v: Viaje) {
  return v.precision_fecha === "month";
}

const ENCABEZADOS = [
  { titulo: "Referencia", ancho: 11 },
  { titulo: "Estatus", ancho: 12 },
  { titulo: "Cliente", ancho: 28 },
  { titulo: "Teléfono", ancho: 16 },
  { titulo: "Destino", ancho: 20 },
  { titulo: "Hotel", ancho: 22 },
  { titulo: "Salida", ancho: 12 },
  { titulo: "Regreso", ancho: 12 },
  { titulo: "Fecha de venta o cotización", ancho: 16 },
  { titulo: "¿Solo el mes?", ancho: 12 },
  { titulo: "Precio", ancho: 14 },
  { titulo: "Moneda", ancho: 9 },
  { titulo: "Comisión", ancho: 13 },
  { titulo: "Moneda de la comisión", ancho: 13 },
  { titulo: "Abonado", ancho: 14 },
  { titulo: "Saldo", ancho: 14 },
  { titulo: "Fecha límite de pago", ancho: 14 },
  { titulo: "Proveedor", ancho: 20 },
  { titulo: "Número de reserva", ancho: 16 },
  { titulo: "Staff", ancho: 20 },
  { titulo: "Motivo de cierre", ancho: 20 },
];

export async function exportarViajes(viajes: Viaje[]) {
  // Se carga al exportar: la librería pesa y casi nadie exporta en cada visita.
  const { default: escribir } = await import("write-excel-file/browser");

  const encabezado: Celda[] = ENCABEZADOS.map((e) => ({ value: e.titulo, type: String, fontWeight: "bold", backgroundColor: "#f3f4f6" }));
  // Por referencia, del 1 en adelante, como un libro de registro: la lista llega del servidor con lo último registrado primero (la pantalla la reagrupa por mes, el archivo no). Sin folio, al final.
  const enOrden = [...viajes].sort((a, b) => (a.folio ?? Number.MAX_SAFE_INTEGER) - (b.folio ?? Number.MAX_SAFE_INTEGER) || a.id - b.id);
  const filas = enOrden.map((v): Celda[] => {
    const abonado = v.abonado ?? 0;
    const saldo = v.estatus === "vendida" && v.precio_venta !== null ? Math.max((v.precio_venta ?? 0) - abonado, 0) : null;
    return [
      v.folio === null || v.folio === undefined ? null : { value: v.folio, type: Number },
      texto(v.estatus),
      texto(v.cliente_nombre),
      texto(v.cliente_telefono),
      texto(v.destino),
      texto(v.hotel),
      fecha(v.fecha_ida),
      fecha(v.fecha_vuelta),
      fecha(v.fecha_cierre),
      texto(esSoloElMes(v) ? "Sí" : v.fecha_cierre ? "No" : null),
      monto(v.precio_venta),
      texto(v.moneda),
      monto(v.comision),
      texto(v.moneda_comision ?? v.moneda),
      monto(abonado),
      monto(saldo),
      fecha(v.fecha_limite_pago),
      texto(v.proveedor),
      texto(v.numero_reserva),
      texto(v.vendedor_nombre),
      texto(v.motivo_cancelacion),
    ];
  });

  const datos: SheetData = [encabezado, ...filas];
  const archivo = await escribir(datos, {
    sheet: "Viajes",
    columns: ENCABEZADOS.map((e) => ({ width: e.ancho })),
    stickyRowsCount: 1,
  }).toBlob();

  const url = URL.createObjectURL(archivo);
  const a = document.createElement("a");
  a.href = url;
  a.download = "viajes-" + new Date().toISOString().slice(0, 10) + ".xlsx";
  a.click();
  URL.revokeObjectURL(url);
}
