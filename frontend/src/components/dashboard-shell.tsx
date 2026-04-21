"use client";

import { useEffect, useState } from "react";
import { Menu } from "lucide-react";
import { Sidebar } from "@/components/sidebar";
import { VoyageWordmark } from "@/components/logo";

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
    <div className="relative flex min-h-screen">
      <Sidebar
        mobileOpen={mobileOpen}
        onMobileClose={() => setMobileOpen(false)}
        collapsed={collapsed}
        onToggleCollapsed={toggleCollapsed}
      />

      {/* Mobile-only top bar with hamburger + brand. */}
      <div
        className="fixed inset-x-0 top-0 z-30 flex h-14 items-center gap-3 border-b border-white/60 bg-white/85 px-4 backdrop-blur-2xl md:hidden"
        style={{ boxShadow: "0 1px 3px rgba(0,0,0,0.03)" }}
      >
        <button
          type="button"
          onClick={() => setMobileOpen(true)}
          className="flex h-10 w-10 items-center justify-center rounded-lg text-[#444] transition-colors hover:bg-black/[0.04] active:bg-black/[0.06]"
          aria-label="Abrir menú de navegación"
          aria-expanded={mobileOpen}
          aria-controls="dashboard-sidebar"
        >
          <Menu className="h-5 w-5" strokeWidth={1.75} />
        </button>
        <VoyageWordmark className="text-[#ec4899]" />
      </div>

      <main
        className={
          "flex-1 pt-14 transition-[margin] duration-300 ease-[cubic-bezier(0.23,1,0.32,1)] md:pt-0 " +
          (collapsed ? "md:ml-[68px]" : "md:ml-[260px]")
        }
        role="main"
        aria-label="Contenido principal"
      >
        {children}
      </main>
    </div>
  );
}
