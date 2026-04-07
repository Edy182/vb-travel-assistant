"use client";

import { useState } from "react";
import { Menu } from "lucide-react";
import { Sidebar } from "@/components/sidebar";
import { VoyageWordmark } from "@/components/logo";

/**
 * DashboardShell owns the mobile sidebar drawer state. On desktop the
 * sidebar is always visible (md:translate-x-0); on mobile it slides in
 * over the content when the hamburger in the mobile header is tapped.
 *
 * Why a single client component instead of state in dashboard/layout.tsx:
 * the layout file is a Server Component and we want to keep it that way
 * (so the navigation chrome can be statically rendered). All the client
 * state lives here.
 */
export function DashboardShell({ children }: { children: React.ReactNode }) {
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <div className="relative flex min-h-screen">
      <Sidebar mobileOpen={mobileOpen} onMobileClose={() => setMobileOpen(false)} />

      {/* Mobile-only top bar with hamburger + brand. Hidden on md+ where
          the sidebar is always visible. */}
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
        <VoyageWordmark className="text-[#3b82f6]" />
      </div>

      <main
        className="flex-1 pt-14 md:ml-[260px] md:pt-0"
        role="main"
        aria-label="Contenido principal"
      >
        {children}
      </main>
    </div>
  );
}
