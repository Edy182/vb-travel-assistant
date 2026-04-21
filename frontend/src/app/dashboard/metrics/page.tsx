"use client";

import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { getMetrics } from "@/lib/api";
import { TrendingUp, Users, FileText, Target, MapPin } from "lucide-react";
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

  // Stat cards — Expedia-style booking-engine density. Each card has a
  // small tinted icon + uppercase micro label, a big hero number, and
  // a sublabel that adds context without cluttering. The number is the
  // hero; everything else is secondary chrome.
  const stats = data
    ? [
        { label: "Conversaciones", value: data.total,                       sublabel: "total recibidas", icon: Users,      tint: { bg: "bg-indigo-50",  fg: "text-indigo-600"  } },
        { label: "Cotizaciones",   value: data.quotes_sent,                 sublabel: "enviadas al cliente", icon: FileText,   tint: { bg: "bg-[#635bff]/[0.08]", fg: "text-[#635bff]" } },
        { label: "Reservaciones",  value: data.by_status.reservado || 0,    sublabel: "confirmadas", icon: Target,     tint: { bg: "bg-emerald-50", fg: "text-emerald-600" } },
        { label: "Conversión",     value: `${data.conversion_rate}%`,       sublabel: "solicitudes → reservas", icon: TrendingUp, tint: { bg: "bg-amber-50",   fg: "text-amber-600"   } },
      ]
    : [];

  // Funnel as a single horizontal stacked bar (Expedia/Booking-style
  // pipeline) with four segments. Widths proportional to counts, so at
  // a glance you see where conversations drop off.
  const funnelStages = data
    ? [
        { key: "nuevo",     label: "Nuevos",     bar: "bg-[#6b7280]", text: "text-[#6b7280]" },
        { key: "cotizado",  label: "Cotizados",  bar: "bg-[#635bff]", text: "text-[#635bff]" },
        { key: "reservado", label: "Reservados", bar: "bg-emerald-500", text: "text-emerald-700" },
        { key: "perdido",   label: "Perdidos",   bar: "bg-rose-400",  text: "text-rose-700" },
      ]
    : [];
  const funnelTotal = data ? funnelStages.reduce((s, f) => s + (data.by_status[f.key] || 0), 0) || 1 : 1;

  return (
    <PageTransition><div className="min-h-screen">
      <AnimatedGradient variant="default" intensity="soft" />

      <div className="sticky top-14 z-30 border-b border-[#eee] bg-white px-4 py-5 md:top-0 md:px-8 md:py-6">
        <h1 className="text-[22px] font-semibold tracking-[-0.02em] text-[#0a0a0a]">Métricas</h1>
        <p className="mt-1 text-[14px] text-[#6b6b6b]">Resumen de operación</p>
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
                    className="group flex flex-col rounded-xl bg-white p-6 shadow-[var(--elev-1)] transition-shadow hover:shadow-[var(--elev-2)]"
                  >
                    <div className="flex items-center justify-between">
                      <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#9b9b9b]">{s.label}</p>
                      <div className={`flex h-8 w-8 items-center justify-center rounded-lg ${s.tint.bg}`}>
                        <Icon className={`h-4 w-4 ${s.tint.fg}`} strokeWidth={2} />
                      </div>
                    </div>
                    <p className="mt-4 text-[40px] font-bold leading-none tracking-[-0.03em] text-[#0a0a0a]">
                      {s.value}
                    </p>
                    <p className="mt-2 text-[12px] text-[#888]">{s.sublabel}</p>
                  </motion.div>
                );
              })}
        </div>

        {/* Funnel — Expedia-style horizontal stacked bar. One bar with
            four proportional segments; counts + labels below. Much more
            compact than four separate tiles and shows drop-off at a glance. */}
        {data && (
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.2, ease }}
          >
            <div className="mb-3 flex items-baseline justify-between">
              <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#9b9b9b]">Embudo de ventas</p>
              <p className="text-[12px] text-[#888]">
                <span className="font-semibold text-[#0a0a0a]">{funnelTotal}</span> conversaciones
              </p>
            </div>
            <div className="rounded-xl bg-white p-6 shadow-[var(--elev-1)]">
              {/* Stacked bar */}
              <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-[#f4f4f5]">
                {funnelStages.map((f) => {
                  const count = data.by_status[f.key] || 0;
                  const pct = (count / funnelTotal) * 100;
                  if (pct === 0) return null;
                  return (
                    <div
                      key={f.key}
                      role="img"
                      aria-label={`${f.label}: ${count} (${pct.toFixed(0)}%)`}
                      className={`${f.bar} transition-all duration-300`}
                      style={{ width: `${pct}%` }}
                    />
                  );
                })}
              </div>
              {/* Legend */}
              <div className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 md:grid-cols-4">
                {funnelStages.map((f) => {
                  const count = data.by_status[f.key] || 0;
                  const pct = funnelTotal ? (count / funnelTotal) * 100 : 0;
                  return (
                    <div key={f.key} className="flex items-center gap-2.5">
                      <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${f.bar}`} />
                      <div className="min-w-0 flex-1">
                        <p className="flex items-baseline gap-1.5">
                          <span className="text-[18px] font-bold tracking-[-0.02em] text-[#0a0a0a]">{count}</span>
                          <span className="text-[11px] text-[#999]">· {pct.toFixed(0)}%</span>
                        </p>
                        <p className={`text-[11px] font-semibold uppercase tracking-[0.08em] ${f.text}`}>{f.label}</p>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </motion.div>
        )}

        {/* Top destinations — ranked list with bar chart. Kept compact,
            Expedia-style booking-engine density. */}
        {data && data.top_destinations.length > 0 && (
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.3, ease }}
          >
            <p className="mb-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#9b9b9b]">Destinos populares</p>
            <div className="rounded-xl bg-white shadow-[var(--elev-1)]">
              {data.top_destinations.map((d, i) => (
                <div
                  key={d.destino}
                  className={`flex items-center gap-4 px-6 py-4 ${i < data.top_destinations.length - 1 ? "border-b border-[#f3f3f3]" : ""}`}
                >
                  <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-[#f4f4f5] text-[11px] font-bold text-[#888]">
                    {i + 1}
                  </span>
                  <MapPin className="h-3.5 w-3.5 shrink-0 text-[#bbb]" strokeWidth={2} />
                  <span className="flex-1 text-[14px] font-medium text-[#0a0a0a]">{d.destino}</span>
                  <div className="hidden h-1.5 w-40 overflow-hidden rounded-full bg-[#f4f4f5] md:block">
                    <div
                      className="h-full rounded-full bg-[#635bff]"
                      style={{
                        width: `${(d.count / data.top_destinations[0].count) * 100}%`,
                      }}
                    />
                  </div>
                  <span className="w-8 text-right text-[14px] font-bold tracking-[-0.02em] text-[#0a0a0a]">{d.count}</span>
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
