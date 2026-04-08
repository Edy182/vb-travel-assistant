"use client";

import { useEffect, useState, useRef, useCallback } from "react";
import { useParams } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import { getTranscript, sendReply, updateStatus } from "@/lib/api";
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

interface TranscriptData {
  session_id: string;
  lead_status: string;
  client_name: string;
  destino: string;
  whatsapp_number: string;
  channel: string;
  messages: Message[];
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
const quickReplyGroups: Array<{ label: string; replies: string[] }> = [
  {
    label: "Mientras preparo la cotización",
    replies: [
      "Estoy revisando disponibilidad con varios proveedores, te confirmo en breve.",
      "Ya tengo dos opciones interesantes para ti, déjame validar precios y te las paso.",
      "Estoy pidiéndole al hotel un upgrade, dame unos minutos.",
    ],
  },
  {
    label: "Después de enviar la cotización",
    replies: [
      "¿Qué te parecieron las opciones que te envié?",
      "Ese hotel tiene excelentes reseñas, los huéspedes destacan el servicio y la ubicación.",
      "Si prefieres algo más económico o de mayor categoría, dímelo y lo busco.",
    ],
  },
  {
    label: "Cierre de venta",
    replies: [
      "Las opciones están sujetas a disponibilidad, ¿te animas a apartarla hoy?",
      "Te comparto los métodos de pago.",
    ],
  },
  {
    label: "Seguimiento amable",
    replies: [
      "Solo paso a saludarte, ¿hay algo más en lo que te pueda ayudar con tu viaje?",
      "Si necesitas tiempo para decidir, no hay problema. Quedo atento por aquí.",
    ],
  },
];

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
  const chatEndRef = useRef<HTMLDivElement>(null);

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
  }, [load]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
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
                href="/dashboard"
                className="flex h-8 w-8 items-center justify-center rounded-lg transition-colors duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] hover:bg-black/[0.04]"
                aria-label="Volver al panel"
              >
                <ArrowLeft className="h-4 w-4 text-[#888]" />
              </Link>
              {data && (
                <div className="flex items-center gap-3">
                  <div
                    className="flex h-10 w-10 items-center justify-center rounded-full text-[13px] font-bold text-white"
                    style={{
                      background: "linear-gradient(135deg, #635bff 0%, #764ba2 100%)",
                      boxShadow: "0 2px 8px rgba(99,91,255,0.3)",
                    }}
                  >
                    {(data.client_name || "?")[0].toUpperCase()}
                  </div>
                  <div>
                    <h1 className="text-[16px] font-semibold text-[#0a0a0a]">
                      {data.client_name || "Cliente"}
                    </h1>
                    <div className="flex items-center gap-2 text-[12px] text-[#999]">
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
                      "rounded-full border px-3 py-1 text-[11px] font-semibold transition-all duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]",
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

        {/* Quick replies — collapsible drawer. Closed by default so the
            chat takes the full visible area; opens like a curtain when
            the agent wants to peek at suggested phrases. State persists
            in localStorage. */}
        {data && data.channel === "WhatsApp" && (
          <div
            className="sticky top-[73px] z-20 border-b border-white/40 backdrop-blur-xl"
            style={{ background: "rgba(250,250,250,0.55)" }}
          >
            <button
              type="button"
              onClick={toggleQuickReplies}
              aria-expanded={quickRepliesOpen}
              aria-controls="quick-replies-drawer"
              className="flex w-full items-center justify-between gap-2 px-6 py-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-[#888] transition-colors hover:text-[#635bff]"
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
                    {quickReplyGroups.map((group) => (
                      <div key={group.label}>
                        <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-[0.08em] text-[#bbb]">
                          {group.label}
                        </p>
                        <div className="flex flex-wrap gap-2">
                          {group.replies.map((qr) => (
                            <button
                              key={qr}
                              type="button"
                              onClick={() => setReply(qr)}
                              className="rounded-full border border-black/[0.06] bg-white/60 px-3 py-1.5 text-[11px] font-medium text-[#888] transition-all duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] hover:border-[#635bff]/20 hover:text-[#635bff]"
                            >
                              {qr}
                            </button>
                          ))}
                        </div>
                      </div>
                    ))}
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
                const content = isAgent ? msg.content.replace("[AGENTE] ", "") : msg.content;

                if (isSystem) return null;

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
                        "max-w-[75%] rounded-2xl px-4 py-2.5 text-[13px] leading-relaxed",
                        isUser
                          ? "bg-[#0a0a0a] text-white"
                          : isAgent
                          ? "border border-amber-200/40 bg-amber-50/50 text-[#333]"
                          : "border border-white/60 bg-white/70 text-[#333] backdrop-blur-sm",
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
              <p className="mb-2 text-[12px] text-red-500">{replyError}</p>
            )}
            <div className="mx-auto flex max-w-2xl gap-3">
              <Input
                value={reply}
                onChange={(e) => setReply(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && handleSendReply()}
                placeholder="Escribe un mensaje..."
                className="h-10 flex-1 rounded-xl border-black/[0.08] bg-white/80 text-[13px] backdrop-blur-sm transition-all duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] focus-visible:border-[#635bff]/30 focus-visible:ring-[#635bff]/10"
                disabled={sending}
                aria-label="Mensaje de respuesta"
              />
              <Button
                onClick={handleSendReply}
                disabled={sending || !reply.trim()}
                className="h-10 w-10 rounded-xl p-0"
                style={{
                  background: "linear-gradient(135deg, #635bff 0%, #764ba2 100%)",
                  boxShadow: "0 2px 6px rgba(99,91,255,0.25)",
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
    </PageTransition>
  );
}
