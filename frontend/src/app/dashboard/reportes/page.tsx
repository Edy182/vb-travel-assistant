"use client";

/**
 * Conversión y por qué se caen las ventas.
 *
 * De cada diez viajes cotizados, cuántos se cerraron. Es la pregunta que un
 * dueño de agencia hace y que hasta ahora no podía contestar con nada.
 *
 * Los motivos salen de `motivo_cancelacion`, que existe justamente para
 * esto: en prosa libre cada quien lo escribe distinto y no hay nada que
 * agrupar.
 *
 * Lo cancelado por error de captura no cuenta en ningún número de aquí. Un
 * duplicado no es un cliente que se perdió —nunca fue una oportunidad— y
 * meterlo en la división hace que los dedazos se vean como ventas caídas.
 * Se menciona al pie, porque saber cuántas veces se captura mal sigue
 * siendo información, solo que de operación y no de ventas.
 */

import { getReportes } from "@/lib/api";
import { PageTransition } from "@/components/page-transition";
import { AnimatedGradient } from "@/components/animated-gradient";
import { useDatos } from "@/hooks/useDatos";
import { Caja, Encabezado, Tarjeta, Th, Vacio, dinero, mes } from "@/components/panel";

interface PorEstatus { estatus: string; n: number; monto: number }
interface Motivo { motivo: string; n: number }
interface PorMes { mes: string; vendidas: number; cotizadas: number; canceladas: number }

interface Reportes {
  por_estatus: PorEstatus[];
  motivos: Motivo[];
  por_mes: PorMes[];
  errores_captura: number;
}

const VACIO: Reportes = { por_estatus: [], motivos: [], por_mes: [], errores_captura: 0 };

function porcentaje(parte: number, total: number) {
  if (!total) return "—";
  return `${Math.round((parte / total) * 100)}%`;
}

export default function ReportesPage() {
  const { datos, cargando } = useDatos<Reportes>(
    () => getReportes().then((d) => ({ ...VACIO, ...d })),
    VACIO
  );

  const cuenta = (e: string) =>
    datos.por_estatus.find((x) => x.estatus === e)?.n ?? 0;
  const vendidas = cuenta("vendida");
  const cotizadas = cuenta("cotizada");
  const canceladas = cuenta("cancelada");
  const total = vendidas + cotizadas + canceladas;

  // Se convierte sobre todo lo que entró, no solo sobre lo que sigue
  // abierto: una cotización que se canceló también fue una oportunidad.
  const conversion = porcentaje(vendidas, total);
  const vendido = datos.por_estatus.find((x) => x.estatus === "vendida")?.monto ?? 0;

  return (
    <PageTransition>
      <div className="min-h-screen">
        <AnimatedGradient variant="warm" intensity="soft" />
        <Encabezado
          titulo="Reportes"
          detalle={cargando ? "Cargando..." : `${total} viaje${total !== 1 ? "s" : ""} en total`}
        />

        <div className="space-y-8 p-4 md:p-8">
          {!cargando && total === 0 && (
            <Caja>
              <Vacio
                texto="Todavía no hay nada que reportar."
                pie="Los números aparecen cuando se registren viajes desde WhatsApp."
              />
            </Caja>
          )}

          {!cargando && total > 0 && (
            <>
              <div className="grid grid-cols-2 gap-3 md:max-w-3xl md:grid-cols-4">
                <Tarjeta etiqueta="Conversión" valor={conversion} pie="cotizadas que cerraron" />
                <Tarjeta etiqueta="Vendidas" valor={String(vendidas)} pie={dinero(vendido)} />
                <Tarjeta etiqueta="Abiertas" valor={String(cotizadas)} pie="sin cerrar" />
                <Tarjeta
                  etiqueta="Canceladas"
                  valor={String(canceladas)}
                  pie={porcentaje(canceladas, total)}
                />
              </div>

              <section>
                <h2 className="mb-3 text-[13px] font-semibold text-[#555]">Por mes</h2>
                <Caja>
                  <table className="w-full">
                    <caption className="sr-only">Viajes por mes y estatus</caption>
                    <thead>
                      <tr className="border-b border-black/[0.04]">
                        <Th>Mes</Th>
                        <Th>Vendidas</Th>
                        <Th>Abiertas</Th>
                        <Th>Canceladas</Th>
                        <Th>Conversión</Th>
                      </tr>
                    </thead>
                    <tbody>
                      {datos.por_mes.map((m) => {
                        const t = m.vendidas + m.cotizadas + m.canceladas;
                        return (
                          <tr key={m.mes} className="border-b border-black/[0.03] last:border-0">
                            <td className="px-5 py-3.5">
                              <p className="text-[14px] text-[#0a0a0a]">{mes(m.mes)}</p>
                            </td>
                            <td className="px-5 py-3.5">
                              <p className="text-[14px] tabular-nums text-emerald-700">
                                {m.vendidas}
                              </p>
                            </td>
                            <td className="px-5 py-3.5">
                              <p className="text-[14px] tabular-nums text-slate-600">
                                {m.cotizadas}
                              </p>
                            </td>
                            <td className="px-5 py-3.5">
                              <p className="text-[14px] tabular-nums text-rose-600">
                                {m.canceladas}
                              </p>
                            </td>
                            <td className="px-5 py-3.5">
                              <p className="text-[14px] tabular-nums text-[#555]">
                                {porcentaje(m.vendidas, t)}
                              </p>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </Caja>
              </section>

              <section>
                <h2 className="mb-3 text-[13px] font-semibold text-[#555]">
                  Motivos de cancelación
                </h2>
                <Caja>
                  {datos.motivos.length === 0 ? (
                    <Vacio texto="Ninguna cancelada todavía." />
                  ) : (
                    <table className="w-full">
                      <caption className="sr-only">Motivos de cancelación</caption>
                      <thead>
                        <tr className="border-b border-black/[0.04]">
                          <Th>Motivo</Th>
                          <Th>Viajes</Th>
                          <Th oculta>Del total cancelado</Th>
                        </tr>
                      </thead>
                      <tbody>
                        {datos.motivos.map((m) => (
                          <tr
                            key={m.motivo}
                            className="border-b border-black/[0.03] last:border-0"
                          >
                            <td className="px-5 py-3.5">
                              <p className="text-[14px] text-[#0a0a0a]">{m.motivo}</p>
                            </td>
                            <td className="px-5 py-3.5">
                              <p className="text-[14px] tabular-nums text-[#555]">{m.n}</p>
                            </td>
                            <td className="hidden px-5 py-3.5 md:table-cell">
                              <p className="text-[14px] tabular-nums text-[#999]">
                                {porcentaje(m.n, canceladas)}
                              </p>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </Caja>
                {datos.errores_captura > 0 && (
                  <p className="mt-2 text-[12px] text-[#aaa]">
                    {datos.errores_captura} registro
                    {datos.errores_captura !== 1 ? "s" : ""} se cancel
                    {datos.errores_captura !== 1 ? "aron" : "ó"} por error de
                    captura y no cuenta
                    {datos.errores_captura !== 1 ? "n" : ""} en estos números.
                  </p>
                )}
              </section>
            </>
          )}
        </div>
      </div>
    </PageTransition>
  );
}
