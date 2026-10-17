"use client";

/**
 * La portada del panel: el mes de la franquicia en una pantalla.
 *
 * Es lo primero que ve el dueño al entrar, y por eso no es una bandeja ni
 * una tabla larga: cuatro números, lo que hay que atender, y los últimos
 * movimientos. Todo lo demás está a un clic.
 *
 * No tiene endpoint propio a propósito. Se arma con las mismas llamadas que
 * alimentan Viajes, Comisiones y Reportes: una consulta más en el servidor
 * para repetir lo que ya se sabe calcular es deuda desde el primer día.
 */

import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
} from "@remixicon/react";
import { RiArrowRightLine } from "@remixicon/react";
import { getReportes, getComisiones, getVentas, getProximos, getClientes } from "@/lib/api";
import { useDatos } from "@/hooks/useDatos";
import { paleta } from "@/lib/paleta";
import { useSesion } from "@/hooks/useSesion";
import { conEstimado, cuando, dinero, Equivalente, fecha, lineasDeDinero, mes, sumarEstimado, sumarPorMoneda } from "@/components/panel";
import { EtapasClientes, frasesDeClientes } from "@/components/etapas-clientes";
import { AvisoError, CajaV0, Divulgacion, EncabezadoInicio, EsqueletoInicio, EstadoVacio, FiltroPeriodo, PanelAtencion, TablaOperativa, TarjetaDestinos, TarjetaSeguimiento, enlaceWhatsApp, type FilaOperativa, type PestanaOperativa } from "@/components/inicio";
import { RiFileList3Line, RiHandCoinLine, RiPercentLine } from "@remixicon/react";
import type { Cliente } from "@/components/tabla/columnas-clientes";
import { PageTransition } from "@/components/page-transition";
import { SinDatos, Tarjeta } from "@/components/tremor/shell";

// Las gráficas cargan aparte (arrastran `recharts`): la portada abre con sus tarjetas y tablas, y las gráficas llegan después.
const carga = () => <div className="h-56 animate-pulse rounded-md bg-gray-100 dark:bg-gray-900" />;
const AreaChart = dynamic(() => import("@/components/tremor/charts").then((m) => m.AreaChart), { ssr: false, loading: carga });
const BarList = dynamic(() => import("@/components/tremor/charts").then((m) => m.BarList), { ssr: false, loading: carga });
const CategoryBar = dynamic(() => import("@/components/tremor/charts").then((m) => m.CategoryBar), { ssr: false, loading: () => <div className="h-10 animate-pulse rounded-md bg-gray-100 dark:bg-gray-900" /> });
const Embudo = dynamic(() => import("@/components/tremor/charts").then((m) => m.Embudo), { ssr: false, loading: carga });
const LineaDeSalidas = dynamic(() => import("@/components/tremor/charts").then((m) => m.LineaDeSalidas), { ssr: false, loading: carga });
interface Viaje {
  id: number;
  folio?: number | null;
  vendedor_nombre?: string;
  cliente_nombre: string;
  cliente_telefono?: string;
  destino: string;
  fecha_ida: string;
  precio_venta: number | null;
  moneda: string;
  estatus: string;
  proveedor?: string;
  comision?: number | null;
  moneda_comision?: string;
  fecha_cierre?: string | null;
  tipo_cambio?: number | null;
  tipo_cambio_comision?: number | null;
  opcion_oculta?: boolean;   // otra opción del mismo viaje que no cuenta aparte
}

interface PorLiquidar {
  id: number;
  cliente_nombre: string;
  destino: string;
  precio_venta: number | null;
  moneda: string;
  tipo_cambio?: number | null;
  tipo_cambio_hoy?: number | null;
  fecha_limite_pago: string;
  abonado: number;
}

interface PorSalir {
  id: number;
  cliente_nombre: string;
  destino: string;
  fecha_ida: string;
  comision: number | null;
  moneda_comision?: string;
  moneda: string;
}

interface Comision {
  mes: string;
  moneda: string;
  moneda_comision: string;
  viajes: number;
  vendido: number;
  comision: number;
  vendido_mxn_estimado: number | null;
  vendido_mxn_exacto: number | null;
  comision_mxn_estimado: number | null;
}

