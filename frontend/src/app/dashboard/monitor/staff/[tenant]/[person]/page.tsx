"use client";

import { useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { ArrowLeft, Bot, TriangleAlert, User } from "lucide-react";
import { getChatStaff } from "@/lib/api";
import { useDesde } from "@/lib/staff-monitor";
import { cn } from "@/lib/utils";
import { PageTransition } from "@/components/page-transition";
import { hace } from "@/components/monitor-staff";

/**
 * La conversación completa de una persona con el Staff Bot, de la más vieja a la más nueva. Los mensajes
 * donde el bot dijo que no entendió o no hizo lo pedido salen marcados en ámbar; los botones que ofreció
 * salen como etiquetas debajo, y el toque de la persona como «[botón] Confirmar». Solo lectura.
 */

interface Mensaje {
  at: string;
  role: "user" | "bot";
  content: string;
  botones: string[];
  fallo: boolean;
}

interface Chat {
  nombre: string;
  franquicia: string;
  mensajes: Mensaje[];
}

function hora(iso: string): string {
  return new Date(iso).toLocaleString("es-MX", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export default function ChatStaffPage() {
  const params = useParams();
  const franquicia = Number(params.tenant);
  const persona = Number(params.person);
  const [chat, setChat] = useState<Chat | null>(null);
  const [error, setError] = useState<string | null>(null);
  const desde = useDesde();   // el corte «Contar desde ahora» de la lista: lo anterior se ve, apagado
  const fondo = useRef<HTMLDivElement>(null);
  const primeraVez = useRef(true);

  useEffect(() => {
    let cancelado = false;
    async function cargar() {
      try {
        const datos = await getChatStaff(franquicia, persona);
        if (!cancelado) {
          setChat(datos);
          setError(null);
        }
      } catch {
        if (!cancelado) setError("No encontré esa conversación, o solo el administrador la puede ver.");
      }
    }
    cargar();
    const intervalo = setInterval(cargar, 10000);
    return () => {
      cancelado = true;
      clearInterval(intervalo);
    };
  }, [franquicia, persona]);

  useEffect(() => {
    if (chat && primeraVez.current) {
      fondo.current?.scrollIntoView();
      primeraVez.current = false;
    }
  }, [chat]);

  const anterior = (m: Mensaje) => Boolean(desde) && new Date(m.at) < new Date(desde as string);
  const fallos = chat?.mensajes.filter((m) => m.fallo && !anterior(m)).length ?? 0;

  return (
    <PageTransition>
      <div className="min-h-screen">
        <div className="cristal sticky top-14 z-30 rounded-none border-x-0 border-t-0 px-4 py-4 md:top-0 md:px-8">
          <div className="flex items-center gap-3">
            <Link
              href="/dashboard/monitor"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-gray-600 transition-colors hover:bg-black/5 dark:text-gray-400 dark:hover:bg-white/10"
              aria-label="Volver al monitor"
            >
              <ArrowLeft className="h-4 w-4" />
            </Link>
            <div className="min-w-0 flex-1">
              <h1 className="truncate text-[18px] font-bold tracking-[-0.03em] text-gray-900 dark:text-gray-50">{chat ? chat.nombre : "Staff Bot"}</h1>
              <p className="text-[13px] text-gray-600 dark:text-gray-400">
                {chat ? `${chat.franquicia} · ${chat.mensajes.length} mensajes` : "Cargando…"}
              </p>
            </div>
            {fallos > 0 && (
              <span className="flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-1 text-[12px] font-semibold text-amber-700 dark:text-amber-300">
                <TriangleAlert className="h-3.5 w-3.5" /> {fallos} fallo{fallos !== 1 ? "s" : ""}
              </span>
            )}
          </div>
        </div>

        <div className="mx-auto max-w-2xl space-y-3 p-4 md:p-8">
          {error && <p className="py-24 text-center text-[14px] text-gray-500">{error}</p>}

          {chat?.mensajes.map((m, i) => {
            const esPersona = m.role === "user";
            return (
              <div key={i} className={cn("flex gap-2", esPersona ? "justify-end" : "justify-start")}>
                {!esPersona && (
                  <div className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-gray-900 dark:bg-white/20">
                    <Bot className="h-3.5 w-3.5 text-white" strokeWidth={1.5} />
                  </div>
                )}
                <div className={cn("max-w-[85%]", esPersona ? "items-end" : "items-start")}>
                  <div
                    className={cn(
                      "whitespace-pre-wrap break-words rounded-2xl px-4 py-2.5 text-[14px] leading-relaxed",
                      esPersona
                        ? "rounded-br-md bg-[var(--acento)] text-white"
                        : m.fallo
                          ? cn("rounded-bl-md border border-amber-300/70 bg-amber-50 text-gray-900", anterior(m) && "opacity-50")
                          : "cristal rounded-bl-md text-gray-900 dark:text-gray-50",
                    )}
                  >
                    {m.content}
                  </div>
                  {m.botones.length > 0 && (
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {m.botones.map((b, bi) => (
                        <span key={bi} className="cristal rounded-full px-2.5 py-0.5 text-[11px] font-medium text-gray-700 dark:text-gray-300">
                          {b}
                        </span>
                      ))}
                    </div>
                  )}
                  <p className={cn("mt-1 text-[11px] text-gray-500", esPersona ? "text-right" : "text-left")} title={hora(m.at)}>
                    {hora(m.at)} · {hace(m.at)}{m.fallo && anterior(m) ? " · fallo antes del conteo" : ""}
                  </p>
                </div>
                {esPersona && (
                  <div className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-[color-mix(in_oklab,var(--acento)_16%,transparent)]">
                    <User className="h-3.5 w-3.5 text-[color:var(--acento-texto)]" strokeWidth={1.5} />
                  </div>
                )}
              </div>
            );
          })}
          <div ref={fondo} />
        </div>
      </div>
    </PageTransition>
  );
}
