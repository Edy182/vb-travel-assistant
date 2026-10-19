"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Menu } from "lucide-react";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Sidebar } from "@/components/sidebar";
import { VoyageLogo } from "@/components/logo";
import { SISTEMA } from "@/components/tremor/shell";
import { BarraSuperior } from "@/components/buscador";
import { BarraInferior } from "@/components/barra-inferior";
import { NuevaOperacion } from "@/components/nueva-operacion";
import { useSesion } from "@/hooks/useSesion";
import { salirDeVerComo } from "@/lib/api";

const COLLAPSE_KEY = "voyage:sidebar:collapsed";

/**
 * DashboardShell owns the mobile drawer state AND the desktop collapsed
 * state. On desktop the sidebar is always visible; the user can toggle
 * between a wide (260px, icon+label) and narrow (68px, icon-only) mode.
 * The preference is persisted to localStorage.
 */
export function DashboardShell({ children }: { children: React.ReactNode }) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [nueva, setNueva] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const { ver_como: verComo, nombre } = useSesion();
  const iniciales = (nombre ?? "").trim().split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]).join("").toUpperCase();

  // Las fuentes del sistema solo mientras el panel está abierto (ver `html.panel` en globals.css).
  useEffect(() => {
    document.documentElement.classList.add("panel");
    return () => document.documentElement.classList.remove("panel");
  }, []);

  // Hydrate from localStorage. Avoid SSR/CSR mismatch by deferring to
  // useEffect rather than reading localStorage during initial render.
  useEffect(() => {
    try {
      const stored = window.localStorage.getItem(COLLAPSE_KEY);
      if (stored === "1") setCollapsed(true);
    } catch {}
  }, []);

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try { window.localStorage.setItem(COLLAPSE_KEY, next ? "1" : "0"); } catch {}
      return next;
    });
  };

  return (
    // La escala va aquí, en la raíz del panel, y no en cada pantalla.
    // `globals.css` pone la raíz del documento en 10px y todo lo que use la
    // escala de Tailwind sale al 62%. Estaba compensado dentro de `Fondo`,
    // que envuelve el contenido pero NO el menú — por eso el sidebar salía
    // con letra de 8.75px. Envolviendo el panel entero, nada se queda fuera.
    <div style={SISTEMA} className="relative flex min-h-screen overflow-x-hidden">
      <Sidebar
        mobileOpen={mobileOpen}
        onMobileClose={() => setMobileOpen(false)}
        collapsed={collapsed}
        onToggleCollapsed={toggleCollapsed}
      />

      {/* Mobile-only top bar: hamburger on the left, the brand centered, the avatar on the right (three equal columns keep the brand centered). */}
      <div
        className="fixed inset-x-0 top-0 z-30 grid h-14 grid-cols-[44px_1fr_44px] items-center border-b border-white/60 bg-white/85 px-4 backdrop-blur-2xl md:hidden"
        style={{ boxShadow: "0 1px 3px rgba(0,0,0,0.03)" }}
      >
        <button
          type="button"
          onClick={() => setMobileOpen(true)}
          className="flex size-11 items-center justify-center rounded-lg text-[#444] transition-colors hover:bg-black/[0.04] active:scale-95 active:bg-black/[0.06]"
          aria-label="Abrir menú de navegación"
          aria-expanded={mobileOpen}
          aria-controls="dashboard-sidebar"
        >
          <Menu className="h-5 w-5" strokeWidth={1.75} />
        </button>
        {/* La misma marca que el menú de la computadora (ficha cian con la brújula oscura). */}
        <div className="flex items-center justify-center gap-2.5">
          <div className="flex size-8 items-center justify-center rounded-lg bg-cyan-300 text-gray-900 shadow-[0_0_24px_rgba(34,211,238,.3)]">
            <VoyageLogo size={18} />
          </div>
          <span className="text-sm font-semibold tracking-tight text-gray-900">Voyage</span>
        </div>
        {nombre ? (
          <Link href="/dashboard/cuenta" aria-label="Mi cuenta" className="flex size-11 items-center justify-center justify-self-end rounded-full transition active:scale-95">
            <Avatar className="size-8">
              <AvatarFallback className="bg-slate-100 text-xs">{iniciales}</AvatarFallback>
            </Avatar>
          </Link>
        ) : null}
      </div>

      <main
        className={
          "min-w-0 flex-1 pt-14 pb-[calc(5rem+env(safe-area-inset-bottom))] transition-[margin] duration-300 ease-[cubic-bezier(0.23,1,0.32,1)] md:pt-0 md:pb-0 " +
          (collapsed ? "md:ml-[68px]" : "md:ml-[240px]")
        }
        role="main"
        aria-label="Contenido principal"
      >
        <BarraSuperior onNueva={() => setNueva(true)} />
        {verComo && (
          <div role="status" className="sticky top-14 z-40 flex flex-wrap items-center justify-between gap-2 bg-amber-100 px-4 py-2 text-sm text-amber-900 md:top-0">
            <span>
              Estás viendo la franquicia <strong>{verComo.nombre}</strong>. Solo lectura: no se puede cambiar nada.
            </span>
            <button
              type="button"
              className="rounded border border-amber-400 bg-white px-2 py-0.5 font-medium"
              onClick={async () => {
                await salirDeVerComo();
                window.location.href = "/dashboard/admin";
              }}
            >
              Salir
            </button>
          </div>
        )}
        {children}
      </main>
      <BarraInferior onMas={() => setMobileOpen(true)} />
      <NuevaOperacion abierto={nueva} onCambio={setNueva} />
    </div>
  );
}
