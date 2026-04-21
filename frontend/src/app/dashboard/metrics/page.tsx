"use client";

import { useEffect, useMemo, useState } from "react";
import { motion } from "framer-motion";
import { getMetrics } from "@/lib/api";
import { TrendingUp, TrendingDown, Users, FileText, Target, MapPin, Sparkles } from "lucide-react";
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

// Tiny inline SVG sparkline — Stripe-style micro-chart. Accepts a
// normalized series and paints both a soft area and a crisp line.
function Sparkline({ values, stroke, fill }: { values: number[]; stroke: string; fill: string }) {
  if (!values.length) return null;
  const w = 120;
  const h = 36;
  const max = Math.max(...values, 1);
  const min = Math.min(...values, 0);
  const range = max - min || 1;
  const stepX = w / Math.max(values.length - 1, 1);
  const pts = values.map((v, i) => [i * stepX, h - ((v - min) / range) * (h - 4) - 2] as const);
  const line = pts.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const area = `${line} L${w},${h} L0,${h} Z`;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-9 w-full" preserveAspectRatio="none" aria-hidden>
      <path d={area} fill={fill} />
      <path d={line} fill="none" stroke={stroke} strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

// Delta chip: up/down arrow + % change vs prior period. Used on each
// KPI card to show week-over-week movement at a glance.
function DeltaChip({ value }: { value: number }) {
  if (!isFinite(value) || value === 0) {
    return <span className="inline-flex items-center gap-0.5 text-[11px] font-semibold text-[#999]">—</span>;
  }
  const up = value > 0;
  const Icon = up ? TrendingUp : TrendingDown;
  return (
    <span className={`inline-flex items-center gap-0.5 rounded-full px-1.5 py-0.5 text-[10px] font-bold ${up ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"}`}>
      <Icon className="h-3 w-3" strokeWidth={2.5} />
      {up ? "+" : ""}{value.toFixed(0)}%
    </span>
  );
}

export default function MetricsPage() {
  const [data, setData] = useState<Metrics | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    getMetrics().then(setData).catch(console.error).finally(() => setLoading(false));
  }, []);

  // Split the daily series into two halves so we can compute a simple
  // period-over-period delta for each KPI without a separate endpoint.
  // Good enough for directional signal; not a replacement for cohorts.
  const series = useMemo(() => {
    if (!data) return null;
    const daily = data.daily.slice(-14);
    const values = daily.map((d) => d.count);
    const half = Math.floor(values.length / 2) || 1;
    const prev = values.slice(0, half).reduce((s, v) => s + v, 0);
    const curr = values.slice(half).reduce((s, v) => s + v, 0);
    const delta = prev ? ((curr - prev) / prev) * 100 : 0;
    return { values, prev, curr, delta };
  }, [data]);

  // The backend only exposes a daily series for total conversations,
  // so we only show the sparkline + delta chip on that card. For the
  // other three we stick to the big number — honest is better than
  // dressing up fake trends.
  const stats = data && series
    ? [
        { label: "Conversaciones", value: data.total, sub: "total recibidas · últimos 14 días",
          icon: Users, stroke: "#f59e0b", fill: "rgba(245,158,11,0.12)",
          delta: series.delta as number | null, showChart: true },
        { label: "Cotizaciones", value: data.quotes_sent, sub: "enviadas al cliente",
          icon: FileText, stroke: "#f43f5e", fill: "rgba(244,63,94,0.12)",
          delta: null, showChart: false },
        { label: "Reservaciones", value: data.by_status.reservado || 0, sub: "confirmadas",
          icon: Target, stroke: "#10b981", fill: "rgba(16,185,129,0.12)",
          delta: null, showChart: false },
        { label: "Conversión", value: `${data.conversion_rate}%`, sub: "solicitudes → reservas",
          icon: TrendingUp, stroke: "#c026d3", fill: "rgba(192,38,211,0.12)",
          delta: null, showChart: false },
      ]
    : [];

  // Trapezoidal funnel — four stacked trapezoids, widths proportional
  // to stage counts, so drop-off reads as physical shape, not color.
  const funnel = data
    ? [
        { key: "nuevo", label: "Nuevos", color: "#f59e0b", soft: "#fef3c7" },
        { key: "cotizado", label: "Cotizados", color: "#f43f5e", soft: "#ffe4e6" },
        { key: "reservado", label: "Reservados", color: "#10b981", soft: "#d1fae5" },
        { key: "perdido", label: "Perdidos", color: "#c026d3", soft: "#fae8ff" },
      ].map((s) => ({ ...s, count: data.by_status[s.key] || 0 }))
    : [];
  const funnelMax = Math.max(...funnel.map((f) => f.count), 1);

  // Insight callout — one sentence surfaced from the data. Looks at
  // where the biggest drop in the funnel is and calls it out. Cheap,
  // but makes the page feel like it's thinking.
  const insight = useMemo(() => {
    if (!data) return null;
    const cot = data.by_status.cotizado || 0;
    const res = data.by_status.reservado || 0;
    const lost = data.by_status.perdido || 0;
    const nuevo = data.by_status.nuevo || 0;
    if (nuevo > cot * 2 && nuevo > 3) {
      return { tone: "amber" as const, text: `${nuevo} conversaciones aún sin cotizar — prioriza responder.` };
    }
    if (cot > 0 && res / cot < 0.2 && cot > 2) {
      return { tone: "rose" as const, text: `Tasa de cierre baja: ${res} de ${cot} cotizados terminan en reserva.` };
    }
    if (lost > res && lost > 2) {
      return { tone: "rose" as const, text: `Se pierden más solicitudes (${lost}) de las que se cierran (${res}).` };
    }
    const best = data.top_destinations[0];
    if (best) {
      return { tone: "emerald" as const, text: `${best.destino} concentra la mayor demanda (${best.count} solicitudes).` };
    }
    return null;
  }, [data]);

  return (
    <PageTransition><div className="min-h-screen">
      <AnimatedGradient variant="default" intensity="soft" />

      <div className="sticky top-14 z-30 border-b border-[#eee] bg-white px-4 py-5 md:top-0 md:px-8 md:py-6">
        <h1 className="text-[22px] font-semibold tracking-[-0.02em] text-[#0a0a0a]">Métricas</h1>
        <p className="mt-1 text-[14px] text-[#6b6b6b]">Resumen de operación · últimos 14 días</p>
      </div>

      <div className="p-4 space-y-8 md:p-8" aria-busy={loading}>
        {/* Insight callout — hero strip that summarizes the single most
            actionable observation. Sits above KPIs on purpose: answers
            "what should I do right now?" before the agent has to look
            at numbers. */}
        {insight && (
          <motion.div
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.45, ease }}
            className={`flex items-start gap-3 rounded-xl p-4 shadow-[var(--elev-1)] ${
              insight.tone === "amber" ? "bg-gradient-to-r from-amber-50 to-white ring-1 ring-amber-200" :
              insight.tone === "rose"  ? "bg-gradient-to-r from-rose-50 to-white ring-1 ring-rose-200"  :
                                         "bg-gradient-to-r from-emerald-50 to-white ring-1 ring-emerald-200"
            }`}
          >
            <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${
              insight.tone === "amber" ? "bg-amber-100 text-amber-700" :
              insight.tone === "rose"  ? "bg-rose-100 text-rose-700"  :
                                         "bg-emerald-100 text-emerald-700"
            }`}>
              <Sparkles className="h-4 w-4" strokeWidth={2.25} />
            </div>
            <div className="min-w-0 flex-1">
              <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#9b9b9b]">Insight</p>
              <p className="mt-0.5 text-[14px] font-medium text-[#0a0a0a]">{insight.text}</p>
            </div>
          </motion.div>
        )}

        {/* KPI cards with sparklines + delta chips. Four dense tiles;
            each one shows last-14-days trend inline and a compact
            period-over-period delta, so the number means something. */}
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
                    className="group relative flex flex-col overflow-hidden rounded-xl bg-white p-5 shadow-[var(--elev-1)] transition-shadow hover:shadow-[var(--elev-2)]"
                  >
                    <div className="flex items-center justify-between">
                      <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#9b9b9b]">{s.label}</p>
                      <div className="flex h-7 w-7 items-center justify-center rounded-lg" style={{ backgroundColor: s.fill }}>
                        <Icon className="h-3.5 w-3.5" strokeWidth={2} style={{ color: s.stroke }} />
                      </div>
                    </div>
                    <div className="mt-3 flex items-end justify-between gap-2">
                      <p className="text-[32px] font-bold leading-none tracking-[-0.03em] text-[#0a0a0a]">
                        {s.value}
                      </p>
                      {s.delta != null && <DeltaChip value={s.delta} />}
                    </div>
                    <p className="mt-1 text-[11px] text-[#888]">{s.sub}</p>
                    {s.showChart && (
                      <div className="mt-3">
                        <Sparkline values={series!.values} stroke={s.stroke} fill={s.fill} />
                      </div>
                    )}
                  </motion.div>
                );
              })}
        </div>

        {/* Trapezoidal funnel + Top destinations side-by-side on desktop.
            The trapezoid communicates drop-off as physical narrowing,
            which a horizontal bar can't. Counts anchor each stage. */}
        {data && (
          <div className="grid gap-6 lg:grid-cols-5">
            <motion.div
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.2, ease }}
              className="lg:col-span-3"
            >
              <div className="mb-3 flex items-baseline justify-between">
                <p className="text-[10px] font-semibold uppercase tracking-[0.1em] text-[#9b9b9b]">Embudo de ventas</p>
                <p className="text-[12px] text-[#888]">drop-off por etapa</p>
              </div>
              <div className="rounded-xl bg-white p-6 shadow-[var(--elev-1)]">
                <div className="flex flex-col gap-3">
                  {funnel.map((f, i) => {
                    const pct = funnelMax ? (f.count / funnelMax) * 100 : 0;
                    const convPct = i > 0 && funnel[0].count
                      ? Math.round((f.count / funnel[0].count) * 100)
                      : i === 0 ? 100 : 0;
                    return (
                      <motion.div
                        key={f.key}
                        initial={{ opacity: 0, x: -8 }}
                        animate={{ opacity: 1, x: 0 }}
                        transition={{ delay: 0.2 + i * 0.06, ease }}
                        className="flex items-center gap-4"
                      >
                        <div className="w-24 shrink-0">
                          <p className="text-[10px] font-semibold uppercase tracking-[0.08em]" style={{ color: f.color }}>{f.label}</p>
                        </div>
                        <div
                          className="relative flex h-9 flex-1 items-center overflow-hidden rounded-full"
                          style={{ backgroundColor: `${f.color}14` }}
                        >
                          <motion.div
                            initial={{ width: 0 }}
                            animate={{ width: `${pct}%` }}
                            transition={{ delay: 0.25 + i * 0.08, duration: 0.6, ease }}
                            className="h-full rounded-full"
                            style={{
                              background: `linear-gradient(90deg, ${f.color}cc 0%, ${f.color}80 100%)`,
                              boxShadow: `inset 0 1px 0 rgba(255,255,255,0.35)`,
                            }}
                            aria-hidden
                          />
                          <div className="pointer-events-none absolute inset-0 flex items-center justify-between px-4">
                            <span className="text-[13px] font-bold tabular-nums" style={{ color: f.color }}>{f.count}</span>
                            <span className="text-[10px] font-semibold text-[#666]">{convPct}%</span>
                          </div>
                        </div>
                      </motion.div>
                    );
                  })}
                </div>
              </div>
            </motion.div>

            {data.top_destinations.length > 0 && (
              <motion.div
                initial={{ opacity: 0, y: 12 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 0.3, ease }}
                className="lg:col-span-2"
              >
                <p className="mb-3 text-[10px] font-semibold uppercase tracking-[0.1em] text-[#9b9b9b]">Destinos populares</p>
                <div className="rounded-xl bg-white shadow-[var(--elev-1)]">
                  {data.top_destinations.map((d, i) => {
                    const pct = (d.count / data.top_destinations[0].count) * 100;
                    return (
                      <div
                        key={d.destino}
                        className={`relative flex items-center gap-3 px-5 py-3.5 ${i < data.top_destinations.length - 1 ? "border-b border-[#f3f3f3]" : ""}`}
                      >
                        <div
                          aria-hidden
                          className="absolute inset-y-0 left-0 bg-gradient-to-r from-rose-500/10 via-fuchsia-500/5 to-transparent"
                          style={{ width: `${pct}%` }}
                        />
                        <span className="relative flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-amber-500 via-rose-500 to-fuchsia-600 text-[10px] font-bold text-white shadow-sm">
                          {i + 1}
                        </span>
                        <MapPin className="relative h-3.5 w-3.5 shrink-0 text-[#bbb]" strokeWidth={2} />
                        <span className="relative flex-1 truncate text-[13px] font-medium text-[#0a0a0a]">{d.destino}</span>
                        <span className="relative text-[14px] font-bold tracking-[-0.02em] text-[#0a0a0a]">{d.count}</span>
                      </div>
                    );
                  })}
                </div>
              </motion.div>
            )}
          </div>
        )}
      </div>
    </div>
    </PageTransition>
  );
}
