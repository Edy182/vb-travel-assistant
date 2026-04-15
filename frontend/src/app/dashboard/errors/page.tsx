"use client";

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { getErrors } from "@/lib/api";
import { Bug, Clock, CheckCircle } from "lucide-react";
import { cn } from "@/lib/utils";
import { PageTransition } from "@/components/page-transition";
import { AnimatedGradient } from "@/components/animated-gradient";
import { StuckRowSkeleton, ErrorLogRowSkeleton } from "@/components/shimmer-skeleton";

interface ErrorItem {
  id: number;
  session_id: string;
  error_type: string;
  error_msg: string;
  created_at: string;
}

interface StuckItem {
  session_id: string;
  client_name: string;
  channel: string;
  reason: string;
  history_length: number;
  last_message: string;
}

const ease = [0.23, 1, 0.32, 1] as const;

export default function ErrorsPage() {
  const [errors, setErrors] = useState<ErrorItem[]>([]);
  const [stuck, setStuck] = useState<StuckItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    getErrors().then((d) => { setErrors(d.errors); setStuck(d.stuck); }).catch(console.error).finally(() => setLoading(false));
  }, []);

  return (
    <PageTransition><div className="min-h-screen">
      <AnimatedGradient variant="error" intensity="soft" />

      <div
        className="sticky top-14 z-30 border-b border-white/60 px-4 py-4 backdrop-blur-2xl md:top-0 md:px-8 md:py-5"
        style={{ background: "rgba(250,250,250,0.7)" }}
      >
        <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">Errores</h1>
        <p className="mt-0.5 text-[14px] text-[#888]">Errores recientes y conversaciones atascadas</p>
      </div>

      <div className="p-4 space-y-8 md:p-8" aria-busy={loading}>
        {loading && (
          <div role="status" aria-label="Cargando errores" className="space-y-3">
            {[0, 1, 2].map((i) => (
              <StuckRowSkeleton key={i} delay={i * 0.05} />
            ))}
            <div
              className="rounded-2xl border border-white/60 bg-white/60 backdrop-blur-xl"
              style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
            >
              {[0, 1, 2, 3].map((i) => (
                <ErrorLogRowSkeleton key={i} delay={0.15 + i * 0.04} />
              ))}
            </div>
          </div>
        )}

        {!loading && errors.length === 0 && stuck.length === 0 && (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex flex-col items-center py-32">
            <div className="flex h-16 w-16 items-center justify-center rounded-2xl" style={{ background: "linear-gradient(135deg, rgba(67,233,123,0.08) 0%, rgba(56,249,215,0.06) 100%)" }}>
              <CheckCircle className="h-7 w-7 text-emerald-500" strokeWidth={1.5} />
            </div>
            <h3 className="mt-6 text-[16px] font-semibold text-[#0a0a0a]">Sin errores</h3>
            <p className="mt-1.5 text-[14px] text-[#999]">Todo funciona correctamente</p>
          </motion.div>
        )}

        {/* Stuck conversations */}
        {stuck.length > 0 && (
          <div>
            <p className="mb-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Requieren atención</p>
            <div className="space-y-3">
              {stuck.map((s, i) => (
                <motion.div
                  key={s.session_id}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: i * 0.04, ease }}
                >
                  <div
                    className="rounded-2xl border border-amber-200/40 bg-white/70 backdrop-blur-xl"
                    style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.02)" }}
                  >
                    <div className="flex items-center gap-4 px-5 py-4">
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl"
                        style={{ background: "linear-gradient(135deg, #fbbf24 0%, #f59e0b 100%)", boxShadow: "0 2px 8px rgba(245,158,11,0.2)" }}>
                        <Clock className="h-5 w-5 text-white" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="text-[15px] font-semibold text-[#0a0a0a]">{s.client_name}</p>
                        <p className="text-[13px] text-amber-600">{s.reason}</p>
                        {s.last_message && <p className="mt-1 truncate text-[13px] text-[#999]">&ldquo;{s.last_message}&rdquo;</p>}
                      </div>
                      <span className={cn(
                        "shrink-0 rounded-full px-2.5 py-0.5 text-[10px] font-semibold",
                        s.channel === "WhatsApp" ? "bg-emerald-500/10 text-emerald-600" : "bg-gray-100 text-gray-500"
                      )}>
                        {s.channel}
                      </span>
                    </div>
                  </div>
                </motion.div>
              ))}
            </div>
          </div>
        )}

        {/* Error log */}
        {errors.length > 0 && (
          <div>
            <p className="mb-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Errores recientes</p>
            <div
              className="rounded-2xl border border-white/60 bg-white/60 backdrop-blur-xl"
              style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
            >
              {errors.slice(0, 20).map((err, i) => (
                <motion.div
                  key={err.id}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ delay: i * 0.02, ease }}
                  className={cn("flex items-start gap-3 px-5 py-3.5", i < errors.length - 1 && "border-b border-black/[0.03]")}
                >
                  <Bug className="mt-0.5 h-4 w-4 shrink-0 text-red-400" strokeWidth={1.5} />
                  <div className="min-w-0 flex-1">
                    <p className="text-[13px] font-semibold text-red-500">{err.error_type}</p>
                    <p className="mt-0.5 truncate text-[13px] text-[#888]">{err.error_msg}</p>
                  </div>
                  <span className="shrink-0 text-[12px] text-[#ccc]">{err.created_at?.slice(0, 16)}</span>
                </motion.div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
    </PageTransition>
  );
}
