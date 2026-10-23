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
  const rendido = r.estado === "sent" && (r.reenvios_automaticos ?? 0) >= 3;   // el bot ya no insiste: le toca al dueño
  const etiqueta = r.estado === "sent" ? (rendido ? "Sin respuesta" : "Esperando respuesta") : r.estado_texto;
  const avisos = r.avisos ?? 1;
  return (
    <span className="flex flex-col items-start gap-1">
      <span className="flex flex-wrap items-center gap-1.5">
        <Badge variant={rendido ? "warning" : VARIANTE[r.estado]}>{etiqueta}</Badge>
        {r.veces_pospuesto > 0 && (
          <Badge variant={r.veces_pospuesto >= 2 ? "warning" : "neutral"}>
            Pospuesto {r.veces_pospuesto} {r.veces_pospuesto === 1 ? "vez" : "veces"}
          </Badge>
        )}
      </span>
      {r.estado === "sent" ? (
        <span className="text-xs text-slate-500">
          Enviado {avisos} {avisos === 1 ? "vez" : "veces"}
          {salio(r.enviado) ? ` · última: ${salio(r.enviado)}` : ""}
          <span className="block">{rendido ? "Ya no se reenvía solo" : r.proximo_aviso ? `Próximo aviso: ${cuando(r.proximo_aviso)}` : ""}</span>
        </span>
      ) : null}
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
  if (!r.puede_reenviar || r.relacion !== "puse") return null;   // solo el dueño que se lo puso a otro lo puede reenviar
  return (
    <div className="flex flex-col items-start gap-1">
      <Button
        variant="secondary"
        disabled={enviando}
        onClick={async (e) => {
          e.stopPropagation();
          setEnviando(true);
          let respuesta = await reenviarRecordatorio(r.id).catch(() => ({ ok: false as const, error: "No se pudo reenviar. Intenta de nuevo.", confirmar: false }));
          if (!respuesta.ok && respuesta.confirmar) {   // ya salió hace menos de un día: se le pregunta al dueño antes de mandarle otro a la persona
            if (!window.confirm(respuesta.error)) {
              setEnviando(false);
              return;
            }
            respuesta = await reenviarRecordatorio(r.id, true).catch(() => ({ ok: false as const, error: "No se pudo reenviar. Intenta de nuevo.", confirmar: false }));
          }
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

/** «Para»: «Tú» si es para quien mira; debajo, de quién viene cuando no lo puso él mismo. */
function Para({ r, yo }: { r: RecordatorioPuesto; yo: number | null }) {
  const paraMi = yo !== null && r.para_id === yo;
  return (
    <span className="flex flex-col">
      <span>{paraMi ? "Tú" : r.para}</span>
      {r.relacion === "asignado" ? <span className="text-xs text-slate-500">Lo puso {r.puesto_por}</span> : r.relacion === "propio" ? <span className="text-xs text-slate-500">Te lo pusiste tú</span> : null}
    </span>
  );
}

export default function RecordatoriosPuestosPage() {
  const { vendedor_id: yo } = useSesion();
  const { datos: recordatorios, cargando, recargar } = useDatos<RecordatorioPuesto[]>(getRecordatoriosPuestos, []);
  const abiertos = recordatorios.filter((r) => ["pending", "claimed", "sent"].includes(r.estado)).length;

  return (
    <PageTransition>
      <Fondo>
        <Encabezado eyebrow="Gestión" titulo="Recordatorios" detalle={cargando ? "Cargando…" : `${abiertos} ${abiertos === 1 ? "abierto" : "abiertos"}`} />
        <div className="space-y-5">
          <p className="rounded-lg border border-slate-200/80 bg-white p-4 text-xs leading-relaxed text-slate-600 shadow-sm">
            Los tuyos, los que te asignaron y los que le pusiste a tu equipo.
          </p>
          {!cargando && recordatorios.length === 0 ? (
            <Vacio texto="No tienes recordatorios. Pídeselo al bot por WhatsApp, por ejemplo «recuérdame mañana llamar a Javier», o, si eres dueño, «recuérdale a Paola mañana llamar a Javier»." />
          ) : (
            <>
              {/* En el celular: una tarjeta por recordatorio. */}
              <ul className="space-y-2.5 md:hidden">
                {recordatorios.map((r) => (
                  <li key={r.id} className="rounded-xl border border-gray-200/70 bg-white p-3.5 shadow-sm">
                    <p className="text-sm font-medium text-slate-950"><Para r={r} yo={yo} /></p>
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
                  <caption className="sr-only">Mis recordatorios y los que puse a mi equipo</caption>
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
                        <TableCell><Para r={r} yo={yo} /></TableCell>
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
