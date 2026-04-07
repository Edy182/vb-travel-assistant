"use client";

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { getMetrics } from "@/lib/api";
import { TrendingUp, Users, FileText, Target } from "lucide-react";
import { cn } from "@/lib/utils";
import { AnimatedGradient } from "@/components/animated-gradient";
import { PageTransition } from "@/components/page-transition";
import { MetricsCardSkeleton } from "@/components/shimmer-skeleton";

interface Metrics {
  total: number;
  by_status: Record<string, number>;
  quotes_sent: number;
  conversion_rate: number;
  top_destinations: Array<{ destino: string; count: number }>;
  daily: Array<{ date: string; count: number }>;
}

const ease = [0.23, 1, 0.32, 1] as const;

export default function MetricsPage() {
  const [data, setData] = useState<Metrics | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    getMetrics().then(setData).catch(console.error).finally(() => setLoading(false));
  }, []);

  // Stat cards now share a single neutral icon treatment instead of four
  // bright gradients. The number is the hero, the icon is just a label.
  const stats = data
    ? [
        { label: "Conversaciones", value: data.total, icon: Users },
        { label: "Cotizaciones", value: data.quotes_sent, icon: FileText },
        { label: "Reservaciones", value: data.by_status.reservado || 0, icon: Target },
        { label: "Conversión", value: `${data.conversion_rate}%`, icon: TrendingUp },
      ]
    : [];

  // Build the last 7 days as a fixed grid so the chart never looks
  // broken with low data. data.daily only includes days that have
  // counts, so we left-join against the date list.
  const last7Days = (() => {
    const out: Array<{ iso: string; label: string; isToday: boolean; count: number }> = [];
    const dayLabels = ["D", "L", "M", "X", "J", "V", "S"];
    const todayIso = new Date().toISOString().slice(0, 10);
    for (let i = 6; i >= 0; i--) {
      const d = new Date();
      d.setDate(d.getDate() - i);
      const iso = d.toISOString().slice(0, 10);
      const found = data?.daily.find((x) => x.date === iso);
      out.push({
        iso,
        label: dayLabels[d.getDay()],
        isToday: iso === todayIso,
        count: found?.count || 0,
      });
    }
    return out;
  })();
  const weekTotal = last7Days.reduce((s, d) => s + d.count, 0);

  return (
    <PageTransition><div className="min-h-screen">
      <AnimatedGradient variant="default" intensity="soft" />

      <div
        className="sticky top-14 z-30 border-b border-white/60 px-4 py-4 backdrop-blur-2xl md:top-0 md:px-8 md:py-5"
        style={{ background: "rgba(250,250,250,0.7)" }}
      >
        <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">Métricas</h1>
        <p className="mt-0.5 text-[13px] text-[#888]">Resumen de operación</p>
      </div>

      <div className="p-4 space-y-8 md:p-8" aria-busy={loading}>
        {/* Stat cards */}
        <div
          className="grid grid-cols-2 gap-4 lg:grid-cols-4"
          role={loading ? "status" : undefined}
          aria-label={loading ? "Cargando métricas" : undefined}
        >
          {loading
            ? [0, 1, 2, 3].map((i) => <MetricsCardSkeleton key={i} delay={i * 0.05} />)
            : stats.map((s, i) => {
                const Icon = s.icon;
                return (
                  <motion.div
                    key={s.label}
                    initial={{ opacity: 0, y: 12 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: i * 0.06, duration: 0.5, ease }}
                    className="group rounded-2xl border border-white/60 bg-white/70 p-5 backdrop-blur-xl transition-all duration-300 hover:bg-white/90 hover:shadow-[0_8px_30px_rgba(0,0,0,0.06)]"
                    style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03), inset 0 1px 0 rgba(255,255,255,0.5)" }}
                  >
                    <div className="flex items-center gap-2.5">
                      <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-black/[0.06] bg-[#f4f4f5]">
                        <Icon className="h-4 w-4 text-[#444]" strokeWidth={1.75} />
                      </div>
                      <p className="text-[11px] font-semibold uppercase tracking-[0.08em] text-[#888]">{s.label}</p>
                    </div>
                    <p className="mt-3 text-[28px] font-bold tracking-[-0.03em] text-[#0a0a0a]">{s.value}</p>
                  </motion.div>
                );
              })}
        </div>

        {/* Funnel */}
        {data && (
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.2, ease }}
          >
            <p className="mb-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Embudo de ventas</p>
            <div className="flex gap-3">
              {[
                // Subtle semantic tints. Color carries meaning here (neutral
                // → progress → success → failure) but the values are muted
                // and the numbers are dark, not white. Premium-data-viz look.
                { key: "nuevo",     label: "Nuevos",     bg: "bg-[#f4f4f5]",  text: "text-[#0a0a0a]", labelText: "text-[#666]" },
                { key: "cotizado",  label: "Cotizados",  bg: "bg-[#eef0ff]",  text: "text-[#0a0a0a]", labelText: "text-[#5b53e8]" },
                { key: "reservado", label: "Reservados", bg: "bg-[#ecfdf5]",  text: "text-[#0a0a0a]", labelText: "text-[#047857]" },
                { key: "perdido",   label: "Perdidos",   bg: "bg-[#fef2f2]",  text: "text-[#0a0a0a]", labelText: "text-[#b91c1c]" },
              ].map((f) => (
                <div
                  key={f.key}
                  role="group"
                  aria-label={`${f.label}: ${data.by_status[f.key] || 0}`}
                  className={`flex flex-1 flex-col items-center justify-center rounded-xl border border-black/[0.04] ${f.bg} py-5`}
                >
                  <span className={`text-[24px] font-bold tracking-[-0.03em] ${f.text}`}>
                    {data.by_status[f.key] || 0}
                  </span>
                  <span className={`mt-1 text-[10px] font-semibold uppercase tracking-[0.1em] ${f.labelText}`}>
                    {f.label}
                  </span>
                </div>
              ))}
            </div>
          </motion.div>
        )}

        {/* Weekly view — last 7 days as a fixed 7-cell grid. Each cell
            shows the day-of-week label and the count, with today
            emphasized. Doesn't look broken with low data because every
            day always has a cell, even if its count is zero. */}
        {data && (
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.3, ease }}
          >
            <div className="mb-3 flex items-baseline justify-between">
              <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">
                Últimos 7 días
              </p>
              <p className="text-[11px] font-medium text-[#888]">
                <span className="font-bold text-[#0a0a0a]">{weekTotal}</span>
                {" cotización"}{weekTotal !== 1 ? "es" : ""} esta semana
              </p>
            </div>
            <div
              className="rounded-2xl border border-white/60 bg-white/60 p-4 backdrop-blur-xl"
              style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
            >
              <div className="grid grid-cols-7 gap-2">
                {last7Days.map((d) => {
                  const hasCount = d.count > 0;
                  return (
                    <div
                      key={d.iso}
                      role="group"
                      aria-label={`${d.iso}: ${d.count} cotizaciones${d.isToday ? ", hoy" : ""}`}
                      className={cn(
                        "flex flex-col items-center justify-center rounded-xl border py-3 transition-colors",
                        d.isToday
                          ? "border-[#3f3f46]/30 bg-[#3f3f46]/[0.04]"
                          : hasCount
                            ? "border-black/[0.05] bg-white/40"
                            : "border-black/[0.03] bg-white/20"
                      )}
                    >
                      <span
                        className={cn(
                          "text-[10px] font-semibold uppercase tracking-[0.08em]",
                          d.isToday ? "text-[#3f3f46]" : "text-[#bbb]"
                        )}
                      >
                        {d.label}
                      </span>
                      <span
                        className={cn(
                          "mt-1 text-[20px] font-bold tracking-[-0.03em]",
                          hasCount ? "text-[#0a0a0a]" : "text-[#ddd]"
                        )}
                      >
                        {d.count}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          </motion.div>
        )}

        {/* Top destinations */}
        {data && data.top_destinations.length > 0 && (
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.4, ease }}
          >
            <p className="mb-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Destinos populares</p>
            <div
              className="rounded-2xl border border-white/60 bg-white/60 backdrop-blur-xl"
              style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
            >
              {data.top_destinations.map((d, i) => (
                <div key={d.destino} className={`flex items-center gap-4 px-5 py-3 ${i < data.top_destinations.length - 1 ? "border-b border-black/[0.03]" : ""}`}>
                  <span className="text-[12px] font-bold text-[#bbb]">{i + 1}</span>
                  <span className="flex-1 text-[13px] font-medium text-[#333]">{d.destino}</span>
                  <span className="text-[13px] font-semibold text-[#0a0a0a]">{d.count}</span>
                  <div className="h-1.5 w-24 overflow-hidden rounded-full bg-black/[0.04]">
                    <div
                      className="h-full rounded-full bg-[#3f3f46]"
                      style={{
                        width: `${(d.count / data.top_destinations[0].count) * 100}%`,
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
          </motion.div>
        )}
      </div>
    </div>
    </PageTransition>
  );
}
