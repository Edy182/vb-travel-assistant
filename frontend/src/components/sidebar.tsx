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
  const { is_admin: esAdmin, bot_clientes_activo: chatClientes, es_dueno: esDueno } = useSesion();
  const secciones = SECCIONES.filter(
    (s) => !s.soloConChatClientes || chatClientes
  ).map((s) =>
    // «Equipo» solo para los dueños de la franquicia (quien agrega o quita gente del bot).
    s.items[0]?.href === "/dashboard" && esDueno
      ? { ...s, items: [...s.items, { href: "/dashboard/equipo", icon: Users, label: "Equipo" }] }
      : s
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
          "fixed inset-y-0 left-0 z-50 flex flex-col border-r border-gray-200 bg-white",
          "transition-[transform,width] duration-300 ease-[cubic-bezier(0.23,1,0.32,1)]",
          "md:translate-x-0",
          // Mobile: full 260px; Desktop: 260 or 68 depending on collapsed
          "w-[260px]",
          narrow ? "md:w-[68px]" : "md:w-[260px]",
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        )}

        role="navigation"
        aria-label="Navegación principal"
      >
        {/* Brand row. On desktop-collapsed, hide the wordmark + bell and
            show only a centered toggle. On mobile + desktop-expanded,
            show the normal brand + bell + (mobile-only) close button. */}
        <div className={cn("flex h-16 items-center px-4", narrow ? "md:justify-center md:px-2" : "justify-between px-6")}>
          <VoyageWordmark className={cn("text-rose-600", narrow && "md:hidden")} />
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

        <nav className={cn("flex flex-1 flex-col gap-y-4 overflow-y-auto py-4", narrow ? "md:px-2" : "px-3")}>
          {secciones.map((section, si) => (
            <div key={si} className={cn(si > 0 && "mt-6")}>
              {section.label && (
                <p
                  className={cn(
                    "px-2 pb-2 text-xs font-medium text-gray-500 dark:text-gray-500",
                    narrow && "md:hidden"
                  )}
                >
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
                      title={narrow ? item.label : undefined}
                      className={cn(
                        "group flex items-center gap-x-2.5 rounded-md p-2 text-sm font-medium transition",
                        "hover:bg-gray-200/50 dark:hover:bg-gray-900",
                        narrow ? "md:justify-center" : "",
                        // El template marca lo activo solo con el color del
                        // texto. En la práctica no se ve: a un vistazo no
                        // sabes en qué sección estás. Se le agrega el mismo
                        // gris que el template usa para el ratón encima —su
                        // propio token, no uno inventado— y el rosa se queda
                        // en el texto y el ícono.
                        // Las dos señales: el sombreado rosa Y la letra en
                        // rosa. El template usa solo el color del texto y no
                        // se distingue de un vistazo; el sombreado solo, sin
                        // color en la letra, se sentía apagado.
                        isActive
                          ? "bg-rose-50 text-rose-600 dark:bg-rose-500/10 dark:text-rose-500"
                          : "text-gray-700 dark:text-gray-300"
                      )}
                    >
                      <Icon className="size-5 shrink-0" aria-hidden="true" />
                      <span className={cn(narrow && "md:hidden")}>{item.label}</span>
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
