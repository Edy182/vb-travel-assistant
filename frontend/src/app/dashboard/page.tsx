"use client";

import { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { getPendingQuotes, getNeedsAttention } from "@/lib/api";
import Link from "next/link";
import { Inbox, AlertCircle, ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";
import { AnimatedGradient } from "@/components/animated-gradient";
import { QuoteCardSkeleton } from "@/components/shimmer-skeleton";
import { QuoteCard, type PendingQuote } from "@/components/quote-card";
import { PageTransition } from "@/components/page-transition";

interface AttentionItem {
  session_id: string;
  client_name: string;
  reason: string;
  last_message: string;
  channel: string;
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
            <p className="mt-0.5 text-[14px] text-[#888]">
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
            <span className="text-[12px] font-semibold text-emerald-600">En vivo</span>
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
              <Link
                href={`/dashboard/transcript/${encodeURIComponent(a.session_id)}`}
                className="flex items-center gap-4 rounded-lg border border-amber-300/60 bg-amber-50 px-5 py-4 transition-colors hover:border-amber-400 hover:bg-amber-100/60"
                aria-label={`Abrir conversación con ${a.client_name} — ${a.reason}`}
              >
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-amber-500">
                  <AlertCircle className="h-4 w-4 text-white" />
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-[15px] font-semibold text-[#0a0a0a]">{a.client_name}</p>
                  <p className="text-[14px] text-amber-800">{a.reason}</p>
                </div>
                <span className={cn(
                  "shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-semibold",
                  a.channel === "WhatsApp" ? "bg-emerald-500/10 text-emerald-700" : "bg-gray-100 text-gray-600"
                )}>
                  {a.channel}
                </span>
                <ChevronRight className="h-4 w-4 shrink-0 text-amber-600" aria-hidden="true" />
              </Link>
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
            <div className="flex h-14 w-14 items-center justify-center rounded-lg border border-[#ec4899]/15 bg-[#ec4899]/5">
              <Inbox className="h-6 w-6 text-[#ec4899]" strokeWidth={1.5} />
            </div>
            <h3 className="mt-6 text-[16px] font-semibold text-[#0a0a0a]">
              Sin cotizaciones pendientes
            </h3>
            <p className="mt-1.5 text-[14px] text-[#999]">
              Las nuevas solicitudes aparecerán aquí automáticamente
            </p>
          </motion.div>
        )}

        {/* Quote cards */}
        <div className="space-y-4">
          <AnimatePresence>
            {quotes.map((q, i) => (
              <QuoteCard
                key={q.session_id}
                quote={q}
                index={i}
                onSubmitted={(sid) => setQuotes((prev) => prev.filter((qq) => qq.session_id !== sid))}
              />
            ))}
          </AnimatePresence>
        </div>
      </div>
    </div>
    </PageTransition>
  );
}
