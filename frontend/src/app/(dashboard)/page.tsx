"use client";

import { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { getPendingQuotes, getNeedsAttention } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Inbox, MapPin, Calendar, Users, Plane, AlertCircle } from "lucide-react";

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
    <div>
      {/* Page header */}
      <div className="border-b border-border bg-card px-8 py-6 shadow-sm">
        <h1 className="text-2xl font-bold tracking-tight">Cotizaciones pendientes</h1>
        <p className="mt-1 text-sm text-muted-foreground">Solicitudes esperando precios</p>
      </div>

      <div className="p-8 space-y-6">
        {/* Attention alerts */}
        <AnimatePresence>
          {attention.map((a) => (
            <motion.div
              key={a.session_id}
              initial={{ opacity: 0, y: -10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -10 }}
            >
              <Card className="border-l-4 border-l-[var(--warm)] shadow-sm">
                <CardContent className="flex items-center justify-between p-4">
                  <div className="flex items-center gap-3">
                    <AlertCircle className="h-5 w-5 text-[var(--warm)]" />
                    <div>
                      <p className="font-semibold">{a.client_name}</p>
                      <p className="text-sm text-[var(--warm)]">{a.reason}</p>
                      {a.last_message && (
                        <p className="mt-1 text-sm text-muted-foreground">"{a.last_message}"</p>
                      )}
                    </div>
                  </div>
                  <Badge variant="outline" className={a.channel === "WhatsApp" ? "border-green-300 text-green-600" : ""}>
                    {a.channel}
                  </Badge>
                </CardContent>
              </Card>
            </motion.div>
          ))}
        </AnimatePresence>

        {/* Loading skeletons */}
        {loading && (
          <div className="space-y-4">
            {[1, 2, 3].map((i) => (
              <Card key={i}>
                <CardHeader className="flex flex-row items-center justify-between">
                  <Skeleton className="h-6 w-40" />
                  <Skeleton className="h-5 w-20" />
                </CardHeader>
                <CardContent className="space-y-3">
                  <Skeleton className="h-4 w-60" />
                  <div className="grid grid-cols-3 gap-4">
                    <Skeleton className="h-12 w-full" />
                    <Skeleton className="h-12 w-full" />
                    <Skeleton className="h-12 w-full" />
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}

        {/* Empty state */}
        {!loading && quotes.length === 0 && (
          <motion.div
            initial={{ opacity: 0, scale: 0.95 }}
            animate={{ opacity: 1, scale: 1 }}
            className="flex flex-col items-center justify-center py-24"
          >
            <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-muted">
              <Inbox className="h-7 w-7 text-muted-foreground" />
            </div>
            <h3 className="mt-4 text-lg font-semibold">Sin cotizaciones pendientes</h3>
            <p className="mt-1 text-sm text-muted-foreground">
              Las nuevas solicitudes aparecerán aquí
              <span className="ml-1 inline-block h-2 w-2 animate-pulse rounded-full bg-[var(--green)]" />
            </p>
          </motion.div>
        )}

        {/* Quote cards */}
        <AnimatePresence>
          {quotes.map((q, i) => {
            const r = q.quote_request;
            const isWa = q.session_id.startsWith("wa_");
            return (
              <motion.div
                key={q.session_id}
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: i * 0.05 }}
              >
                <Card className="overflow-hidden transition-shadow hover:shadow-md">
                  <CardHeader className="flex flex-row items-center justify-between border-b bg-card pb-4">
                    <div>
                      <h3 className="text-xl font-bold">{r.nombre_cliente || "Cliente"}</h3>
                      <p className="mt-0.5 text-sm text-muted-foreground">
                        {r.destino}
                        {r.fecha_ida && ` · ${formatDate(r.fecha_ida)} – ${formatDate(r.fecha_vuelta)}`}
                      </p>
                    </div>
                    <Badge variant={isWa ? "default" : "secondary"} className={isWa ? "bg-green-500/10 text-green-600 border-green-200" : ""}>
                      {isWa ? "WhatsApp" : "Web"}
                    </Badge>
                  </CardHeader>
                  <CardContent className="p-6">
                    <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                      <InfoBlock icon={<Users className="h-4 w-4" />} label="Viajeros" value={`${r.adultos} adultos${r.ninos ? `, ${r.ninos} niños` : ""}`} />
                      <InfoBlock icon={<Star className="h-4 w-4" />} label="Categoría" value={r.categoria_hotel || "No especificada"} />
                      <InfoBlock icon={<MapPin className="h-4 w-4" />} label="Tipo" value={r.tipo} />
                      {r.ciudad_salida && <InfoBlock icon={<Plane className="h-4 w-4" />} label="Salida" value={r.ciudad_salida} />}
                    </div>
                    {r.preferencias && r.preferencias.toLowerCase() !== "ninguna" && (
                      <div className="mt-4 rounded-lg bg-muted/50 px-4 py-3">
                        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Preferencias</p>
                        <p className="mt-1 text-sm">{r.preferencias}</p>
                      </div>
                    )}
                  </CardContent>
                </Card>
              </motion.div>
            );
          })}
        </AnimatePresence>
      </div>
    </div>
  );
}

function InfoBlock({ icon, label, value }: { icon: React.ReactNode; label: string; value: string }) {
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
        {icon}
        {label}
      </div>
      <p className="text-sm font-medium">{value}</p>
    </div>
  );
}

function Star(props: React.SVGProps<SVGSVGElement>) {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor" {...props}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M11.48 3.499a.562.562 0 011.04 0l2.125 5.111a.563.563 0 00.475.345l5.518.442c.499.04.701.663.321.988l-4.204 3.602a.563.563 0 00-.182.557l1.285 5.385a.562.562 0 01-.84.61l-4.725-2.885a.563.563 0 00-.586 0L6.982 20.54a.562.562 0 01-.84-.61l1.285-5.386a.562.562 0 00-.182-.557l-4.204-3.602a.563.563 0 01.321-.988l5.518-.442a.563.563 0 00.475-.345L11.48 3.5z" />
    </svg>
  );
}
