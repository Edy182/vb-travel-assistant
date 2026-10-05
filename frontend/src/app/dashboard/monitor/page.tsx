"use client";

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import Link from "next/link";
import { getMonitor, archiveConversation, unarchiveConversation, deleteConversation, checkAuth } from "@/lib/api";
import { Eye, Shield, Archive, ArchiveRestore, Trash2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { PageTransition } from "@/components/page-transition";
import { AnimatedGradient } from "@/components/animated-gradient";
import { MonitorRowSkeleton } from "@/components/shimmer-skeleton";
import { MonitorStaff } from "@/components/monitor-staff";

interface ConvoItem {
  session_id: string;
  client_name: string;
  destino: string;
  channel: string;
  stage: string;
  lead_status: string;
  msg_count: number;
  user_msg_count: number;
  flags: Array<{ type: string; label: string; detail: string }>;
  preview: Array<{ role: string; content: string; ts?: string }>;
  archived?: boolean;
}

const stageLabels: Record<string, { label: string; color: string }> = {
  en_curso: { label: "En curso", color: "bg-blue-500/10 text-blue-600" },
  esperando_precios: { label: "Esperando", color: "bg-amber-500/10 text-amber-600" },
  necesita_agente: { label: "Necesita agente", color: "bg-red-500/10 text-red-500" },
  cotizado: { label: "Cotizado", color: "bg-emerald-500/10 text-emerald-600" },
};

const ease = [0.23, 1, 0.32, 1] as const;

export default function MonitorPage() {
  const [convos, setConvos] = useState<ConvoItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [showArchived, setShowArchived] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [isAdmin, setIsAdmin] = useState(false);
  // Dos bots, un solo monitor: el de los clientes (el original) y el Staff Bot (lo que el equipo de cada franquicia le escribe al bot).
  const [tab, setTab] = useState<"clientes" | "staff">("clientes");

  useEffect(() => {
    let cancelled = false;
    checkAuth().then((r) => {
      if (!cancelled) setIsAdmin(!!r?.is_admin);
    }).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (tab !== "clientes") return;   // en la pestaña del Staff Bot no se consulta el monitor de clientes
    let cancelled = false;
    async function load() {
      try {
        const data = await getMonitor(showArchived);
        if (!cancelled) setConvos(data);
      } catch (e) { console.error(e); }
      finally { if (!cancelled) setLoading(false); }
    }
    load();
    const interval = setInterval(load, 10000);
    return () => { cancelled = true; clearInterval(interval); };
  }, [showArchived, tab]);

  async function handleDelete(sid: string) {
    const confirmed = window.confirm(
      "¿Eliminar esta conversación permanentemente? El bot la olvidará por completo."
    );
    if (!confirmed) return;
    setBusyId(sid);
    setConvos((prev) => prev.filter((c) => c.session_id !== sid));
    try {
      await deleteConversation(sid);
    } catch (e) {
      console.error(e);
      try { setConvos(await getMonitor(showArchived)); } catch { /* ignore */ }
    } finally {
      setBusyId(null);
    }
  }

  async function handleArchive(sid: string, currentlyArchived: boolean) {
    setBusyId(sid);
    // Optimistic: in either view, the item should disappear after the
    // toggle. In the active view ("Ver archivadas" off) you only see
    // unarchived items, so archiving removes it. In the archived view
    // you only see archived items, so unarchiving removes it.
    setConvos((prev) => prev.filter((c) => c.session_id !== sid));
    try {
      if (currentlyArchived) await unarchiveConversation(sid);
      else await archiveConversation(sid);
    } catch (e) {
      console.error(e);
      // Best-effort rollback: refetch
      try { setConvos(await getMonitor(showArchived)); } catch { /* ignore */ }
    } finally {
      setBusyId(null);
    }
  }

  return (
    <PageTransition><div className="min-h-screen">
      <AnimatedGradient variant="emerald" intensity="soft" />

      <div
        className="sticky top-14 z-30 border-b border-[#eee] bg-white px-4 py-5 md:top-0 md:px-8 md:py-6"
      >
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">Monitor</h1>
            <p className="mt-0.5 text-[14px] text-[#888]">
              {tab === "staff"
                ? "Lo que el equipo de cada franquicia le escribe al Staff Bot"
                : loading ? "Cargando..." : `${convos.length} conversación${convos.length !== 1 ? "es" : ""} activa${convos.length !== 1 ? "s" : ""}`}
            </p>
          </div>
          <div className="flex items-center gap-2">
            {isAdmin && (
              <div className="flex rounded-full border border-black/[0.08] bg-white p-0.5" role="tablist" aria-label="Elegir bot">
                {([["clientes", "Clientes"], ["staff", "Staff Bot"]] as const).map(([clave, nombre]) => (
                  <button
                    key={clave}
                    type="button"
                    role="tab"
                    aria-selected={tab === clave}
                    onClick={() => setTab(clave)}
                    className={cn(
                      "h-7 rounded-full px-3 text-[12px] font-semibold transition-colors",
                      tab === clave ? "bg-[#0a0a0a] text-white" : "text-[#666] hover:bg-[#f7f7f7]"
                    )}
                  >
                    {nombre}
                  </button>
                ))}
              </div>
            )}
            {tab === "clientes" && (
            <button
              type="button"
              onClick={() => setShowArchived((v) => !v)}
              className={cn(
                "flex h-8 items-center gap-1.5 rounded-full border px-3 text-[12px] font-semibold transition-colors",
                showArchived
                  ? "border-purple-300 bg-purple-50 text-purple-700 hover:bg-purple-100"
                  : "border-black/[0.08] bg-white text-[#666] hover:bg-[#f7f7f7]"
              )}
              aria-pressed={showArchived}
            >
              {showArchived ? <ArchiveRestore className="h-3.5 w-3.5" /> : <Archive className="h-3.5 w-3.5" />}
              {showArchived ? "Viendo archivadas" : "Ver archivadas"}
            </button>
            )}
            <div className="flex items-center gap-2.5 rounded-full border border-emerald-200/60 bg-emerald-50/50 px-3 py-1.5">
              <Eye className="h-3.5 w-3.5 text-emerald-600" />
              <span className="text-[12px] font-semibold text-emerald-600">Monitoreo activo</span>
            </div>
          </div>
        </div>
      </div>

      {tab === "staff" ? <MonitorStaff /> : (
      <div className="p-4 space-y-3 md:p-8" aria-busy={loading}>
        {loading && (
          <div role="status" aria-label="Cargando conversaciones">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="mb-3 last:mb-0">
                <MonitorRowSkeleton delay={i * 0.05} />
              </div>
            ))}
          </div>
        )}

        {!loading && convos.length === 0 && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex flex-col items-center py-32">
            <div className="flex h-14 w-14 items-center justify-center rounded-lg border border-emerald-500/15 bg-emerald-500/5">
              <Shield className="h-6 w-6 text-emerald-500" strokeWidth={1.5} />
            </div>
            <h3 className="mt-6 text-[16px] font-semibold text-[#0a0a0a]">Todo en orden</h3>
            <p className="mt-1.5 text-[14px] text-[#999]">No hay conversaciones activas</p>
          </motion.div>
        )}

        {convos.map((c, i) => (
          <motion.div
            key={c.session_id}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: i * 0.03, ease }}
          >
            <Link
              href={`/dashboard/transcript/${encodeURIComponent(c.session_id)}`}
              role="article"
              aria-label={`Abrir conversación de ${c.client_name || "cliente sin nombre"}${c.destino ? ` para ${c.destino}` : ""}, ${c.msg_count} mensajes, etapa ${stageLabels[c.stage]?.label || c.stage}`}
              className={cn(
                "block rounded-lg border bg-white transition-colors",
                c.flags.length > 0 ? "border-amber-300/60 hover:border-amber-400" : "border-[#e5e7eb] hover:border-[#635bff]/30"
              )}
            >
              <div className="flex items-center gap-4 px-5 py-4">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-emerald-500/10 text-[13px] font-bold text-emerald-700">
                  {(c.client_name || "?")[0].toUpperCase()}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <p className="text-[15px] font-semibold text-[#0a0a0a]">{c.client_name || "Cliente"}</p>
                    {c.flags.map((f, fi) => (
                      <span key={fi} className="rounded-full bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold text-amber-600">
                        {f.label}
                      </span>
                    ))}
                  </div>
                  <p className="text-[13px] text-[#999]">
                    {c.destino || "Sin destino"} · {c.msg_count} mensajes
                    <span className={cn("ml-2", c.channel === "WhatsApp" ? "text-emerald-500" : "text-gray-400")}>
                      {c.channel}
                    </span>
                  </p>
                </div>
                <span className={cn(
                  "shrink-0 rounded-full px-2.5 py-0.5 text-[10px] font-semibold",
                  stageLabels[c.stage]?.color || "bg-gray-100 text-gray-500"
                )}>
                  {stageLabels[c.stage]?.label || c.stage}
                </span>
                <button
                  type="button"
                  onClick={(e) => { e.preventDefault(); e.stopPropagation(); handleArchive(c.session_id, !!c.archived); }}
                  disabled={busyId === c.session_id}
                  className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-[#999] transition-colors hover:bg-black/[0.04] hover:text-[#444] disabled:opacity-40"
                  title={c.archived ? "Restaurar" : "Archivar"}
                  aria-label={c.archived ? "Restaurar conversación" : "Archivar conversación"}
                >
                  {c.archived
                    ? <ArchiveRestore className="h-3.5 w-3.5" />
                    : <Archive className="h-3.5 w-3.5" />}
                </button>
                {isAdmin && (
                  <button
                    type="button"
                    onClick={(e) => { e.preventDefault(); e.stopPropagation(); handleDelete(c.session_id); }}
                    disabled={busyId === c.session_id}
                    className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-[#999] transition-colors hover:bg-red-50 hover:text-red-600 disabled:opacity-40"
                    title="Eliminar (solo admin — borra la memoria del bot)"
                    aria-label="Eliminar conversación"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>

              {/* Preview messages */}
              {c.preview.length > 0 && (
                <div className="border-t border-black/[0.03] px-5 py-3 space-y-1.5">
                  {c.preview.slice(-2).map((m, mi) => (
                    <div key={mi} className="flex gap-2 text-[13px]">
                      <span className={cn("shrink-0 font-semibold", m.role === "user" ? "text-[#635bff]" : "text-[#999]")}>
                        {m.role === "user" ? "Cliente:" : "Bot:"}
                      </span>
                      <span className="truncate text-[#666]">{m.content}</span>
                    </div>
                  ))}
                </div>
              )}
            </Link>
          </motion.div>
        ))}
      </div>
      )}
    </div>
    </PageTransition>
  );
}