interface Resumen {
  fallos: string[];   // lo que no se pudo cargar, por nombre, para avisarlo sin tirar toda la pantalla
  clientes: Cliente[];
  viajes: Viaje[];
  comisiones: Comision[];
  porLiquidar: PorLiquidar[];
  porSalir: PorSalir[];
}

const VACIO: Resumen = {
  fallos: [], clientes: [], viajes: [], comisiones: [], porLiquidar: [], porSalir: [],
};

/** Las llamadas que arma esta pantalla, en una sola promesa. La conversión y el embudo se piden aparte porque dependen del periodo elegido. */
async function cargarResumen(): Promise<Resumen> {
  const [v, c, p, cl] = await Promise.allSettled([getVentas(), getComisiones(), getProximos(), getClientes()]);
  const fallos = [v, c, p, cl].map((r, i) => (r.status === "rejected" ? ["los viajes", "las comisiones", "los saldos y salidas", "los clientes"][i] : null)).filter((x): x is string => Boolean(x));
  const ok = <T,>(r: PromiseSettledResult<T>, vacio: T) => (r.status === "fulfilled" && r.value != null ? r.value : vacio);
  const prox = ok(p, null as { por_liquidar?: PorLiquidar[]; por_salir?: PorSalir[] } | null);
  return {
    fallos,
    clientes: ok(cl, [] as Cliente[]),
    viajes: ok(v, [] as Viaje[]),
    comisiones: ok(c, [] as Comision[]),
    porLiquidar: prox?.por_liquidar ?? [],
    porSalir: prox?.por_salir ?? [],
  };
}

/** Las operaciones del periodo por estatus (vendida, cotizada, perdida, cancelada). */
async function cargarEstatus(desde: string, hasta: string): Promise<Record<string, number>> {
  const r = await getReportes({ desde, hasta });
  const cuentas: Record<string, number> = {};
  for (const x of r?.por_estatus ?? []) cuentas[x.estatus] = x.n;
  return cuentas;
}

// El periodo de las tarjetas lo elige quien mira; por omisión, el mes en curso
// (aunque no tenga ventas todavía: mostrar el último mes que sí tiene obligaba
// a explicar de qué mes era la cifra).
type Periodo = "este-mes" | "mes-pasado" | "este-anio" | `mes:${string}`;   // `mes:2026-08`: cualquier otro mes
const PERIODOS: { id: Periodo; etiqueta: string; pie: string }[] = [
  { id: "este-mes", etiqueta: "Este mes", pie: "este mes" },
  { id: "mes-pasado", etiqueta: "Mes pasado", pie: "el mes pasado" },
  { id: "este-anio", etiqueta: "Este año", pie: "este año" },
];

function mesDe(fecha: Date) {
  return `${fecha.getFullYear()}-${String(fecha.getMonth() + 1).padStart(2, "0")}`;
}

