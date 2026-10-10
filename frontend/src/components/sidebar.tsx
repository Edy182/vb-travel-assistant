"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion } from "framer-motion";
import { useEffect } from "react";
import { guardarTema, useTema } from "@/lib/tema";
import {
  LayoutDashboard,
  Receipt,
  Users,
  Wallet,
  BarChart3,
  Shield,
  KeyRound,
  LogOut,
  X,
  PanelLeftClose,
  PanelLeftOpen,
  Moon,
  Sun,
  type LucideIcon,
} from "lucide-react";
import { useSesion } from "@/hooks/useSesion";
import { cn } from "@/lib/utils";
import { VoyageWordmark } from "@/components/logo";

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
// Una sección puede llevar título (`label`); hoy hay una sola y no lo lleva (la de «Chat web» se retiró con el bot viejo, 2026-10-06).
const SECCIONES: { label?: string; items: { href: string; icon: LucideIcon; label: string }[] }[] = [
  {
    items: [
      { href: "/dashboard", icon: LayoutDashboard, label: "Resumen" },
      { href: "/dashboard/viajes", icon: Receipt, label: "Viajes" },
      { href: "/dashboard/clientes", icon: Users, label: "Clientes" },
      { href: "/dashboard/comisiones", icon: Wallet, label: "Comisiones" },
      { href: "/dashboard/reportes", icon: BarChart3, label: "Reportes" },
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

  // Arranca en false para que la sección de sistema no parpadee visible
  // mientras se resuelve la sesión.
  const { is_admin: esAdmin, es_dueno: esDueno, restringido, permisos } = useSesion();
  // El staff solo ve sus viajes y lo que el dueño le haya permitido: ver todo (resumen, clientes, reportes) y ver las comisiones.
  const puede = (href: string) =>
    href === "/dashboard/comisiones" ? permisos.ver_comisiones : ["/dashboard", "/dashboard/clientes", "/dashboard/reportes"].includes(href) ? permisos.ver_todo : true;
  const secciones = (restringido ? SECCIONES.map((s) => ({ ...s, items: s.items.filter((i) => puede(i.href)) })) : SECCIONES).map((s) =>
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

  // Mobile drawer always shows full sidebar; only desktop respects the
  // `collapsed` flag. We gate with a media-query-aware class below.
  const narrow = collapsed;
  const tema = useTema();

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
          "cristal fixed inset-y-0 left-0 z-50 flex flex-col rounded-none border-y-0 border-l-0",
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
          <VoyageWordmark className={cn("text-[color:var(--acento-texto)]", narrow && "md:hidden")} />
          <div className={cn("flex items-center gap-1", narrow && "md:hidden")}>
            {/* Desktop collapse toggle — lives next to the bell when
                expanded. Hidden on mobile (mobile uses the X button). */}
            <button
              type="button"
              onClick={onToggleCollapsed}
              className="hidden h-8 w-8 items-center justify-center rounded-lg text-gray-600 transition-colors hover:bg-black/5 md:flex dark:text-white/70 dark:hover:bg-white/10"
              aria-label="Contraer menú"
              title="Contraer menú"
            >
              <PanelLeftClose className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={onMobileClose}
              className="flex h-8 w-8 items-center justify-center rounded-lg text-gray-600 hover:bg-black/5 md:hidden dark:text-white/70 dark:hover:bg-white/10"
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
              className="hidden h-9 w-9 items-center justify-center rounded-lg text-gray-600 transition-colors hover:bg-black/5 md:flex dark:text-white/70 dark:hover:bg-white/10"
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
                        "hover:bg-black/5 dark:hover:bg-white/10",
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
                          ? "bg-[color-mix(in_oklab,var(--acento)_16%,transparent)] text-[color:var(--acento-texto)]"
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
        <div className={cn("border-t border-black/10 py-3 dark:border-white/10", narrow ? "md:px-2" : "px-3")}>
          {esAdmin && (
            <Link
              href="/dashboard/admin"
              onClick={onMobileClose}
              title={narrow ? "Administración" : undefined}
              aria-current={pathname.startsWith("/dashboard/admin") ? "page" : undefined}
              className={cn(
                "flex h-9 items-center rounded-lg text-[14px] font-medium transition-colors duration-200",
                pathname.startsWith("/dashboard/admin")
                  ? "text-gray-900 dark:text-white"
                  : "text-gray-500 hover:text-gray-900 dark:text-white/60 dark:hover:text-white",
                narrow ? "md:justify-center md:px-0 gap-3 px-3" : "gap-3 px-3"
              )}
            >
              <Shield className="h-[16px] w-[16px]" strokeWidth={1.5} />
              <span className={cn(narrow && "md:hidden")}>Administración</span>
            </Link>
          )}
          <button
            type="button"
            onClick={() => guardarTema(tema === "oscuro" ? "claro" : "oscuro")}
            title={narrow ? (tema === "oscuro" ? "Vidrio claro" : "Vidrio oscuro") : undefined}
            className={cn(
              "flex h-9 w-full items-center rounded-lg text-[14px] font-medium text-gray-500 transition-colors duration-200 hover:text-gray-900 dark:text-white/60 dark:hover:text-white",
              narrow ? "md:justify-center md:px-0 gap-3 px-3" : "gap-3 px-3"
            )}
          >
            {tema === "oscuro" ? <Sun className="h-[16px] w-[16px]" strokeWidth={1.5} /> : <Moon className="h-[16px] w-[16px]" strokeWidth={1.5} />}
            <span className={cn(narrow && "md:hidden")}>{tema === "oscuro" ? "Vidrio claro" : "Vidrio oscuro"}</span>
          </button>
          <Link
            href="/dashboard/cuenta"
            onClick={onMobileClose}
            title={narrow ? "Mi contraseña" : undefined}
            aria-current={pathname.startsWith("/dashboard/cuenta") ? "page" : undefined}
            className={cn(
              "flex h-9 items-center rounded-lg text-[14px] font-medium transition-colors duration-200",
              pathname.startsWith("/dashboard/cuenta") ? "text-gray-900 dark:text-white" : "text-gray-500 hover:text-gray-900 dark:text-white/60 dark:hover:text-white",
              narrow ? "md:justify-center md:px-0 gap-3 px-3" : "gap-3 px-3"
            )}
          >
            <KeyRound className="h-[16px] w-[16px]" strokeWidth={1.5} />
            <span className={cn(narrow && "md:hidden")}>Mi contraseña</span>
          </Link>
          <a
            href="/logout"
            title={narrow ? "Cerrar sesión" : undefined}
            className={cn(
              "flex h-9 items-center rounded-lg text-[14px] font-medium text-gray-500 transition-colors duration-200 hover:text-gray-900 dark:text-white/60 dark:hover:text-white",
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
