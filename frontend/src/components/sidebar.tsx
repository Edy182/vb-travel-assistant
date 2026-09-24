"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion } from "framer-motion";
import { useSyncExternalStore, useEffect } from "react";
import {
  LayoutDashboard,
  Receipt,
  Users,
  Wallet,
  BarChart3,
  Inbox,
  Clock,
  Activity,
  Shield,
  LogOut,
  Bell,
  BellOff,
  X,
  PanelLeftClose,
  PanelLeftOpen,
} from "lucide-react";
import { useSesion } from "@/hooks/useSesion";
import { cn } from "@/lib/utils";
import { VoyageWordmark } from "@/components/logo";
import {
  toggleMuted,
  requestNotificationPermission,
  subscribeMuted,
  getMutedSnapshot,
  getMutedServerSnapshot,
} from "@/components/notifications-host";

// El menú del dueño de la franquicia. Solo lo suyo: su mes, sus viajes, su
// gente, su dinero. Nada de aquí es nuestro.
//
// "Chat web" es el bot que atiende a los clientes finales. Viene apagado por
// franquicia y el menú lo refleja: si está apagado no hay nada que mirar
// ahí, y una sección muerta enseña a ignorar el menú entero.
//
// Lo nuestro —Monitor, Errores, Franquicias— ya no vive aquí. Está en
// /admin, que es otro panel: son herramientas de operar el SaaS, no de
// operar una agencia, y mezclarlas le dice al franquiciatario que hay
// puertas que no son suyas.
const SECCIONES = [
  {
    items: [
      { href: "/dashboard", icon: LayoutDashboard, label: "Resumen" },
      { href: "/dashboard/viajes", icon: Receipt, label: "Viajes" },
      { href: "/dashboard/clientes", icon: Users, label: "Clientes" },
      { href: "/dashboard/comisiones", icon: Wallet, label: "Comisiones" },
      { href: "/dashboard/reportes", icon: BarChart3, label: "Reportes" },
    ],
  },
  {
    label: "Chat web",
    soloConChatClientes: true,
    items: [
      { href: "/dashboard/pendientes", icon: Inbox, label: "Pendientes" },
      { href: "/dashboard/history", icon: Clock, label: "Historial" },
      { href: "/dashboard/metrics", icon: Activity, label: "Métricas" },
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
  /** Whether the desktop sidebar is in narrow (icon-only) mode. Mobile
   *  drawer always renders in full (expanded) mode. */
  collapsed?: boolean;
  /** Toggle desktop collapse. */
  onToggleCollapsed?: () => void;
}

export function Sidebar({
  mobileOpen = false,
  onMobileClose,
  collapsed = false,
  onToggleCollapsed,
}: SidebarProps) {
  const pathname = usePathname();
  const muted = useSyncExternalStore(subscribeMuted, getMutedSnapshot, getMutedServerSnapshot);

  // Arranca en false para que la sección de sistema no parpadee visible
  // mientras se resuelve la sesión.
  const { is_admin: esAdmin, bot_clientes_activo: chatClientes } = useSesion();
  const secciones = SECCIONES.filter(
    (s) => !s.soloConChatClientes || chatClientes
  );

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
      requestNotificationPermission().catch(() => {});
    }
  }

  // Mobile drawer always shows full sidebar; only desktop respects the
  // `collapsed` flag. We gate with a media-query-aware class below.
  const narrow = collapsed;

  return (
    <>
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
          "fixed inset-y-0 left-0 z-50 flex flex-col border-r border-white/60 bg-white/95 backdrop-blur-2xl",
          "transition-[transform,width] duration-300 ease-[cubic-bezier(0.23,1,0.32,1)]",
          "md:bg-white/60 md:translate-x-0",
          // Mobile: full 260px; Desktop: 260 or 68 depending on collapsed
          "w-[260px]",
          narrow ? "md:w-[68px]" : "md:w-[260px]",
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        )}
        style={{
          boxShadow: "1px 0 12px rgba(0,0,0,0.03), inset -1px 0 0 rgba(255,255,255,0.5)",
        }}
        role="navigation"
        aria-label="Navegación principal"
      >
        {/* Brand row. On desktop-collapsed, hide the wordmark + bell and
            show only a centered toggle. On mobile + desktop-expanded,
            show the normal brand + bell + (mobile-only) close button. */}
        <div className={cn("flex h-16 items-center px-4", narrow ? "md:justify-center md:px-2" : "justify-between px-6")}>
          <VoyageWordmark className={cn("text-[#3b82f6]", narrow && "md:hidden")} />
          <div className={cn("flex items-center gap-1", narrow && "md:hidden")}>
            <button
              type="button"
              onClick={handleBellClick}
              className={cn(
                "flex h-8 w-8 items-center justify-center rounded-lg transition-colors",
                muted ? "text-[#bbb] hover:bg-black/[0.04]" : "text-rose-500 hover:bg-rose-50"
              )}
              title={muted ? "Notificaciones silenciadas" : "Notificaciones activas"}
              aria-label={muted ? "Activar notificaciones" : "Silenciar notificaciones"}
              aria-pressed={muted}
            >
              {muted ? <BellOff className="h-4 w-4" /> : <Bell className="h-4 w-4" />}
            </button>
            {/* Desktop collapse toggle — lives next to the bell when
                expanded. Hidden on mobile (mobile uses the X button). */}
            <button
              type="button"
              onClick={onToggleCollapsed}
              className="hidden h-8 w-8 items-center justify-center rounded-lg text-[#666] transition-colors hover:bg-black/[0.04] md:flex"
              aria-label="Contraer menú"
              title="Contraer menú"
            >
              <PanelLeftClose className="h-4 w-4" />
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
          {/* Collapsed-only expand toggle — centered, replaces the
              brand/bell row on desktop. */}
          {narrow && (
            <button
              type="button"
              onClick={onToggleCollapsed}
              className="hidden h-9 w-9 items-center justify-center rounded-lg text-[#666] transition-colors hover:bg-black/[0.04] md:flex"
              aria-label="Expandir menú"
              title="Expandir menú"
            >
              <PanelLeftOpen className="h-4 w-4" />
            </button>
          )}
        </div>

        <nav className={cn("flex-1 overflow-y-auto pt-10", narrow ? "md:px-2" : "px-3")}>
          {secciones.map((section, si) => (
            <div key={si} className={cn(si > 0 && "mt-12")}>
              {section.label && (
                <p
                  className={cn(
                    "mb-4 px-3 text-[10px] font-semibold uppercase tracking-[0.12em] text-[#aaa]",
                    narrow && "md:hidden"
                  )}
                >
                  {section.label}
                </p>
              )}
              <div className="space-y-3">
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
                      title={narrow ? item.label : undefined}
                      className={cn(
                        "group relative flex h-12 items-center rounded-lg text-[14px] font-medium",
                        "transition-all duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]",
                        narrow ? "md:justify-center md:px-0 gap-3 px-3" : "gap-3 px-3",
                        isActive ? "text-[#0a0a0a]" : "text-[#888] hover:text-[#555]"
                      )}
                    >
                      {isActive && (
                        <motion.div
                          layoutId="nav-pill"
                          className="absolute inset-0 rounded-lg"
                          style={{
                            background: "linear-gradient(135deg, rgba(245,158,11,0.12) 0%, rgba(244,63,94,0.10) 50%, rgba(192,38,211,0.10) 100%)",
                            boxShadow: "0 0 0 1px rgba(244,63,94,0.15), 0 1px 3px rgba(244,63,94,0.08)",
                          }}
                          transition={{ type: "spring", stiffness: 380, damping: 28 }}
                        />
                      )}
                      <Icon
                        className={cn(
                          "relative z-10 h-[16px] w-[16px] shrink-0 transition-colors duration-200",
                          isActive ? "text-rose-600" : "text-[#bbb] group-hover:text-[#888]"
                        )}
                        strokeWidth={isActive ? 2 : 1.5}
                      />
                      <span className={cn("relative z-10", narrow && "md:hidden")}>{item.label}</span>
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        {/* La puerta a lo nuestro. Va abajo, separada y solo para admin: es
            otro panel, no otra sección de éste. Un franquiciatario no tiene
            por qué enterarse de que existe. */}
        <div className={cn("border-t border-black/[0.04] py-3", narrow ? "md:px-2" : "px-3")}>
          {esAdmin && (
            <Link
              href="/dashboard/admin"
              onClick={onMobileClose}
              title={narrow ? "Administración" : undefined}
              aria-current={pathname.startsWith("/dashboard/admin") ? "page" : undefined}
              className={cn(
                "flex h-9 items-center rounded-lg text-[14px] font-medium transition-colors duration-200",
                pathname.startsWith("/dashboard/admin")
                  ? "text-[#0a0a0a]"
                  : "text-[#aaa] hover:text-[#666]",
                narrow ? "md:justify-center md:px-0 gap-3 px-3" : "gap-3 px-3"
              )}
            >
              <Shield className="h-[16px] w-[16px]" strokeWidth={1.5} />
              <span className={cn(narrow && "md:hidden")}>Administración</span>
            </Link>
          )}
          <a
            href="/logout"
            title={narrow ? "Cerrar sesión" : undefined}
            className={cn(
              "flex h-9 items-center rounded-lg text-[14px] font-medium text-[#aaa] transition-colors duration-200 hover:text-[#666]",
              narrow ? "md:justify-center md:px-0 gap-3 px-3" : "gap-3 px-3"
            )}
          >
            <LogOut className="h-[16px] w-[16px]" strokeWidth={1.5} />
            <span className={cn(narrow && "md:hidden")}>Cerrar sesión</span>
          </a>
        </div>
      </aside>
    </>
  );
}