export default function ResumenPage() {
  const { restringido, permisos, nombre, franquicia, hayEquipo } = useSesion();
  const router = useRouter();
  // El staff sin permiso de «ver todo» no ve el resumen de la franquicia: lo que le toca son sus viajes.
  useEffect(() => {
    if (restringido && !permisos.ver_todo) router.replace("/dashboard/viajes");
  }, [restringido, permisos.ver_todo, router]);
  const { datos, cargando, recargar } = useDatos(cargarResumen, VACIO);
  const { fallos, clientes, viajes, comisiones, porLiquidar, porSalir } = datos;

  const [periodo, setPeriodo] = useState<Periodo>("este-mes");
  const hoy = new Date();
  const esteMes = mesDe(hoy);
  const mesPasado = mesDe(new Date(hoy.getFullYear(), hoy.getMonth() - 1, 1));
  const otroMes = periodo.startsWith("mes:") ? periodo.slice(4) : "";
  const mesesConDatos = [...new Set(comisiones.map((c) => c.mes))].sort().reverse();
  const delPeriodo = comisiones.filter((c) =>
    periodo === "este-mes"
      ? c.mes === esteMes
      : periodo === "mes-pasado"
        ? c.mes === mesPasado
        : otroMes
          ? c.mes === otroMes
          : c.mes.startsWith(String(hoy.getFullYear()))
  );
  const comisionMes = sumarPorMoneda(delPeriodo, (c) => c.comision, (c) => c.moneda_comision);
  const pie = otroMes ? `en ${mes(otroMes)}` : PERIODOS.find((p) => p.id === periodo)?.pie ?? "";
  const nombrePeriodo = otroMes
    ? mes(otroMes)
    : periodo === "este-mes" ? mes(esteMes) : periodo === "mes-pasado" ? mes(mesPasado) : String(hoy.getFullYear());

  // El cambio contra el periodo anterior, medido de la lista de ventas (no de las filas por mes) para poder comparar el mes en curso
  // contra el MISMO tramo del mes pasado y no contra el mes completo. Los dos lados salen de la misma lista, en pesos al tipo de
  // cambio del día de la venta; sin tipo de cambio, una venta en otra moneda cuenta cero. La lista trae las últimas 500 operaciones.
  const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const hastaDia = (anio: number, mesBase: number, dia: number) => iso(new Date(anio, mesBase, Math.min(dia, new Date(anio, mesBase + 1, 0).getDate())));
  const [anioP, mesP] = otroMes ? otroMes.split("-").map(Number) : [0, 0];
  const ventana = (() => {
    const hoyIso = iso(hoy);
    if (periodo === "este-mes") {
      return { desde: iso(new Date(hoy.getFullYear(), hoy.getMonth(), 1)), hasta: hoyIso, ad: iso(new Date(hoy.getFullYear(), hoy.getMonth() - 1, 1)), ah: hastaDia(hoy.getFullYear(), hoy.getMonth() - 1, hoy.getDate()), contra: "Contra los mismos días del mes pasado" };
    }
    if (periodo === "este-anio") {
      return { desde: `${hoy.getFullYear()}-01-01`, hasta: hoyIso, ad: `${hoy.getFullYear() - 1}-01-01`, ah: hastaDia(hoy.getFullYear() - 1, hoy.getMonth(), hoy.getDate()), contra: "Contra los mismos días del año pasado" };
    }
    const base = periodo === "mes-pasado" ? new Date(hoy.getFullYear(), hoy.getMonth() - 1, 1) : new Date(anioP, mesP - 1, 1);
    return {
      desde: iso(base), hasta: iso(new Date(base.getFullYear(), base.getMonth() + 1, 0)),
      ad: iso(new Date(base.getFullYear(), base.getMonth() - 1, 1)), ah: iso(new Date(base.getFullYear(), base.getMonth(), 0)), contra: "Contra el mes anterior",
    };
  })();
  const totalDe = (desde: string, hasta: string) => {
    const filas = viajes.filter((v) => v.estatus === "vendida" && v.fecha_cierre && v.fecha_cierre.slice(0, 10) >= desde && v.fecha_cierre.slice(0, 10) <= hasta);
    return {
      vendido: filas.reduce((t, v) => t + (v.moneda === "MXN" ? v.precio_venta ?? 0 : (v.precio_venta ?? 0) * (v.tipo_cambio ?? 0)), 0),
      comision: filas.reduce((t, v) => t + ((v.moneda_comision ?? v.moneda) === "MXN" ? v.comision ?? 0 : (v.comision ?? 0) * (v.tipo_cambio_comision ?? 0)), 0),
      viajes: filas.length,
    };
  };
  // La conversión y el embudo son del MISMO periodo que las tarjetas: se piden al servidor con las fechas de la ventana.
  const { datos: porEstatus, recargar: recargarEstatus } = useDatos<Record<string, number>>(() => cargarEstatus(ventana.desde, ventana.hasta), {});
  const primeraCarga = useRef(true);
  useEffect(() => {
    if (primeraCarga.current) {
      primeraCarga.current = false;
      return;
    }
    recargarEstatus();
  }, [ventana.desde, ventana.hasta, recargarEstatus]);
  const cerradas = (porEstatus.vendida ?? 0) + (porEstatus.perdida ?? 0) + (porEstatus.cancelada ?? 0);   // la conversión es de lo CERRADO: lo abierto no cuenta hasta que se cierre
  const conversion = cerradas ? `${Math.round(((porEstatus.vendida ?? 0) / cerradas) * 100)}%` : "—";
  const ahora = totalDe(ventana.desde, ventana.hasta);
  const antes = totalDe(ventana.ad, ventana.ah);
  const cambioDe = (a: number, b: number) => (a > 0 && b > 0 ? { pct: ((a - b) / b) * 100, contra: ventana.contra } : undefined);

  const abiertas = viajes.filter((v) => v.estatus === "cotizada" && !v.opcion_oculta).length;   // un viaje con varias opciones abiertas cuenta una vez
  // La comisión de lo que todavía no sale. No se dice si está cobrada o no:
  // depende de a quién le pagó el cliente. Si depositó a la agencia, el
  // dinero ya está en la cuenta; si le pagó directo al mayorista, no. El
  // sistema no sabe cuál de las dos fue, así que da el número y ya.
  const comisionPorSalir = sumarPorMoneda(porSalir, (v) => v.comision, (v) => v.moneda_comision ?? v.moneda);

  // Las gráficas se arman con lo que ya trae la pantalla (las filas por mes de Comisiones y la lista de viajes):
  // ningún endpoint nuevo. En pesos: lo que está en pesos, tal cual, y lo demás con su estimado; sin estimado cuenta cero.
  const meses12 = Array.from({ length: 12 }, (_, i) => mesDe(new Date(hoy.getFullYear(), hoy.getMonth() - 11 + i, 1)));
  const serieMes = meses12.map((m) => {
    const filas = comisiones.filter((c) => c.mes === m);
    return {
      mes: mes(m).split(" ")[0].slice(0, 3),
      vendido: filas.reduce((s, c) => s + (c.moneda === "MXN" ? c.vendido : c.vendido_mxn_estimado ?? 0), 0),
      comision: filas.reduce((s, c) => s + ((c.moneda_comision ?? c.moneda) === "MXN" ? c.comision : c.comision_mxn_estimado ?? 0), 0),
      viajes: filas.reduce((s, c) => s + (c.viajes || 0), 0),
    };
  });
  const mesesConVentas = serieMes.filter((p) => p.vendido > 0).length;
  const vendidas = viajes.filter((v) => v.estatus === "vendida");
  const pesos = (n: number) => dinero(n, "MXN");
  const porProveedor = Object.entries(
    vendidas.reduce<Record<string, number>>((acc, v) => {
      const nombre = (v.proveedor || "").trim();
      if (!nombre || /^sin dato$/i.test(nombre) || !v.comision || (v.moneda_comision ?? v.moneda) !== "MXN") return acc;
      acc[nombre] = (acc[nombre] ?? 0) + v.comision;
      return acc;
    }, {})
  ).map(([nombre, valor]) => ({ nombre, valor })).sort((a, b) => b.valor - a.valor).slice(0, 5);
  const porDestino = Object.entries(
    vendidas.reduce<Record<string, { n: number; gente: string[] }>>((acc, v) => {
      if (v.destino) {
        const d = (acc[v.destino] ??= { n: 0, gente: [] });
        d.n += 1;
        d.gente.push(v.cliente_nombre);
      }
      return acc;
    }, {})
  ).map(([nombre, d]) => ({ nombre, valor: d.n, gente: d.gente })).sort((a, b) => b.valor - a.valor).slice(0, 5);

  // El embudo: todo lo que se cotizó, lo que ya se cerró (de un modo o de otro) y lo que se vendió.
  const cotizadasEnTotal = Object.values(porEstatus).reduce((s, n) => s + n, 0);
  const cerradasEnTotal = cerradas;
  const embudo = [
    { etiqueta: "Cotizaciones", valor: cotizadasEnTotal },
    { etiqueta: "Ya cerradas", valor: cerradasEnTotal },
    { etiqueta: "Vendidas", valor: porEstatus.vendida ?? 0 },
  ];

  // Antigüedad de saldos, en pesos: lo que está en pesos, tal cual; lo demás al tipo de cambio de hoy, y sin tipo de cambio cuenta cero (como en las gráficas de arriba).
  const saldo = (v: PorLiquidar) => {
    const falta = Math.max((v.precio_venta || 0) - (v.abonado || 0), 0);
    return v.moneda === "MXN" ? falta : falta * (v.tipo_cambio_hoy ?? 0);
  };
  const diasPara = (iso: string) => {
    const t = new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate());
    const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
    return Math.round((new Date(y, (m || 1) - 1, d || 1).getTime() - t.getTime()) / 86400000);
  };
  const saldos = { vencido: 0, semana: 0, mes: 0, despues: 0 };
  for (const v of porLiquidar) {
    const d = diasPara(v.fecha_limite_pago);
    saldos[d < 0 ? "vencido" : d <= 7 ? "semana" : d <= 30 ? "mes" : "despues"] += saldo(v);
  }
  const salidas = porSalir
    .map((v) => ({
      id: v.id, nombre: v.cliente_nombre, destino: v.destino, dias: Math.max(diasPara(v.fecha_ida), 0), fecha: fecha(v.fecha_ida),
      nota: v.comision ? dinero(v.comision, v.moneda_comision ?? v.moneda) : undefined,
    }))
    .sort((a, b) => a.dias - b.dias)
    .slice(0, 8);

  // Lo que hay que atender, con lo que la pantalla ya sabe: saldos vencidos, lo que vence esta semana y lo que sale en los próximos 7 días.
  const salenPronto = salidas.filter((s) => s.dias <= 7).length;
  const atencion: { texto: string; tono: "rojo" | "ambar" }[] = [
    ...(saldos.vencido > 0 ? [{ texto: `Saldos vencidos: ${pesos(saldos.vencido)}`, tono: "rojo" as const }] : []),
    ...(saldos.semana > 0 ? [{ texto: `Vence esta semana: ${pesos(saldos.semana)}`, tono: "ambar" as const }] : []),
    ...(salenPronto > 0 ? [{ texto: `${salenPronto} ${salenPronto === 1 ? "viaje sale" : "viajes salen"} en los próximos 7 días`, tono: "ambar" as const }] : []),
  ];
  // La comisión estimada de lo que cada cliente tiene abierto (la da el servidor solo con ventas suficientes); se une por nombre y solo si el nombre es único.
  const comisionAbiertaDe = (nombreCliente: string) => {
    const mismos = clientes.filter((c) => c.nombre === nombreCliente);
    const c = mismos.length === 1 ? mismos[0] : undefined;
    return c && c.comision_abierta_mxn_estimada ? `~${pesos(c.comision_abierta_mxn_estimada)}` : undefined;
  };
  // Los mensajes de WhatsApp ya escritos: quien abre el chat los revisa y le da enviar (nada se manda solo).
  const primerNombre = (n: string) => n.trim().split(/\s+/)[0] || "";
  const agencia = franquicia || "tu agencia de viajes";
  const mensajeSeguimiento = (cliente: string, destino: string) =>
    `Hola ${primerNombre(cliente)}, te escribo de ${agencia}. ¿Pudiste revisar la cotización a ${destino}? Con gusto resuelvo cualquier duda o te la ajusto.`;
  const mensajeCobro = (cliente: string, destino: string, monto: string, limite: string) =>
    `Hola ${primerNombre(cliente)}, te escribo de ${agencia} por el saldo pendiente de tu viaje a ${destino}: ${monto}${limite ? `, con fecha límite ${limite}` : ""}. ¿Te ayudo con el pago?`;
  const telefonoDe = new Map(viajes.map((v) => [v.id, v.cliente_telefono ?? ""]));
  const atajo = (telefono: string | undefined, mensaje: string, titulo: string) => {
    const href = enlaceWhatsApp(telefono ?? "", mensaje);
    return href ? { href, titulo } : undefined;
  };

  // Las cotizaciones abiertas, las que llevan más tiempo primero (la fecha de una cotización es el día en que se hizo).
  const abiertasLista = viajes
    .filter((v) => v.estatus === "cotizada" && !v.opcion_oculta && v.fecha_cierre)
    .map((v) => ({
      id: v.id,
      cliente: v.cliente_nombre,
      destino: v.destino,
      dias: Math.max(-diasPara(v.fecha_cierre as string), 0),
      telefono: v.cliente_telefono ?? "",
      mensaje: mensajeSeguimiento(v.cliente_nombre, v.destino),
      comision: comisionAbiertaDe(v.cliente_nombre),
    }))
    .sort((a, b) => b.dias - a.dias);
  const masVieja = abiertasLista[0]?.dias;

  // La tabla de operación: una pestaña por cada cosa que el dueño mira. «Por cobrar» y «Por salir» son las dos que el diseño llamaba «pendiente de pago» y «por vencer».
  const PUNTO: Record<string, string> = { vendida: "bg-emerald-500", cotizada: "bg-amber-500", perdida: "bg-red-500", cancelada: "bg-red-500" };
  const filaDe = (v: Viaje): FilaOperativa => ({
    id: v.id,
    cliente: v.cliente_nombre,
    meta: [v.folio ? `Folio #${v.folio}` : null, hayEquipo && v.vendedor_nombre ? `registró ${v.vendedor_nombre}` : null].filter(Boolean).join(" · ") || undefined,
    destino: v.destino,
    fecha: fecha(v.fecha_ida) || "—",
    pastilla: { texto: v.estatus, punto: PUNTO[v.estatus] ?? "bg-slate-400" },
    total: dinero(v.precio_venta, v.moneda),
    whatsapp: v.estatus === "cotizada" && !v.opcion_oculta ? atajo(v.cliente_telefono, mensajeSeguimiento(v.cliente_nombre, v.destino), `Escribirle a ${v.cliente_nombre} por WhatsApp para dar seguimiento a su cotización`) : undefined,
  });
  const pestanas: PestanaOperativa[] = [
    { id: "todos", etiqueta: "Todos", filas: viajes.slice(0, 40).map(filaDe), vacio: { titulo: "Todavía no hay viajes", texto: "Registra uno desde WhatsApp y aparece aquí." } },
    { id: "vendidos", etiqueta: "Vendidos", filas: viajes.filter((v) => v.estatus === "vendida").slice(0, 40).map(filaDe), vacio: { titulo: "Aún no hay viajes vendidos", texto: "Cuando cierres una venta aparece aquí.", cta: { texto: "Ver las cotizaciones abiertas", href: "/dashboard/viajes" } } },
    { id: "cotizados", etiqueta: "Cotizados", filas: viajes.filter((v) => v.estatus === "cotizada" && !v.opcion_oculta).slice(0, 40).map(filaDe), vacio: { titulo: "Sin cotizaciones abiertas. ¡Buen trabajo!", texto: "Las nuevas aparecen aquí cuando las registras por WhatsApp." } },
    {
      id: "cobrar",
      etiqueta: "Por cobrar",
      aviso: porLiquidar.length || undefined,
      titulos: { fecha: "Vence", total: "Saldo" },
      vacio: { titulo: "Nada por cobrar", texto: "Cuando una venta tenga saldo y fecha límite, aparece aquí con el recordatorio de pago a un clic." },
      encabezado: porLiquidar.length ? (
        <div>
          <p className="mb-3 font-mono text-[10px] uppercase tracking-wider text-slate-500">Saldos en pesos, por fecha límite</p>
          <CategoryBar
            formato={pesos}
            vacio="No hay saldos por cobrar."
            tramos={[
              { etiqueta: "Vencido", valor: saldos.vencido, color: paleta.saldos.vencido },
              { etiqueta: "Esta semana", valor: saldos.semana, color: paleta.saldos.semana },
              { etiqueta: "Este mes", valor: saldos.mes, color: paleta.saldos.mes },
              { etiqueta: "Después", valor: saldos.despues, color: paleta.saldos.despues },
            ]}
          />
        </div>
      ) : undefined,
      filas: porLiquidar.map((v) => {
        const falta = (v.precio_venta || 0) - (v.abonado || 0);
        const c = cuando(v.fecha_limite_pago);
        return {
          id: `c${v.id}`,
          cliente: v.cliente_nombre,
          destino: v.destino,
          fecha: fecha(v.fecha_limite_pago) || "—",
          pastilla: { texto: c.texto || "sin fecha", punto: c.vencido ? "bg-red-500" : c.urgente ? "bg-amber-500" : "bg-slate-400" },
          total: (
            <span>
              {dinero(falta, v.moneda)}
              <Equivalente monto={falta} moneda={v.moneda} tc={v.tipo_cambio_hoy} hoy />
            </span>
          ),
          whatsapp: atajo(telefonoDe.get(v.id), mensajeCobro(v.cliente_nombre, v.destino, dinero(falta, v.moneda), fecha(v.fecha_limite_pago)), `Recordarle el pago a ${v.cliente_nombre} por WhatsApp`),
        };
      }),
    },
    {
      id: "salir",
      etiqueta: "Por salir",
      titulos: { fecha: "Salida", total: permisos.ver_comisiones ? "Comisión" : "—" },
      vacio: { titulo: "No hay viajes por salir", texto: "Los viajes vendidos con fecha de salida próxima aparecen aquí." },
      encabezado: porSalir.length ? (
        <div>
          <p className="mb-3 font-mono text-[10px] uppercase tracking-wider text-slate-500">
            Próximas salidas{permisos.ver_comisiones ? ` · ${lineasDeDinero(comisionPorSalir).join(" + ")} de comisión` : ""}
          </p>
          <LineaDeSalidas salidas={salidas} />
        </div>
      ) : undefined,
      filas: porSalir.map((v) => {
        const d = Math.max(diasPara(v.fecha_ida), 0);
        return {
          id: `s${v.id}`,
          cliente: v.cliente_nombre,
          destino: v.destino,
          fecha: fecha(v.fecha_ida) || "—",
          pastilla: { texto: d === 0 ? "sale hoy" : `sale en ${d} d`, punto: d <= 7 ? "bg-amber-500" : "bg-slate-400" },
          total: permisos.ver_comisiones && v.comision ? dinero(v.comision, v.moneda_comision ?? v.moneda) : "—",
        };
      }),
    },
    { id: "cerrados", etiqueta: "Perdidos y cancelados", filas: viajes.filter((v) => v.estatus === "perdida" || v.estatus === "cancelada").slice(0, 40).map(filaDe), vacio: { titulo: "Nada perdido ni cancelado", texto: "Buena señal: lo que cotizaste sigue vivo o se vendió." } },
  ];

  const periodos = PERIODOS.map((p) => ({ id: p.id, etiqueta: p.etiqueta }));
  const mesesFiltro = mesesConDatos.map((m) => ({ id: m, etiqueta: mes(m) }));
  const prospectos = clientes.filter((c) => c.etapa === "prospecto").length;
  const cargandoTodo = cargando && viajes.length === 0 && comisiones.length === 0;
  // Los puntos de corte van en píxeles y los dos con la misma forma, para que el orden en la hoja de estilos no los pise (en una laptop de 13" caben 2 por fila; con 1100px o más, todas).
  const columnas = permisos.ver_comisiones ? "min-[640px]:grid-cols-2 min-[1100px]:grid-cols-3" : "min-[640px]:grid-cols-2";
  const comisionFalla = fallos.includes("las comisiones");   // si no cargó, la tarjeta dice «—» y no un $0 que parezca cierto

  return (
    <PageTransition>
      <div className="relative min-h-screen bg-slate-50 text-gray-900 selection:bg-cyan-200/60">
        <div className="relative mx-auto max-w-[1500px] overflow-hidden p-5 sm:p-8">
          <div className="pointer-events-none absolute -left-32 -top-32 size-96 rounded-full bg-cyan-500/[.08] blur-3xl" />
          <EncabezadoInicio
            nombre={nombre}
            resumen={`Tu panorama de ${nombrePeriodo}: ${clientes.length} ${clientes.length === 1 ? "cliente" : "clientes"}${prospectos ? `, ${prospectos} ${prospectos === 1 ? "prospecto" : "prospectos"}` : ""} y ${abiertas} ${abiertas === 1 ? "cotización abierta" : "cotizaciones abiertas"}.`}
            filtro={<FiltroPeriodo periodos={periodos} meses={mesesFiltro} activo={periodo} alElegir={(id) => setPeriodo(id as Periodo)} />}
          />
          <AvisoError fallos={fallos} alReintentar={recargar} />

          {cargandoTodo ? (
            <EsqueletoInicio tarjetas={permisos.ver_comisiones ? 3 : 2} />
          ) : (
            <>
              <PanelAtencion items={atencion} />

              <div className={`grid gap-3 ${columnas}`}>
                <Tarjeta
                  etiqueta="Cotizaciones abiertas"
                  valor={String(abiertas)}
                  icono={RiFileList3Line}
                  insignia={masVieja !== undefined && abiertas > 0 ? { texto: `la más vieja: ${masVieja < 60 ? `${masVieja} d` : `${Math.round(masVieja / 30)} m`}`, tono: "ambar" } : undefined}
                  accion={{ texto: "Ver las cotizaciones", href: "/dashboard/viajes" }}
                />
                {permisos.ver_comisiones && (
                  <Tarjeta
                    etiqueta="Comisión"
                    {...(comisionFalla ? { valor: "—" } : conEstimado(comisionMes, sumarEstimado(delPeriodo, (c) => c.comision_mxn_estimado)))}
                    cambio={comisionFalla ? undefined : cambioDe(ahora.comision, antes.comision)}
                    icono={RiHandCoinLine}
                    barra={porProveedor.slice(0, 3).map((p, i) => ({ etiqueta: p.nombre, valor: p.valor, color: ["bg-cyan-500", "bg-blue-500", "bg-amber-400"][i] }))}
                    pie={pie ? `Comisión ${pie}` : undefined}
                  />
                )}
                <Tarjeta
                  etiqueta="Conversión"
                  valor={conversion}
                  pie={cerradasEnTotal ? `${porEstatus.vendida ?? 0} de ${cerradasEnTotal} cerradas` : `${abiertas} sin cerrar`}
                  anillo={cerradasEnTotal ? ((porEstatus.vendida ?? 0) / cerradasEnTotal) * 100 : undefined}
                  icono={RiPercentLine}
                  nota={frasesDeClientes(clientes)[0]?.texto}
                />
              </div>

              <div className="mt-5 grid gap-5 xl:grid-cols-[1fr_1.35fr]">
                <TarjetaDestinos destinos={porDestino} />
                <TarjetaSeguimiento cotizaciones={abiertasLista.slice(0, 3)} total={abiertasLista.length} />
              </div>

              <div className="mt-5">
                <TablaOperativa titulo="Viajes y cobranza" subtitulo="Cola operativa · toca una fila para ver el viaje" pestanas={pestanas} />
              </div>

              <div className="mt-5">
                <CajaV0
                  titulo="Tus clientes por etapa"
                  subtitulo="Prospectos, primera compra, recurrentes e inactivos"
                  derecha={
                    <Link href="/dashboard/clientes" className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium text-cyan-700 transition hover:bg-cyan-50">
                      Ver todos <RiArrowRightLine className="size-3" />
                    </Link>
                  }
                >
                  {clientes.length > 0 ? <EtapasClientes clientes={clientes} sinEncabezado /> : <EstadoVacio titulo="Aún no hay clientes" texto="Los clientes se crean solos cuando registras una cotización por WhatsApp." cta={{ texto: "Ver los viajes", href: "/dashboard/viajes" }} />}
                </CajaV0>
              </div>

              {/* Lo secundario va plegado (divulgación progresiva): se abre con un clic y no estorba mientras se decide a quién escribirle. */}
              <div className="mt-5">
                <Divulgacion titulo="Análisis" subtitulo="Ventas por mes, embudo y comisión por proveedor">
                  <CajaV0 titulo="Ventas por mes" subtitulo="Últimos 12 meses, en pesos" className="shadow-none">
                    {mesesConVentas >= 2 ? (
                      <AreaChart
                        data={serieMes}
                        indice="mes"
                        series={[
                          { clave: "vendido", nombre: "Vendido" },
                          { clave: "comision", nombre: "Comisión", color: paleta.hex.secundario },
                        ]}
                        formato={pesos}
                      />
                    ) : (
                      <SinDatos texto="Cuando haya ventas en dos meses distintos, aquí se dibuja cómo van." />
                    )}
                  </CajaV0>
                  <div className="grid gap-5 xl:grid-cols-2">
                    <CajaV0 titulo="Embudo de ventas" subtitulo={pie ? `${pie[0].toUpperCase()}${pie.slice(1)}` : undefined} className="shadow-none">
                      <Embudo pasos={embudo} />
                    </CajaV0>
                    {permisos.ver_comisiones && (
                      <CajaV0 titulo="Comisión por proveedor" subtitulo="En pesos" className="shadow-none">
                        {porProveedor.length > 0 ? <BarList items={porProveedor} formato={pesos} /> : <SinDatos texto="Aún no hay ventas con proveedor y comisión." className="py-8" />}
                      </CajaV0>
                    )}
                  </div>
                </Divulgacion>
              </div>
            </>
          )}
        </div>
      </div>
    </PageTransition>
  );
}
