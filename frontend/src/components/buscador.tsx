"use client";

/**
 * La barra superior del panel y su buscador (⌘K o Ctrl+K), del diseño nuevo (Altitude, v0).
 *
 * El buscador salta a una pantalla del panel o a un cliente. Lo que busca es lo real: las pantallas que esta persona puede ver (las mismas reglas del menú)
 * y los clientes de la franquicia, que se piden la primera vez que se abre. Un cliente lleva a Viajes ya buscado por su nombre (`?q=`). Sin permiso de
 * «ver todo» no hay clientes que traer y solo salen las pantallas.
 *
 * «Nueva cotización» abre el formulario de `nueva-operacion.tsx` (2026-10-18): el panel también registra, no solo WhatsApp. Del diseño original NO se trajo la campana (no hay avisos que dar).
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowUpRight, Bell, Command, Plus, Search, Users } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { getClientes } from "@/lib/api";
import { useSesion } from "@/hooks/useSesion";
import { SelectorDeTema } from "@/components/tema";

interface Destino {
  clave: string;
  titulo: string;
  detalle: string;
  href: string;
  tipo: "pantalla" | "cliente";
}

const PANTALLAS: { titulo: string; href: string; ver: "todo" | "comisiones" | "siempre" | "dueno" }[] = [
  { titulo: "Resumen", href: "/dashboard", ver: "todo" },
  { titulo: "Viajes", href: "/dashboard/viajes", ver: "siempre" },
  { titulo: "Clientes", href: "/dashboard/clientes", ver: "todo" },
  { titulo: "Comisiones", href: "/dashboard/comisiones", ver: "comisiones" },
  { titulo: "Reportes", href: "/dashboard/reportes", ver: "todo" },
  { titulo: "Equipo", href: "/dashboard/equipo", ver: "dueno" },
  { titulo: "Recordatorios", href: "/dashboard/recordatorios", ver: "siempre" },
];

const sinAcentos = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

function iniciales(nombre: string) {
  const p = nombre.trim().split(/\s+/).filter(Boolean);
  return ((p[0]?.[0] ?? "?") + (p[1]?.[0] ?? "")).toUpperCase();
}

export function BarraSuperior({ onNueva }: { onNueva: () => void }) {
  const [abierto, setAbierto] = useState(false);
  const { nombre, permisos, es_dueno: esDueno, ver_como: verComo } = useSesion();

  useEffect(() => {
    const alTeclear = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setAbierto((a) => !a);
      }
    };
    window.addEventListener("keydown", alTeclear);
    return () => window.removeEventListener("keydown", alTeclear);
  }, []);

  return (
    <>
      <header className="sticky top-0 z-10 hidden h-16 items-center justify-between gap-4 border-b border-slate-200/80 bg-white/90 px-5 backdrop-blur-md md:flex sm:px-8">
        <button
          type="button"
          onClick={() => setAbierto(true)}
          className="flex h-9 min-w-0 max-w-sm flex-1 items-center gap-2 whitespace-nowrap rounded-md border border-slate-200/80 bg-white px-3 text-left text-xs text-slate-500 shadow-sm transition hover:border-cyan-400 hover:text-slate-900"
        >
          <Search className="size-3.5 shrink-0" />
          <span className="truncate">Buscar clientes, viajes…</span>
          <kbd className="ml-auto flex items-center gap-0.5 rounded border border-slate-200/80 bg-slate-50 px-1.5 py-0.5 font-mono text-[10px] text-slate-500">
            <Command className="size-2.5" />K
          </kbd>
        </button>
        <div className="flex items-center gap-2">
          <SelectorDeTema />
          <button type="button" disabled title="Próximamente" aria-label="Notificaciones" className="flex size-9 cursor-not-allowed items-center justify-center rounded-md text-slate-400">
            <Bell className="size-4" />
          </button>
          <Button
            size="sm"
            disabled={Boolean(verComo)}
            onClick={onNueva}
            title={verComo ? "Estás viendo la franquicia de otra persona: solo lectura" : "Registrar una cotización o una venta"}
            className="h-9 gap-1.5 rounded-md bg-gradient-to-r from-cyan-500 to-blue-600 px-3 text-xs font-semibold text-white shadow-[0_6px_20px_rgba(8,145,178,.24)] disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Plus className="size-3.5" /> Nueva cotización
          </Button>
          {nombre ? (
            <Avatar className="ml-1 size-8">
              <AvatarFallback className="bg-slate-100 text-[10px]">{iniciales(nombre)}</AvatarFallback>
            </Avatar>
          ) : null}
        </div>
      </header>
      {abierto ? <Buscador alCerrar={() => setAbierto(false)} verTodo={permisos.ver_todo} verComisiones={permisos.ver_comisiones} esDueno={esDueno} /> : null}
    </>
  );
}

function Buscador({ alCerrar, verTodo, verComisiones, esDueno }: { alCerrar: () => void; verTodo: boolean; verComisiones: boolean; esDueno: boolean }) {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [clientes, setClientes] = useState<{ id: number; nombre: string }[]>([]);
  const [indice, setIndice] = useState(0);
  const lista = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!verTodo) return;
    let vivo = true;
    getClientes()
      .then((c: { id: number; nombre: string }[]) => vivo && setClientes(c))
      .catch(() => {});
    return () => {
      vivo = false;
    };
  }, [verTodo]);

  const resultados = useMemo<Destino[]>(() => {
    const t = sinAcentos(q.trim());
    const pantallas: Destino[] = PANTALLAS.filter((p) => p.ver === "siempre" || (p.ver === "todo" && verTodo) || (p.ver === "comisiones" && verComisiones) || (p.ver === "dueno" && esDueno))
      .filter((p) => !t || sinAcentos(p.titulo).includes(t))
      .map((p) => ({ clave: p.href, titulo: p.titulo, detalle: "Pantalla", href: p.href, tipo: "pantalla" }));
    const personas: Destino[] = t
      ? clientes
          .filter((c) => sinAcentos(c.nombre).includes(t))
          .slice(0, 6)
          .map((c) => ({ clave: `c${c.id}`, titulo: c.nombre, detalle: "Cliente · ver sus viajes", href: `/dashboard/viajes?q=${encodeURIComponent(c.nombre)}`, tipo: "cliente" }))
      : [];
    return [...personas, ...pantallas];
  }, [q, clientes, verTodo, verComisiones, esDueno]);

  const ir = (d: Destino) => {
    alCerrar();
    router.push(d.href);
  };

  const alTeclear = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") alCerrar();
    else if (e.key === "ArrowDown") {
      e.preventDefault();
      setIndice((i) => Math.min(i + 1, resultados.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setIndice((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter" && resultados[indice]) {
      e.preventDefault();
      ir(resultados[indice]);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-slate-950/30 p-5 pt-24 backdrop-blur-sm" onClick={alCerrar} role="dialog" aria-modal="true" aria-label="Buscador">
      <div className="w-full max-w-lg rounded-lg border border-slate-200/80 bg-white p-2 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 border-b border-slate-200/80 px-3 py-3">
          <Search className="size-4 text-slate-500" />
          <input
            autoFocus
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setIndice(0);
            }}
            onKeyDown={alTeclear}
            placeholder="Busca un cliente o una pantalla…"
            className="flex-1 bg-transparent text-sm outline-none placeholder:text-slate-500"
          />
          <kbd className="font-mono text-[10px] text-slate-500">ESC</kbd>
        </div>
        <div ref={lista} className="max-h-80 overflow-y-auto p-2 text-[11px] text-slate-500">
          {resultados.length === 0 ? (
            <p className="px-2 py-6 text-center text-slate-500">Nada con «{q}».</p>
          ) : (
            resultados.map((d, i) => (
              <button
                key={d.clave}
                type="button"
                onMouseEnter={() => setIndice(i)}
                onClick={() => ir(d)}
                className={`flex w-full items-center gap-3 rounded px-2 py-2.5 text-left transition ${i === indice ? "bg-slate-50 text-slate-900" : ""}`}
              >
                {d.tipo === "cliente" ? (
                  <Avatar className="size-6">
                    <AvatarFallback className="bg-slate-100 text-[10px]">{iniciales(d.titulo)}</AvatarFallback>
                  </Avatar>
                ) : (
                  <Users className="size-4 text-slate-500" />
                )}
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-xs font-medium text-slate-900">{d.titulo}</span>
                  <span className="block text-[10px] text-slate-500">{d.detalle}</span>
                </span>
                <ArrowUpRight className="size-3 text-slate-500" />
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
