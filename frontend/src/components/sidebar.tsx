"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion } from "framer-motion";
import { useSyncExternalStore, useEffect } from "react";
import {
  Inbox,
  Clock,
  BarChart3,
  Monitor,
  AlertTriangle,
  Users,
  LogOut,
  Bell,
  BellOff,
  X,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { VoyageWordmark } from "@/components/logo";
import {
  toggleMuted,
  requestNotificationPermission,
  subscribeMuted,
  getMutedSnapshot,
  getMutedServerSnapshot,
} from "@/components/notifications-host";

const sections = [
  {
    items: [
      { href: "/dashboard", icon: Inbox, label: "Pendientes" },
      { href: "/dashboard/history", icon: Clock, label: "Historial" },
      { href: "/dashboard/metrics", icon: BarChart3, label: "Métricas" },
    ],
  },
  {
    label: "Sistema",
    items: [
      { href: "/dashboard/monitor", icon: Monitor, label: "Monitor" },
      { href: "/dashboard/errors", icon: AlertTriangle, label: "Errores" },
      { href: "/dashboard/admin", icon: Users, label: "Franquicias" },
    ],
  },
];

interface SidebarProps {
  /** Whether the mobile drawer is open. Ignored on desktop where the
   *  sidebar is always visible. */
  mobileOpen?: boolean;
  /** Called when the user dismisses the mobile drawer (backdrop click,
   *  close button, or selecting a nav item). */
  onMobileClose?: () => void;
}

export function Sidebar({ mobileOpen = false, onMobileClose }: SidebarProps) {
  const pathname = usePathname();
  // Read mute state via useSyncExternalStore so React re-renders the bell
  // icon whenever localStorage flips. This is the React-19 pattern for
  // reading from a non-React data source and avoids the
  // "setState in useEffect" antipattern.
  const muted = useSyncExternalStore(subscribeMuted, getMutedSnapshot, getMutedServerSnapshot);

  // Lock body scroll while the mobile drawer is open so the page behind
  // the backdrop doesn't scroll.
  useEffect(() => {
    if (typeof document === "undefined") return;
    if (!mobileOpen) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, [mobileOpen]);

  function handleBellClick() {
    const next = toggleMuted();
    if (!next) {
      // Unmuting — also try to ensure browser permission is granted so
      // the user gets the full experience.
      requestNotificationPermission().catch(() => {});
    }
  }

  return (
    <>
      {/* Mobile backdrop — covers everything when drawer is open. */}
      <div
        className={cn(
          "fixed inset-0 z-40 bg-black/30 backdrop-blur-sm transition-opacity duration-200 md:hidden",
          mobileOpen ? "opacity-100" : "pointer-events-none opacity-0"
        )}
        onClick={onMobileClose}
        aria-hidden="true"
      />
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-50 flex w-[260px] flex-col border-r border-white/60 bg-white/95 backdrop-blur-2xl transition-transform duration-300 ease-[cubic-bezier(0.23,1,0.32,1)]",
          "md:bg-white/60 md:translate-x-0",
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        )}
        style={{
          boxShadow: "1px 0 12px rgba(0,0,0,0.03), inset -1px 0 0 rgba(255,255,255,0.5)",
        }}
        role="navigation"
        aria-label="Navegación principal"
      >
        {/* Brand row — close button only on mobile */}
        <div className="flex h-16 items-center justify-between px-6">
          <VoyageWordmark className="text-[#3b82f6]" />
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={handleBellClick}
              className={cn(
                "flex h-8 w-8 items-center justify-center rounded-lg transition-colors",
                muted ? "text-[#bbb] hover:bg-black/[0.04]" : "text-[#635bff] hover:bg-purple-50"
              )}
              title={muted ? "Notificaciones silenciadas" : "Notificaciones activas"}
              aria-label={muted ? "Activar notificaciones" : "Silenciar notificaciones"}
              aria-pressed={muted}
            >
              {muted ? <BellOff className="h-4 w-4" /> : <Bell className="h-4 w-4" />}
            </button>
            <button
              type="button"
              onClick={onMobileClose}
              className="flex h-8 w-8 items-center justify-center rounded-lg text-[#666] hover:bg-black/[0.04] md:hidden"
              aria-label="Cerrar menú"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto px-3 pt-2">
        {sections.map((section, si) => (
          <div key={si} className={cn(si > 0 && "mt-8")}>
            {section.label && (
              <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.12em] text-[#aaa]">
                {section.label}
              </p>
            )}
            <div className="space-y-1">
              {section.items.map((item) => {
                const isActive =
                  pathname === item.href ||
                  (item.href !== "/dashboard" && pathname.startsWith(item.href));
                const Icon = item.icon;

                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={onMobileClose}
                    aria-label={item.label}
                    aria-current={isActive ? "page" : undefined}
                    className={cn(
                      "group relative flex h-9 items-center gap-3 rounded-lg px-3 text-[13px] font-medium",
                      "transition-all duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]",
                      isActive
                        ? "text-[#0a0a0a]"
                        : "text-[#888] hover:text-[#555]"
                    )}
                  >
                    {isActive && (
                      <motion.div
                        layoutId="nav-pill"
                        className="absolute inset-0 rounded-lg"
                        style={{
                          background: "linear-gradient(135deg, rgba(99,91,255,0.08) 0%, rgba(118,75,162,0.06) 100%)",
                          boxShadow: "0 0 0 1px rgba(99,91,255,0.1), 0 1px 3px rgba(99,91,255,0.06)",
                        }}
                        transition={{
                          type: "spring",
                          stiffness: 380,
                          damping: 28,
                        }}
                      />
                    )}
                    <Icon
                      className={cn(
                        "relative z-10 h-[16px] w-[16px] shrink-0 transition-colors duration-200",
                        isActive ? "text-[#635bff]" : "text-[#bbb] group-hover:text-[#888]"
                      )}
                      strokeWidth={isActive ? 2 : 1.5}
                    />
                    <span className="relative z-10">{item.label}</span>
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

        {/* Footer */}
        <div className="border-t border-black/[0.04] px-3 py-3">
          <a
            href="/logout"
            className="flex h-9 items-center gap-3 rounded-lg px-3 text-[13px] font-medium text-[#aaa] transition-colors duration-200 hover:text-[#666]"
          >
            <LogOut className="h-[16px] w-[16px]" strokeWidth={1.5} />
            Cerrar sesión
          </a>
        </div>
      </aside>
    </>
  );
}
