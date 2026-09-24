"use client";

import { useEffect, useState, useRef, useCallback } from "react";
import { useParams } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import { getTranscript, sendReply, updateStatus, getSearchSnapshot } from "@/lib/api";
import {
  ArrowLeft,
  Send,
  Loader2,
  User,
  Bot,
  Shield,
  Phone,
  Globe,
  ChevronDown,
  ChevronUp,
  Sparkles,
  History as HistoryIcon,
  Clock,
  X,
  Plane,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { AnimatedGradient } from "@/components/animated-gradient";
import { PageTransition } from "@/components/page-transition";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import Link from "next/link";

const ease = [0.23, 1, 0.32, 1] as const;

interface Message {
  role: string;
  content: string;
  ts?: string;
}

interface SearchHistoryItem {
  idx: number;
  ts: string;
  destino: string;
  fecha_ida: string;
  fecha_vuelta: string;
  total_ranked?: number;
  total_raw?: number;
  search_time_seconds?: number;
  providers_searched: string[];
  cheapest_total: number | null;
}

interface TranscriptData {
  session_id: string;
  lead_status: string;
  client_name: string;
  destino: string;
  whatsapp_number: string;
  channel: string;
  messages: Message[];
  search_history?: SearchHistoryItem[];
}

const statusOptions = [
  { value: "nuevo", label: "Nuevo", color: "bg-amber-500/10 text-amber-600 border-amber-200/40" },
  { value: "cotizado", label: "Cotizado", color: "bg-blue-500/10 text-blue-600 border-blue-200/40" },
  { value: "reservado", label: "Reservado", color: "bg-emerald-500/10 text-emerald-600 border-emerald-200/40" },
  { value: "perdido", label: "Perdido", color: "bg-red-500/10 text-red-500 border-red-200/40" },
];

// Quick replies grouped by stage of the sales conversation. The agent
// can scan a section and pick the line that matches where the customer
// currently is. Tone matches the system prompt: warm, direct, WhatsApp-y.
// Quick-reply groups carry a `stage` so the drawer can surface only
// the section that matches where the conversation currently is. The
// "Seguimiento amable" group is always shown as a fallback when nothing
// else fits (e.g. on a brand-new conversation with no quote yet).
type QuickReplyStage = "preparing" | "sent" | "closing" | "followup";
const quickReplyGroups: Array<{ label: string; stage: QuickReplyStage; tone: "amber" | "rose" | "emerald" | "fuchsia"; replies: string[] }> = [
  {
    label: "Mientras preparo la cotización",
    stage: "preparing",
    tone: "amber",
    replies: [
      "Estoy revisando disponibilidad con varios proveedores, te confirmo en breve.",
      "Ya tengo dos opciones interesantes para ti, déjame validar precios y te las paso.",
      "Estoy pidiéndole al hotel un upgrade, dame unos minutos.",
    ],
  },
  {
    label: "Después de enviar la cotización",
    stage: "sent",
    tone: "rose",
    replies: [
      "¿Qué te parecieron las opciones que te envié?",
      "Ese hotel tiene excelentes reseñas, los huéspedes destacan el servicio y la ubicación.",
      "Si prefieres algo más económico o de mayor categoría, dímelo y lo busco.",
    ],
  },
  {
    label: "Cierre de venta",
    stage: "closing",
    tone: "emerald",
    replies: [
      "Las opciones están sujetas a disponibilidad, ¿te animas a apartarla hoy?",
      "Te comparto los métodos de pago.",
    ],
  },
  {
    label: "Seguimiento amable",
    stage: "followup",
    tone: "fuchsia",
    replies: [
      "Solo paso a saludarte, ¿hay algo más en lo que te pueda ayudar con tu viaje?",
      "Si necesitas tiempo para decidir, no hay problema. Quedo atento por aquí.",
    ],
  },
];

const toneStyles: Record<"amber" | "rose" | "emerald" | "fuchsia", { chip: string; label: string }> = {
  amber:    { chip: "border-amber-200   bg-amber-50/80   text-amber-800   hover:bg-amber-100",   label: "text-amber-700"   },
  rose:     { chip: "border-rose-200    bg-rose-50/80    text-rose-800    hover:bg-rose-100",    label: "text-rose-700"    },
  emerald:  { chip: "border-emerald-200 bg-emerald-50/80 text-emerald-800 hover:bg-emerald-100", label: "text-emerald-700" },
  fuchsia:  { chip: "border-fuchsia-200 bg-fuchsia-50/80 text-fuchsia-800 hover:bg-fuchsia-100", label: "text-fuchsia-700" },
};

export default function TranscriptPage() {
  const params = useParams();
  const id = params.id as string;
  const [data, setData] = useState<TranscriptData | null>(null);
  const [loading, setLoading] = useState(true);
  const [reply, setReply] = useState("");
  const [sending, setSending] = useState(false);
  const [replyError, setReplyError] = useState("");
  // Quick-replies drawer is closed by default — opens like a curtain
  // when the agent wants to peek at the suggested phrases. Persisted
  // in localStorage so it remembers the agent's preference between
  // page loads on the same machine.
  const [quickRepliesOpen, setQuickRepliesOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  // Snapshot modal state. `snapshotIdx` is the history entry the
  // agent clicked "Ver detalle" on; `snapshot` is the fetched full
  // payload. Closed when snapshotIdx === null.
  const [snapshotIdx, setSnapshotIdx] = useState<number | null>(null);
  const [snapshot, setSnapshot] = useState<{
    ts?: string;
    quote_request?: { destino?: string; fecha_ida?: string; fecha_vuelta?: string; adultos?: number; ninos?: number };
    supplier_results?: Array<Record<string, unknown>>;
    supplier_stats?: Record<string, unknown>;
  } | null>(null);
  const [snapshotLoading, setSnapshotLoading] = useState(false);
  const chatEndRef = useRef<HTMLDivElement>(null);

  const openSnapshot = useCallback(async (idx: number) => {
    setSnapshotIdx(idx);
    setSnapshot(null);
    setSnapshotLoading(true);
    try {
      const s = await getSearchSnapshot(id, idx);
      setSnapshot(s);
    } catch (e) {
      console.error(e);
    } finally {
      setSnapshotLoading(false);
    }
  }, [id]);
  const closeSnapshot = useCallback(() => {
    setSnapshotIdx(null);
    setSnapshot(null);
  }, []);

  // ESC to close the modal
  useEffect(() => {
    if (snapshotIdx === null) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") closeSnapshot(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [snapshotIdx, closeSnapshot]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const saved = window.localStorage.getItem("voyage:quickRepliesOpen");
    if (saved === "1") setQuickRepliesOpen(true);
  }, []);

  function toggleQuickReplies() {
    setQuickRepliesOpen((v) => {
      const next = !v;
      try {
        window.localStorage.setItem("voyage:quickRepliesOpen", next ? "1" : "0");
      } catch { /* quota — ignore */ }
      return next;
    });
  }

  // Wrapped in useCallback so the useEffect dependency array can include
  // it without re-creating it on every render (which would cause a poll
  // loop). Lets us drop the eslint exhaustive-deps warning cleanly.
  const load = useCallback(async () => {
    try {
      const d = await getTranscript(id);
      setData(d);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    load();
    // Poll every 5s so new client replies, agent-sent quotations, and
    // freshly-scraped supplier results surface without a manual reload.
    // Stops while the browser tab is hidden (no point hammering the
    // backend when the agent isn't looking), resumes on visibilitychange.
    let timer: number | null = null;
    const schedule = () => {
      if (document.visibilityState === "hidden") return;
      timer = window.setTimeout(async () => {
        await load();
        schedule();
      }, 5000);
    };
    schedule();
    const onVis = () => {
      if (document.visibilityState !== "hidden") {
        load();
        if (timer != null) window.clearTimeout(timer);
        schedule();
      }
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      if (timer != null) window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [load]);

  // Auto-scroll to bottom only when the user is already near the bottom —
  // otherwise a 5s poll while they're reading older messages would yank
  // them back down and make scrolling up impossible.
  const prevMsgCountRef = useRef(0);
  useEffect(() => {
    const count = data?.messages?.length ?? 0;
    const grew = count > prevMsgCountRef.current;
    prevMsgCountRef.current = count;
    if (!grew) return;
    const nearBottom =
      window.innerHeight + window.scrollY >=
      document.documentElement.scrollHeight - 200;
    if (nearBottom) {
      chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [data?.messages]);

  async function handleSendReply() {
    if (!reply.trim() || !data) return;
    setSending(true);
    setReplyError("");
    try {
      const res = await sendReply(id, reply.trim());
      if (res.error) {
        setReplyError(res.error);
      } else {
        setReply("");
        load();
      }
    } catch {
      setReplyError("Error al enviar");
    } finally {
      setSending(false);
    }
  }

  async function handleStatusChange(status: string) {
    if (!data) return;
    await updateStatus(id, status);
    setData({ ...data, lead_status: status });
  }

  function formatTime(ts?: string) {
    if (!ts) return "";
    try {
      const d = new Date(ts);
      return d.toLocaleTimeString("es-MX", { hour: "2-digit", minute: "2-digit" });
    } catch {
      return "";
    }
  }

  return (
    <PageTransition>
      <div className="flex min-h-screen flex-col">
        <AnimatedGradient variant="default" intensity="soft" />

        {/* Header */}
        <div
          className="sticky top-0 z-30 border-b border-white/60 px-6 py-4 backdrop-blur-2xl"
          style={{ background: "rgba(250,250,250,0.7)" }}
        >
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-4">
              <Link
                href="/dashboard/pendientes"
                className="flex h-8 w-8 items-center justify-center rounded-lg transition-colors duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] hover:bg-black/[0.04]"
                aria-label="Volver a pendientes"
              >
                <ArrowLeft className="h-4 w-4 text-[#888]" />
              </Link>
              {data && (
                <div className="flex items-center gap-3">
                  <div
                    className="flex h-10 w-10 items-center justify-center rounded-full text-[14px] font-bold text-white"
                    style={{
                      background: "linear-gradient(135deg, #f59e0b 0%, #f43f5e 50%, #c026d3 100%)",
                      boxShadow: "0 2px 8px rgba(244,63,94,0.3)",
                    }}
                  >
                    {(data.client_name || "?")[0].toUpperCase()}
                  </div>
                  <div>
                    <h1 className="text-[16px] font-semibold text-[#0a0a0a]">
                      {data.client_name || "Cliente"}
                    </h1>
                    <div className="flex items-center gap-2 text-[13px] text-[#999]">
                      {data.channel === "WhatsApp" ? (
                        <Phone className="h-3 w-3 text-emerald-500" />
                      ) : (
                        <Globe className="h-3 w-3 text-[#635bff]" />
                      )}
                      <span>{data.destino || "Sin destino"}</span>
                      {data.whatsapp_number && (
                        <span className="text-[#ccc]">· {data.whatsapp_number}</span>
                      )}
                    </div>
                  </div>
                </div>
              )}
            </div>

            {/* Status selector */}
            {data && (
              <div className="flex items-center gap-2">
                {statusOptions.map((s) => (
                  <button
                    key={s.value}
                    onClick={() => handleStatusChange(s.value)}
                    className={cn(
                      "rounded-full border px-3 py-1 text-[12px] font-semibold transition-all duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]",
                      data.lead_status === s.value
                        ? s.color
                        : "border-transparent text-[#ccc] hover:text-[#888]"
                    )}
                    aria-label={`Cambiar estado a ${s.label}`}
                    aria-pressed={data.lead_status === s.value}
                  >
                    {s.label}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Prior searches — always rendered for conversations (with an
            empty-state when there's no history yet) so the agent
            always knows where to look. Server caps the array at 10
            most recent. */}
        {data && (data.search_history?.length ?? 0) === 0 && (
          <div className="sticky top-[73px] z-20 border-b border-[#eee] bg-[#f7f7f7]">
            <div className="flex items-center gap-2 px-6 py-2.5 text-[12px] font-semibold uppercase tracking-[0.08em] text-[#999]">
              <HistoryIcon className="h-3.5 w-3.5" />
              Sin búsquedas guardadas para esta conversación
            </div>
          </div>
        )}
        {data && (data.search_history?.length ?? 0) > 0 && (
          <div className={`relative sticky top-[73px] border-b border-rose-100/60 bg-white/85 backdrop-blur-xl ${historyOpen ? "z-40" : "z-20"}`}>
            <button
              type="button"
              onClick={() => setHistoryOpen((v) => !v)}
              aria-expanded={historyOpen}
              aria-controls="search-history-panel"
              className="flex w-full cursor-pointer items-center justify-between gap-2 px-6 py-3 text-[12px] font-semibold uppercase tracking-[0.08em] text-rose-700 transition-colors hover:bg-white/40"
            >
              <span className="flex items-center gap-2">
                <HistoryIcon className="h-4 w-4" />
                Búsquedas anteriores
                <span className="rounded-full bg-gradient-to-br from-amber-500 via-rose-500 to-fuchsia-600 px-2 py-0.5 text-[10px] font-bold text-white shadow-sm">
                  {data.search_history!.length}
                </span>
              </span>
              <ChevronDown className={`h-3.5 w-3.5 transition-transform ${historyOpen ? "rotate-180" : ""}`} />
            </button>
            {historyOpen && (
              <div
                id="search-history-panel"
                className="absolute left-0 right-0 top-full max-h-[60vh] overflow-y-auto border-b border-[#eee] bg-white px-6 py-4 shadow-lg"
              >
                <ul className="space-y-2">
                  {[...(data.search_history || [])].reverse().map((snap) => (
                    <li
                      key={snap.idx}
                      className="flex items-center justify-between gap-4 rounded-lg border border-rose-100/60 bg-gradient-to-r from-amber-50/40 via-white to-fuchsia-50/40 px-4 py-2.5 transition-colors hover:border-rose-200 hover:from-amber-50/80 hover:to-fuchsia-50/80"
                    >
                      <div className="flex min-w-0 items-center gap-3">
                        <Clock className="h-3.5 w-3.5 shrink-0 text-[#bbb]" />
                        <div className="min-w-0">
                          <p className="text-[13px] font-semibold text-[#0a0a0a]">
                            {snap.destino || "Sin destino"}
                            {snap.fecha_ida && (
                              <span className="font-normal text-[#888]">
                                {" · "}
                                {snap.fecha_ida}
                                {snap.fecha_vuelta ? ` → ${snap.fecha_vuelta}` : ""}
                              </span>
                            )}
                          </p>
                          <p className="text-[11px] text-[#888]">
                            {snap.ts
                              ? new Date(snap.ts).toLocaleString("es-MX", {
                                  month: "short",
                                  day: "numeric",
                                  hour: "2-digit",
                                  minute: "2-digit",
                                })
                              : "—"}
                            {snap.total_ranked != null && ` · ${snap.total_ranked} opciones`}
                            {snap.total_raw != null && ` (${snap.total_raw} raw)`}
                            {snap.search_time_seconds != null &&
                              ` · ${snap.search_time_seconds.toFixed(0)}s`}
                          </p>
                        </div>
                      </div>
                      <div className="flex shrink-0 items-center gap-3">
                        <div className="text-right">
                          {snap.cheapest_total != null ? (
                            <p className="bg-gradient-to-r from-amber-600 via-rose-500 to-fuchsia-600 bg-clip-text text-[12px] font-bold text-transparent">
                              desde ${Math.round(snap.cheapest_total).toLocaleString("es-MX")}
                            </p>
                          ) : (
                            <p className="text-[11px] text-[#bbb]">sin opciones</p>
                          )}
                          {snap.providers_searched.length > 0 && (
                            <p className="text-[10px] text-[#999]">
                              {snap.providers_searched.join(" · ")}
                            </p>
                          )}
                        </div>
                        <button
                          type="button"
                          onClick={() => openSnapshot(snap.idx)}
                          className="rounded-md bg-gradient-to-br from-amber-500 via-rose-500 to-fuchsia-600 px-2.5 py-1 text-[11px] font-semibold text-white shadow-sm transition-shadow hover:shadow-md"
                          aria-label={`Ver detalle de búsqueda del ${snap.ts || ""}`}
                        >
                          Ver detalle
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {/* Quick replies — collapsible drawer. Closed by default so the
            chat takes the full visible area; opens like a curtain when
            the agent wants to peek at suggested phrases. State persists
            in localStorage. */}
        {data && data.channel === "WhatsApp" && (
          <div
            className="sticky top-[113px] z-20 border-b border-white/40 backdrop-blur-xl"
            style={{ background: "rgba(250,250,250,0.55)" }}
          >
            <button
              type="button"
              onClick={toggleQuickReplies}
              aria-expanded={quickRepliesOpen}
              aria-controls="quick-replies-drawer"
              className="flex w-full items-center justify-between gap-2 px-6 py-2 text-[12px] font-semibold uppercase tracking-[0.08em] text-rose-700 transition-colors hover:text-rose-800"
            >
              <span className="flex items-center gap-2">
                <Sparkles className="h-3 w-3" />
                Respuestas sugeridas
              </span>
              {quickRepliesOpen
                ? <ChevronUp className="h-3.5 w-3.5" />
                : <ChevronDown className="h-3.5 w-3.5" />}
            </button>
            <AnimatePresence initial={false}>
              {quickRepliesOpen && (
                <motion.div
                  id="quick-replies-drawer"
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  transition={{ duration: 0.25, ease: [0.23, 1, 0.32, 1] }}
                  className="overflow-hidden"
                >
                  <div className="space-y-3 px-6 pb-3">
                    {(() => {
                      // Pick the stages that match the current lead
                      // status. This keeps the drawer focused on replies
                      // the agent actually needs right now instead of
                      // dumping all 10 suggestions on them every time.
                      const status = data?.lead_status || "";
                      const stageMap: Record<string, QuickReplyStage[]> = {
                        nuevo: ["preparing"],
                        cotizado: ["sent", "closing"],
                        reservado: ["followup"],
                        perdido: ["followup"],
                      };
                      const relevant = stageMap[status] || ["followup"];
                      const visible = quickReplyGroups.filter((g) => relevant.includes(g.stage));
                      return visible.map((group) => {
                        const styles = toneStyles[group.tone];
                        return (
                          <div key={group.label}>
                            <p className={`mb-1.5 text-[10px] font-semibold uppercase tracking-[0.08em] ${styles.label}`}>
                              {group.label}
                            </p>
                            <div className="flex flex-wrap gap-2">
                              {group.replies.map((qr) => (
                                <button
                                  key={qr}
                                  type="button"
                                  onClick={() => setReply(qr)}
                                  className={`rounded-full border px-3 py-1.5 text-[12px] font-medium transition-all duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] ${styles.chip}`}
                                >
                                  {qr}
                                </button>
                              ))}
                            </div>
                          </div>
                        );
                      });
                    })()}
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        )}

        {/* Messages */}
        <div className="flex-1 overflow-y-auto p-6" role="log" aria-label="Conversación">
          {loading && (
            <div className="flex items-center justify-center py-32">
              <Loader2 className="h-6 w-6 animate-spin text-[#ccc]" />
            </div>
          )}

          <div className="mx-auto max-w-2xl space-y-3">
            <AnimatePresence>
              {data?.messages.map((msg, i) => {
                const isUser = msg.role === "user";
                const isAgent = msg.content.startsWith("[AGENTE]");
                const isSystem = msg.content.startsWith("[SISTEMA");
                let content = isAgent ? msg.content.replace("[AGENTE] ", "") : msg.content;

                // Back-compat: quotations sent before 2026-04-22 were
                // bundled as one [SISTEMA: Se le envió esta cotización al
                // cliente:]\n<quotation>\n\n[INSTRUCCIÓN CRÍTICA: …]
                // assistant message, which the isSystem filter below hid
                // entirely. Detect that specific shape, unwrap the body,
                // and render it as a visible quotation bubble so old
                // threads show the options the client actually received.
                const oldQuoteMatch = isSystem
                  ? msg.content.match(/^\[SISTEMA: Se le envió esta cotización al cliente:\]\n([\s\S]*?)(?:\n*\[INSTRUCCIÓN CRÍTICA:[\s\S]*)?$/)
                  : null;
                if (oldQuoteMatch) {
                  content = oldQuoteMatch[1].trim();
                } else if (isSystem) {
                  return null;
                }

                return (
                  <motion.div
                    key={i}
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: Math.min(i * 0.02, 0.5), ease }}
                    className={cn(
                      "flex gap-3",
                      isUser ? "justify-end" : "justify-start"
                    )}
                  >
                    {!isUser && (
                      <div className={cn(
                        "flex h-7 w-7 shrink-0 items-center justify-center rounded-full",
                        isAgent
                          ? "bg-amber-100"
                          : "bg-[#635bff]/10"
                      )}>
                        {isAgent ? (
                          <Shield className="h-3.5 w-3.5 text-amber-600" />
                        ) : (
                          <Bot className="h-3.5 w-3.5 text-[#635bff]" />
                        )}
                      </div>
                    )}

                    <div
                      className={cn(
                        "max-w-[75%] rounded-lg px-4 py-2.5 text-[14px] leading-relaxed",
                        isUser
                          ? "bg-[#0a0a0a] text-white"
                          : isAgent
                          ? "border border-amber-200/40 bg-amber-50/50 text-[#333]"
                          : "border border-[#e5e7eb] bg-white text-[#333]",
                        isUser ? "rounded-br-md" : "rounded-bl-md"
                      )}
                      style={
                        !isUser
                          ? { boxShadow: "0 1px 3px rgba(0,0,0,0.02)" }
                          : undefined
                      }
                    >
                      {isAgent && (
                        <p className="mb-1 text-[10px] font-semibold uppercase tracking-[0.1em] text-amber-500">
                          Agente
                        </p>
                      )}
                      <p className="whitespace-pre-wrap">{content}</p>
                      {msg.ts && (
                        <p className={cn(
                          "mt-1 text-[10px]",
                          isUser ? "text-white/40" : "text-[#ccc]"
                        )}>
                          {formatTime(msg.ts)}
                        </p>
                      )}
                    </div>

                    {isUser && (
                      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[#0a0a0a]">
                        <User className="h-3.5 w-3.5 text-white" />
                      </div>
                    )}
                  </motion.div>
                );
              })}
            </AnimatePresence>
            <div ref={chatEndRef} />
          </div>
        </div>

        {/* Reply bar */}
        {data && data.channel === "WhatsApp" && (
          <div
            className="sticky bottom-0 border-t border-white/60 px-6 py-4 backdrop-blur-2xl"
            style={{ background: "rgba(250,250,250,0.8)" }}
          >
            {replyError && (
              <p className="mb-2 text-[13px] text-red-500">{replyError}</p>
            )}
            <div className="mx-auto flex w-full max-w-4xl gap-3">
              <Input
                value={reply}
                onChange={(e) => setReply(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && handleSendReply()}
                placeholder="Escribe un mensaje…"
                className="!h-20 flex-1 rounded-3xl border-black/[0.08] bg-white/90 px-7 !text-[17px] shadow-sm backdrop-blur-sm transition-all duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] focus-visible:border-rose-400/40 focus-visible:ring-rose-300/20 placeholder:text-[#b0b0b0]"
                disabled={sending}
                aria-label="Mensaje de respuesta"
              />
              <Button
                onClick={handleSendReply}
                disabled={sending || !reply.trim()}
                className="h-20 w-20 rounded-3xl p-0"
                style={{
                  background: "linear-gradient(135deg, #f59e0b 0%, #f43f5e 50%, #c026d3 100%)",
                  boxShadow: "0 2px 8px rgba(244,63,94,0.3)",
                }}
                aria-label="Enviar respuesta"
              >
                {sending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Send className="h-4 w-4" />
                )}
              </Button>
            </div>
          </div>
        )}
      </div>

      {/* Historical snapshot modal — opens when the agent clicks
          "Ver detalle" on any prior search. Full-screen overlay with
          the captured supplier_results rendered read-only so the
          agent can review what the client was shown at that moment
          without re-scraping. ESC closes. */}
      <AnimatePresence>
        {snapshotIdx !== null && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"
            onClick={closeSnapshot}
          >
            <motion.div
              initial={{ opacity: 0, scale: 0.96 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.96 }}
              transition={{ duration: 0.15 }}
              className="flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl bg-white shadow-[var(--elev-2)]"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-start justify-between gap-4 border-b border-[#eee] px-6 py-4">
                <div className="min-w-0">
                  <p className="bg-gradient-to-r from-amber-600 via-rose-500 to-fuchsia-600 bg-clip-text text-[11px] font-semibold uppercase tracking-[0.1em] text-transparent">
                    Búsqueda anterior
                  </p>
                  <h2 className="mt-1 text-[16px] font-semibold text-[#0a0a0a]">
                    {snapshot?.quote_request?.destino || "Sin destino"}
                    {snapshot?.quote_request?.fecha_ida && (
                      <span className="ml-2 text-[13px] font-normal text-[#888]">
                        {snapshot.quote_request.fecha_ida}
                        {snapshot.quote_request.fecha_vuelta
                          ? ` → ${snapshot.quote_request.fecha_vuelta}`
                          : ""}
                      </span>
                    )}
                  </h2>
                  <p className="mt-0.5 text-[12px] text-[#888]">
                    {snapshot?.ts
                      ? new Date(snapshot.ts).toLocaleString("es-MX", {
                          day: "numeric", month: "short", year: "numeric",
                          hour: "2-digit", minute: "2-digit",
                        })
                      : "—"}
                    {snapshot?.supplier_results && (
                      <span> · {snapshot.supplier_results.length} opciones</span>
                    )}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={closeSnapshot}
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-[#888] transition-colors hover:bg-[#f7f7f7]"
                  aria-label="Cerrar"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto px-6 py-4">
                {snapshotLoading && (
                  <div className="flex items-center justify-center py-16 text-[#aaa]">
                    <Loader2 className="h-5 w-5 animate-spin" />
                  </div>
                )}
                {!snapshotLoading && snapshot && (
                  <ul className="space-y-3">
                    {(snapshot.supplier_results || []).map((r, i) => {
                      const opt = r as Record<string, unknown>;
                      const name = String(opt.hotel_name || "—");
                      const supplier = String(opt.supplier || "");
                      const board = String(opt.board || "");
                      const stars = Number(opt.stars || 0);
                      const nights = Number(opt.nights || 0);
                      const priceTotal = Number(opt.price_total || 0);
                      const flights = (opt.flight_details as Array<Record<string, unknown>> | undefined) || [];
                      const originMismatch = !!opt.origin_mismatch;
                      const returnMismatch = !!opt.return_mismatch;
                      const returnPredawn = !!opt.return_predawn;
                      const noPackage = !!opt.no_package_available;
                      const priceApprox = !!opt.price_approximate;
                      return (
                        <li
                          key={i}
                          className="rounded-xl bg-white px-4 py-3 shadow-[var(--elev-0)]"
                        >
                          <div className="flex items-center gap-3">
                            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-amber-500 via-rose-500 to-fuchsia-600 text-[11px] font-bold text-white shadow-sm">
                              {i + 1}
                            </span>
                            <div className="min-w-0 flex-1">
                              <div className="flex items-center gap-1.5">
                                <p className="truncate text-[13px] font-semibold text-[#0a0a0a]">{name}</p>
                                {stars > 0 && (
                                  <span className="shrink-0 text-[9px] text-amber-500">
                                    {"★".repeat(stars)}
                                  </span>
                                )}
                              </div>
                              <p className="text-[11px] text-[#555]">
                                <span className="font-semibold text-rose-600">{supplier}</span>
                                {board && <span> · <span className="font-semibold">{board}</span></span>}
                                {nights ? <span className="text-[#888]"> · {nights} noches</span> : null}
                              </p>
                            </div>
                            <div className="shrink-0 text-right">
                              <p className="text-[14px] font-bold text-[#0a0a0a]">
                                ${Math.round(priceTotal).toLocaleString("es-MX")}
                                <span className="text-[9px] font-medium text-[#888]"> total</span>
                              </p>
                            </div>
                          </div>
                          {flights.length > 0 && (
                            <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-[#555]">
                              {flights.map((leg, li) => {
                                const dir = String(leg.direction || "");
                                const dep = String(leg.departure_airport || "");
                                const arr = String(leg.arrival_airport || "");
                                const dt = String(leg.departure_time || "");
                                const at = String(leg.arrival_time || "");
                                const airline = String(leg.airline || "");
                                const arrow = dir.startsWith("vuelta") || dir.startsWith("regreso") ? "↩" : "✈";
                                return (
                                  <span
                                    key={li}
                                    className="inline-flex items-center gap-1.5 rounded-md bg-[#f7f7f7] px-2 py-1"
                                  >
                                    <Plane className="h-2.5 w-2.5 text-[#888]" />
                                    <span className="font-semibold">{arrow} {dir || "—"}</span>
                                    <span>{dep}→{arr}</span>
                                    {dt && at && <span className="text-[#888]">{dt}–{at}</span>}
                                    {airline && <span className="text-[#888]">· {airline}</span>}
                                  </span>
                                );
                              })}
                            </div>
                          )}
                          {(originMismatch || returnMismatch || returnPredawn || noPackage || priceApprox) && (
                            <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[10px] font-medium">
                              {originMismatch && <span className="text-amber-700">⚠ Vuelo no sale de AICM</span>}
                              {returnMismatch && <span className="text-amber-700">⚠ Vuelo no regresa a AICM</span>}
                              {returnPredawn && <span className="text-amber-700">⚠ Regreso fuera de horario civil</span>}
                              {noPackage && <span className="text-rose-700">⚠ Sin paquete con vuelo</span>}
                              {priceApprox && <span className="text-amber-700">⚠ Precio aproximado</span>}
                            </div>
                          )}
                        </li>
                      );
                    })}
                    {(!snapshot.supplier_results || snapshot.supplier_results.length === 0) && (
                      <li className="py-12 text-center text-[13px] text-[#aaa]">
                        Esta búsqueda no devolvió opciones.
                      </li>
                    )}
                  </ul>
                )}
              </div>

              <div className="flex items-center justify-between gap-3 border-t border-[#eee] bg-[#fafafa] px-6 py-3">
                <p className="text-[11px] text-[#888]">
                  Vista de solo lectura — estos datos son los del scrape en ese momento.
                </p>
                <button
                  type="button"
                  onClick={closeSnapshot}
                  className="rounded-md bg-white px-3 py-1.5 text-[12px] font-semibold text-[#555] shadow-[var(--elev-0)] transition-colors hover:bg-[#f7f7f7]"
                >
                  Cerrar
                </button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </PageTransition>
  );
}

