"use client";

/**
 * «Recordatorios que puse»: lo que un dueño le puso a alguien de su equipo y cómo va (Edgar, 2026-10-19).
 *
 * Solo lectura. Nace del chat de Gisela: un recordatorio del 12 de octubre se pospuso cuatro veces en cinco días y el dueño
 * solo se habría enterado preguntándole; WhatsApp deja que el bot le avise únicamente dentro de las 24 horas después de que
 * él le escribió, así que aquí se puede mirar siempre. No guarda nada propio: lee lo que el bot ya tiene.
 */

import { useState } from "react";
import { getRecordatoriosPuestos, reenviarRecordatorio, type RecordatorioPuesto } from "@/lib/api";
import { Button } from "@/components/tremor/Button";
import { useDatos } from "@/hooks/useDatos";
import { useSesion } from "@/hooks/useSesion";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, Fondo, Vacio } from "@/components/tremor/shell";
import { Badge } from "@/components/tremor/Badge";
import { Table, TableBody, TableCell, TableHead, TableHeaderCell, TableRoot, TableRow } from "@/components/tremor/Table";

const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

/** «2026-10-18T09:00» (hora de la franquicia, sin zona) como «18 oct, 9:00». */
function cuando(iso: string | null): string {
  if (!iso) return "—";
  const [dia, hora] = iso.split("T");
  const [, mes, d] = dia.split("-").map(Number);
  const [h, m] = (hora ?? "00:00").split(":").map(Number);
  return `${d} ${MESES[mes - 1]}, ${h}:${String(m).padStart(2, "0")}`;
}

const VARIANTE: Record<RecordatorioPuesto["estado"], "default" | "success" | "neutral" | "gold" | "warning"> = {
  pending: "default",
  claimed: "default",
  sent: "gold",
  done: "success",
  dismissed: "neutral",
  postponed: "warning",
};

function Estado({ r }: { r: RecordatorioPuesto }) {
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      <Badge variant={VARIANTE[r.estado]}>{r.estado_texto}</Badge>
      {r.estado === "sent" && salio(r.enviado) ? <span className="text-xs text-slate-500">Salió el {salio(r.enviado)}</span> : null}
      {r.veces_pospuesto > 0 && (
        <Badge variant={r.veces_pospuesto >= 2 ? "warning" : "neutral"}>
          Pospuesto {r.veces_pospuesto} {r.veces_pospuesto === 1 ? "vez" : "veces"}
        </Badge>
      )}
    </span>
  );
}

/** «Cuándo salió»: el servidor manda la hora con zona; se muestra en la del navegador. */
function salio(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleString("es-MX", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
}

/** «Reenviar ahora»: solo para uno que salió y nadie contestó. El reloj del bot lo manda en un minuto; aquí se dice qué pasó. */
function Reenviar({ r, alTerminar }: { r: RecordatorioPuesto; alTerminar: () => void }) {
  const [enviando, setEnviando] = useState(false);
  const [mensaje, setMensaje] = useState("");
  if (!r.puede_reenviar) return null;
  return (
    <div className="flex flex-col items-start gap-1">
      <Button
        variant="secondary"
        disabled={enviando}
        onClick={async (e) => {
          e.stopPropagation();
          setEnviando(true);
          const respuesta = await reenviarRecordatorio(r.id).catch(() => ({ ok: false as const, error: "No se pudo reenviar. Intenta de nuevo." }));
          setMensaje(respuesta.ok ? respuesta.mensaje : respuesta.error);
          setEnviando(false);
          if (respuesta.ok) alTerminar();
        }}
      >
        {enviando ? "Reenviando…" : "Reenviar ahora"}
      </Button>
      {mensaje ? <span role="status" className="text-xs text-slate-500">{mensaje}</span> : null}
    </div>
  );
}

export default function RecordatoriosPuestosPage() {
  const { es_dueno: esDueno } = useSesion();
  const { datos: recordatorios, cargando, recargar } = useDatos<RecordatorioPuesto[]>(getRecordatoriosPuestos, []);
  const abiertos = recordatorios.filter((r) => ["pending", "claimed", "sent"].includes(r.estado)).length;

  if (!cargando && !esDueno) {
    return (
      <PageTransition>
        <Fondo>
          <Encabezado eyebrow="Gestión" titulo="Recordatorios" detalle="Solo los dueños de la franquicia pueden ver esta página." />
        </Fondo>
      </PageTransition>
    );
  }

  return (
    <PageTransition>
      <Fondo>
        <Encabezado eyebrow="Gestión" titulo="Recordatorios que puse" detalle={cargando ? "Cargando…" : `${abiertos} ${abiertos === 1 ? "abierto" : "abiertos"}`} />
        <div className="space-y-5">
          <p className="rounded-lg border border-slate-200/80 bg-white p-4 text-xs leading-relaxed text-slate-600 shadow-sm">
            Los recordatorios que le pusiste a alguien de tu equipo por WhatsApp, y cómo van: si ya se mandaron, si los marcaron como hechos y cuántas veces los pospusieron. Si nadie contesta, el bot lo vuelve a mandar al día siguiente a las 9:00, hasta tres veces; después se detiene y aquí queda «Sin respuesta». «Reenviar ahora» lo manda en el momento.
          </p>
          {!cargando && recordatorios.length === 0 ? (
            <Vacio texto="Todavía no le has puesto ningún recordatorio a tu equipo. Pídeselo al bot por WhatsApp, por ejemplo «recuérdale a Paola mañana llamar a Javier»." />
          ) : (
            <>
              {/* En el celular: una tarjeta por recordatorio. */}
              <ul className="space-y-2.5 md:hidden">
                {recordatorios.map((r) => (
                  <li key={r.id} className="rounded-xl border border-gray-200/70 bg-white p-3.5 shadow-sm">
                    <p className="text-sm font-medium text-slate-950">{r.para}</p>
                    <p className="mt-1 text-sm text-slate-700">{r.texto}</p>
                    <p className="mt-1.5 text-xs text-slate-500">Vence {cuando(r.vence)}</p>
                    <div className="mt-2">
                      <Estado r={r} />
                    </div>
                    <div className="mt-2">
                      <Reenviar r={r} alTerminar={recargar} />
                    </div>
                  </li>
                ))}
              </ul>
              <TableRoot className="max-md:hidden">
                <Table>
                  <caption className="sr-only">Recordatorios que puse a mi equipo</caption>
                  <TableHead>
                    <TableRow>
                      <TableHeaderCell>Para</TableHeaderCell>
                      <TableHeaderCell>Recordatorio</TableHeaderCell>
                      <TableHeaderCell>Vence</TableHeaderCell>
                      <TableHeaderCell>Estado</TableHeaderCell>
                      <TableHeaderCell className="text-right"><span className="sr-only">Acciones</span></TableHeaderCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {recordatorios.map((r) => (
                      <TableRow key={r.id}>
                        <TableCell>{r.para}</TableCell>
                        <TableCell className="max-w-md whitespace-normal">{r.texto}</TableCell>
                        <TableCell>{cuando(r.vence)}</TableCell>
                        <TableCell>
                          <Estado r={r} />
                        </TableCell>
                        <TableCell className="text-right">
                          <Reenviar r={r} alTerminar={recargar} />
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </TableRoot>
            </>
          )}
        </div>
      </Fondo>
    </PageTransition>
  );
}
