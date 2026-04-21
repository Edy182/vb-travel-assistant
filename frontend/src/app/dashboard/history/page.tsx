"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { getQuoteHistory } from "@/lib/api";
import { Search } from "lucide-react";
import { cn } from "@/lib/utils";
import { PageTransition } from "@/components/page-transition";
import { AnimatedGradient } from "@/components/animated-gradient";
import { HistoryRowSkeleton } from "@/components/shimmer-skeleton";

interface HistoryItem {
  session_id: string;
  client_name: string;
  destino: string;
  fecha_ida: string;
  fecha_vuelta: string;
  adultos: number;
  ninos: number;
  tipo: string;
  prices: Array<{ hotel?: string; price_per_person?: string }>;
  channel: string;
  lead_status: string;
  quote_requested_at: string;
}

function formatDate(d: string) {
  if (!d) return "";
  const months = ["", "ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
  try {
    const [y, mo, da] = d.split("-").map(Number);
    return `${da} ${months[mo]} ${y}`;
  } catch { return d; }
}

const ease = [0.23, 1, 0.32, 1] as const;

const statusColors: Record<string, string> = {
  nuevo: "bg-amber-500/10 text-amber-600",
  cotizado: "bg-blue-500/10 text-blue-600",
  reservado: "bg-emerald-500/10 text-emerald-600",
  perdido: "bg-red-500/10 text-red-500",
};

export default function HistoryPage() {
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const router = useRouter();

  useEffect(() => {
    getQuoteHistory().then(setItems).catch(console.error).finally(() => setLoading(false));
  }, []);

  const filtered = items.filter(
    (i) =>
      i.client_name.toLowerCase().includes(search.toLowerCase()) ||
      i.destino.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <PageTransition><div className="min-h-screen">
      <AnimatedGradient variant="warm" intensity="soft" />

      <div
        className="sticky top-14 z-30 border-b border-[#eee] bg-white px-4 py-5 md:top-0 md:px-8 md:py-6"
      >
        <h1 className="text-[20px] font-bold tracking-[-0.03em] text-[#0a0a0a]">Historial</h1>
        <p className="mt-0.5 text-[14px] text-[#888]">
          {loading ? "Cargando..." : `${items.length} cotización${items.length !== 1 ? "es" : ""}`}
        </p>
      </div>

      <div className="p-4 md:p-8">
        {/* Search */}
        <div className="relative mb-6">
          <Search className="absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#bbb]" strokeWidth={1.5} />
          <input
            type="text"
            placeholder="Buscar por cliente o destino..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="h-10 w-full rounded-xl border border-white/60 bg-white/60 pl-10 pr-4 text-[14px] text-[#0a0a0a] placeholder-[#aaa] outline-none backdrop-blur-xl transition-all duration-200 focus:border-[#635bff]/30 focus:ring-2 focus:ring-[#635bff]/10"
            style={{ boxShadow: "0 1px 3px rgba(0,0,0,0.02)" }}
          />
        </div>

        {/* Loading */}
        {loading && (
          <div
            role="status"
            aria-label="Cargando historial"
            aria-busy="true"
            className="overflow-hidden rounded-lg border border-[#e5e7eb] bg-white"
            style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
          >
            {[0, 1, 2, 3, 4].map((i) => (
              <HistoryRowSkeleton key={i} delay={i * 0.04} />
            ))}
          </div>
        )}

        {/* Table */}
        {!loading && (
          <div
            className="overflow-hidden rounded-lg border border-[#e5e7eb] bg-white"
            style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03), inset 0 1px 0 rgba(255,255,255,0.5)" }}
          >
            <table className="w-full">
              <caption className="sr-only">Historial de cotizaciones por cliente</caption>
              <thead>
                <tr className="border-b border-black/[0.04]">
                  <th scope="col" className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Cliente</th>
                  <th scope="col" className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Destino</th>
                  <th scope="col" className="hidden px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa] md:table-cell">Fechas</th>
                  <th scope="col" className="hidden px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa] md:table-cell">Canal</th>
                  <th scope="col" className="px-5 py-3 text-left text-[10px] font-semibold uppercase tracking-[0.1em] text-[#aaa]">Estado</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((item, i) => (
                  <motion.tr
                    key={item.session_id}
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    transition={{ delay: i * 0.02, ease }}
                    onClick={() => router.push(`/dashboard/transcript/${encodeURIComponent(item.session_id)}`)}
                    role="link"
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        router.push(`/dashboard/transcript/${encodeURIComponent(item.session_id)}`);
                      }
                    }}
                    className="group cursor-pointer border-b border-black/[0.03] transition-colors duration-150 last:border-0 hover:bg-[#635bff]/[0.04] focus:bg-[#635bff]/[0.04] focus:outline-none"
                    aria-label={`Abrir conversación de ${item.client_name || "cliente"} para ${item.destino || "viaje"}`}
                  >
                    <td className="px-5 py-3.5">
                      <p className="text-[14px] font-semibold text-[#0a0a0a]">{item.client_name}</p>
                    </td>
                    <td className="px-5 py-3.5">
                      <p className="text-[14px] text-[#555]">{item.destino}</p>
                    </td>
                    <td className="hidden px-5 py-3.5 md:table-cell">
                      <p className="text-[13px] text-[#999]">{formatDate(item.fecha_ida)} – {formatDate(item.fecha_vuelta)}</p>
                    </td>
                    <td className="hidden px-5 py-3.5 md:table-cell">
                      <span className={cn(
                        "rounded-full px-2.5 py-0.5 text-[10px] font-semibold",
                        item.channel === "WhatsApp" ? "bg-emerald-500/10 text-emerald-600" : "bg-gray-100 text-gray-500"
                      )}>
                        {item.channel}
                      </span>
                    </td>
                    <td className="px-5 py-3.5">
                      <span className={cn(
                        "rounded-full px-2.5 py-0.5 text-[10px] font-semibold",
                        statusColors[item.lead_status] || "bg-gray-100 text-gray-500"
                      )}>
                        {item.lead_status}
                      </span>
                    </td>
                  </motion.tr>
                ))}
              </tbody>
            </table>
            {filtered.length === 0 && !loading && (
              <div className="py-16 text-center">
                <p className="text-[14px] text-[#999]">Sin resultados</p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
    </PageTransition>
  );
}
