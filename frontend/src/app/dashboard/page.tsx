"use client";

import { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { getPendingQuotes, getNeedsAttention } from "@/lib/api";
import {
  Inbox,
  Users,
  Plane,
  AlertCircle,
  Star,
  Calendar,
  Sparkles,
  MessageSquare,
} from "lucide-react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { AnimatedGradient } from "@/components/animated-gradient";
import { QuoteCardSkeleton } from "@/components/shimmer-skeleton";
import { QuoteForm } from "@/components/quote-form";
import { PageTransition } from "@/components/page-transition";

interface QuoteRequest {
  destino: string;
  fecha_ida: string;
  fecha_vuelta: string;
  adultos: number;
  ninos: number;
  categoria_hotel: string;
  tipo: string;
  ciudad_salida: string;
  preferencias: string;
  nombre_cliente: string;
}

interface PendingQuote {
  session_id: string;
  quote_request: QuoteRequest;
  lead_status: string;
}

interface AttentionItem {
  session_id: string;
  client_name: string;
  reason: string;
  last_message: string;
  channel: string;
}

function formatDate(d: string) {
  if (!d) return "";
  const months = ["", "ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
  try {
    const [y, mo, da] = d.split("-").map(Number);
    return `${da} ${months[mo]} ${y}`;
  } catch {
    return d;
  }
}

const ease = [0.23, 1, 0.32, 1] as const;

export default function PendingQuotesPage() {
  const [quotes, setQuotes] = useState<PendingQuote[]>([]);
  const [attention, setAttention] = useState<AttentionItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function load() {
      try {
        const [q, a] = await Promise.all([getPendingQuotes(), getNeedsAttention()]);
        setQuotes(q);
        setAttention(a);
      } catch (e) {
        console.error(e);
      } finally {
        setLoading(false);
      }
    }
    load();
    const interval = setInterval(load, 5000);
    return () => clearInterval(interval);
  }, []);

  return (
    <PageTransition>
    <div className="min-h-screen">
      <AnimatedGradient variant="default" intensity="soft" />
      {/* Header — glassmorphic sticky */}
      <div
        className="sticky top-14 z-30 border-b border-white/60 px-4 py-4 backdrop-blur-2xl md:top-0 md:px-8 md:py-5"
        style={{
          background: "rgba(250,250,250,0.7)",
          boxShadow: "0 1px 3px rgba(0,0,0,0.02), inset 0 -1px 0 rgba(255,255,255,0.5)",
        }}
      >
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">
              Pendientes
            </h1>
            <p className="mt-0.5 text-[13px] text-[#888]">
              {loading
                ? "Cargando..."
                : quotes.length === 0
                ? "Sin solicitudes pendientes"
                : `${quotes.length} solicitud${quotes.length !== 1 ? "es" : ""} esperando precios`}
            </p>
          </div>
          <div className="flex items-center gap-2.5 rounded-full border border-emerald-200/60 bg-emerald-50/50 px-3 py-1.5">
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-500" />
            </span>
            <span className="text-[11px] font-semibold text-emerald-600">En vivo</span>
          </div>
        </div>
      </div>

      <div className="p-4 md:p-8">
        {/* Attention alerts */}
        <AnimatePresence>
          {attention.map((a) => (
            <motion.div
              key={a.session_id}
              initial={{ opacity: 0, y: -8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ ease }}
              className="mb-4"
            >
              <div
                className="flex items-center gap-4 rounded-xl border border-amber-200/40 px-5 py-4 backdrop-blur-xl"
                style={{ background: "rgba(255,251,235,0.6)" }}
              >
                <div
                  className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl"
                  style={{ background: "linear-gradient(135deg, #fbbf24 0%, #f59e0b 100%)", boxShadow: "0 2px 8px rgba(245,158,11,0.25)" }}
                >
                  <AlertCircle className="h-5 w-5 text-white" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-[14px] font-semibold text-[#0a0a0a]">{a.client_name}</p>
                  <p className="text-[13px] text-amber-700">{a.reason}</p>
                </div>
                <span className={cn(
                  "shrink-0 rounded-full px-3 py-1 text-[11px] font-semibold",
                  a.channel === "WhatsApp" ? "bg-emerald-500/10 text-emerald-600" : "bg-gray-100 text-gray-500"
                )}>
                  {a.channel}
                </span>
              </div>
            </motion.div>
          ))}
        </AnimatePresence>

        {/* Loading skeletons with shimmer */}
        {loading && (
          <div className="space-y-4">
            {[0, 1, 2].map((i) => (
              <QuoteCardSkeleton key={i} delay={i * 0.05} />
            ))}
          </div>
        )}

        {/* Empty state */}
        {!loading && quotes.length === 0 && (
          <motion.div
            initial={{ opacity: 0, scale: 0.96 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ duration: 0.5, ease }}
            className="flex flex-col items-center justify-center py-32"
            role="status"
            aria-label="Sin cotizaciones pendientes"
          >
            <div
              className="flex h-16 w-16 items-center justify-center rounded-2xl"
              style={{
                background: "linear-gradient(135deg, rgba(99,91,255,0.08) 0%, rgba(118,75,162,0.06) 100%)",
                boxShadow: "0 0 0 1px rgba(99,91,255,0.08)",
              }}
            >
              <Inbox className="h-7 w-7 text-[#635bff]" strokeWidth={1.5} />
            </div>
            <h3 className="mt-6 text-[16px] font-semibold text-[#0a0a0a]">
              Sin cotizaciones pendientes
            </h3>
            <p className="mt-1.5 text-[13px] text-[#999]">
              Las nuevas solicitudes aparecerán aquí automáticamente
            </p>
          </motion.div>
        )}

        {/* Quote cards */}
        <div className="space-y-4">
          <AnimatePresence>
            {quotes.map((q, i) => {
              const r = q.quote_request;
              const isWa = q.session_id.startsWith("wa_");
              const initials = (r.nombre_cliente || "C")[0].toUpperCase();

              return (
                <motion.div
                  key={q.session_id}
                  initial={{ opacity: 0, y: 16 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: i * 0.05, duration: 0.5, ease }}
                >
                  <div
                    role="article"
                    aria-label={`Cotización de ${r.nombre_cliente || 'Cliente'} para ${r.destino}`}
                    className="group rounded-2xl border border-white/60 bg-white/70 backdrop-blur-xl transition-all duration-300 ease-[cubic-bezier(0.23,1,0.32,1)] hover:bg-white/90 hover:shadow-[0_8px_30px_rgba(0,0,0,0.06)]"
                    style={{
                      boxShadow: "0 2px 8px rgba(0,0,0,0.03), inset 0 1px 0 rgba(255,255,255,0.5)",
                    }}
                  >
                    <div className="flex items-center justify-between px-6 py-5">
                      <div className="flex items-center gap-4">
                        <div
                          className="flex h-11 w-11 items-center justify-center rounded-full text-[14px] font-bold text-white"
                          style={{
                            background: "linear-gradient(135deg, #635bff 0%, #764ba2 100%)",
                            boxShadow: "0 2px 8px rgba(99,91,255,0.3)",
                          }}
                        >
                          {initials}
                        </div>
                        <div>
                          <h3 className="text-[16px] font-semibold tracking-[-0.01em] text-[#0a0a0a]">
                            {r.nombre_cliente || "Cliente"}
                          </h3>
                          <p className="mt-0.5 text-[12px] text-[#999]">
                            {r.destino}
                            {r.fecha_ida && (
                              <span> · {formatDate(r.fecha_ida)} – {formatDate(r.fecha_vuelta)}</span>
                            )}
                          </p>
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        <Link
                          href={`/dashboard/transcript/${q.session_id}`}
                          className="flex items-center gap-1.5 rounded-full border border-black/[0.06] px-3 py-1 text-[11px] font-medium text-[#aaa] transition-all duration-200 ease-[cubic-bezier(0.23,1,0.32,1)] hover:border-[#635bff]/20 hover:text-[#635bff]"
                          aria-label="Ver conversación"
                        >
                          <MessageSquare className="h-3 w-3" />
                          Chat
                        </Link>
                        <span className={cn(
                          "rounded-full px-3 py-1 text-[11px] font-semibold",
                          isWa ? "bg-emerald-500/10 text-emerald-600" : "bg-[#635bff]/10 text-[#635bff]"
                        )}>
                          {isWa ? "WhatsApp" : "Web"}
                        </span>
                      </div>
                    </div>

                    <div className="mx-6 h-px bg-black/[0.04]" />

                    <div className="px-6 py-5">
                      <div className="grid grid-cols-2 gap-x-8 gap-y-5 sm:grid-cols-4">
                        <Detail icon={<Users />} label="Viajeros" value={`${r.adultos} adultos${r.ninos ? `, ${r.ninos} niños` : ""}`} />
                        <Detail icon={<Star />} label="Categoría" value={r.categoria_hotel || "—"} />
                        <Detail icon={<Sparkles />} label="Tipo" value={r.tipo || "—"} />
                        {r.ciudad_salida ? (
                          <Detail icon={<Plane />} label="Salida" value={r.ciudad_salida} />
                        ) : (
                          <Detail icon={<Calendar />} label="Noches" value={
                            r.fecha_ida && r.fecha_vuelta
                              ? `${Math.round((new Date(r.fecha_vuelta).getTime() - new Date(r.fecha_ida).getTime()) / 86400000)}`
                              : "—"
                          } />
                        )}
                      </div>

                      {r.preferencias && r.preferencias.toLowerCase() !== "ninguna" && (
                        <div
                          className="mt-5 rounded-xl px-4 py-3"
                          style={{
                            background: "linear-gradient(135deg, rgba(99,91,255,0.04) 0%, rgba(118,75,162,0.03) 100%)",
                            boxShadow: "inset 0 0 0 1px rgba(99,91,255,0.06)",
                          }}
                        >
                          <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Preferencias</p>
                          <p className="mt-1 text-[13px] text-[#444]">{r.preferencias}</p>
                        </div>
                      )}

                      {/* Quote form */}
                      <div className="mt-6 border-t border-black/[0.04] pt-6">
                        <QuoteForm
                          sessionId={q.session_id}
                          clientName={r.nombre_cliente || "Cliente"}
                          onSubmitted={() => {
                            setQuotes(quotes.filter((qq) => qq.session_id !== q.session_id));
                          }}
                        />
                      </div>
                    </div>
                  </div>
                </motion.div>
              );
            })}
          </AnimatePresence>
        </div>
      </div>
    </div>
    </PageTransition>
  );
}

function Detail({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div>
      <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#bbb]">
        <span className="[&>svg]:h-3 [&>svg]:w-3 [&>svg]:stroke-[1.5]">{icon}</span>
        {label}
      </div>
      <p className="mt-1.5 text-[13px] font-medium text-[#333]">{value}</p>
    </div>
  );
}
