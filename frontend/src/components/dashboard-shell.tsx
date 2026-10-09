"use client";

import { useEffect, useState } from "react";
import { Menu } from "lucide-react";
import { FotoDeFondo } from "@/components/franja-cargable";
import { Sidebar } from "@/components/sidebar";
import { VoyageWordmark } from "@/components/logo";
import { SISTEMA } from "@/components/tremor/shell";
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
  const [collapsed, setCollapsed] = useState(false);
  const { ver_como: verComo } = useSesion();

  // Hydrate from localStorage. Avoid SSR/CSR mismatch by deferring to
  // useEffect rather than reading localStorage during initial render.
  useEffect(() => {
    try {
      const stored = window.localStorage.getItem(COLLAPSE_KEY);
      if (stored === "1") setCollapsed(true);
    } catch {}
  }, []);

  // Los menús y diálogos de Radix se pintan en el `body`, fuera de `.dark` del layout: la clase también va en la raíz del documento mientras el
  // panel está abierto (y se quita al salir, para que el login y las páginas legales sigan claros).
  useEffect(() => {
    document.documentElement.classList.add("dark");
    return () => document.documentElement.classList.remove("dark");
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
    <div style={SISTEMA} className="relative flex min-h-screen">
      <FotoDeFondo />
      <Sidebar
        mobileOpen={mobileOpen}
        onMobileClose={() => setMobileOpen(false)}
        collapsed={collapsed}
        onToggleCollapsed={toggleCollapsed}
      />

      {/* Mobile-only top bar with hamburger + brand. */}
      <div
        className="fixed inset-x-0 top-0 z-30 flex h-14 items-center gap-3 border-b border-white/10 bg-black/40 px-4 backdrop-blur-2xl md:hidden"
        style={{ boxShadow: "0 1px 3px rgba(0,0,0,0.03)" }}
      >
        <button
          type="button"
          onClick={() => setMobileOpen(true)}
          className="flex h-10 w-10 items-center justify-center rounded-lg text-white/80 transition-colors hover:bg-white/10 active:bg-white/15"
          aria-label="Abrir menú de navegación"
          aria-expanded={mobileOpen}
          aria-controls="dashboard-sidebar"
        >
          <Menu className="h-5 w-5" strokeWidth={1.75} />
        </button>
        <VoyageWordmark className="text-[#3b82f6]" />
      </div>

      <main
        className={
          "relative z-10 min-w-0 flex-1 pt-14 transition-[margin] duration-300 ease-[cubic-bezier(0.23,1,0.32,1)] md:pt-0 " +
          (collapsed ? "md:ml-[68px]" : "md:ml-[260px]")
        }
        role="main"
        aria-label="Contenido principal"
      >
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
    </div>
  );
}
