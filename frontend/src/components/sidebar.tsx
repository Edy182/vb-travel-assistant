"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion } from "framer-motion";
import { useEffect, useState } from "react";
import { getVentas } from "@/lib/api";
import {
  LayoutDashboard,
  Receipt,
  Users,
  Building2,
  Wallet,
  BarChart3,
  Shield,
  KeyRound,
  LogOut,
  X,
  PanelLeftClose,
  PanelLeftOpen,
  CalendarDays,
  Settings,
  type LucideIcon,
} from "lucide-react";
import { useSesion } from "@/hooks/useSesion";
import { cn } from "@/lib/utils";
import { VoyageLogo } from "@/components/logo";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { ChevronDown } from "lucide-react";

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
// `pronto`: lo que el diseño nuevo trae y Voyage todavía no tiene: se ve, pero no hace nada.
type Entrada = { href: string; icon: LucideIcon; label: string; pronto?: boolean };
const SECCIONES: { label?: string; items: Entrada[] }[] = [
  {
    label: "Espacio de trabajo",
    items: [
      { href: "/dashboard", icon: LayoutDashboard, label: "Resumen" },
      { href: "/dashboard/viajes", icon: Receipt, label: "Viajes" },
      { href: "/dashboard/clientes", icon: Users, label: "Clientes" },
      { href: "/dashboard/proveedores", icon: Building2, label: "Proveedores" },
      { href: "/dashboard/comisiones", icon: Wallet, label: "Comisiones" },
    ],
  },
  {
    label: "Gestión",
    items: [
      { href: "#calendario", icon: CalendarDays, label: "Calendario", pronto: true },
      { href: "/dashboard/reportes", icon: BarChart3, label: "Reportes" },
      { href: "#configuracion", icon: Settings, label: "Configuración", pronto: true },
    ],
  },
];

/** La línea de estado del pie del menú: si el navegador tiene conexión. (El diseño traía «todos los sistemas funcionan», que no es algo que se sepa desde aquí.) */
function EstadoConexion({ angosto }: { angosto: boolean }) {
  const [enLinea, setEnLinea] = useState(true);
  useEffect(() => {
    const poner = () => setEnLinea(navigator.onLine);
    poner();
    window.addEventListener("online", poner);
    window.addEventListener("offline", poner);
    return () => {
      window.removeEventListener("online", poner);
      window.removeEventListener("offline", poner);
    };
  }, []);
  return (
    <div className={cn("mb-2 flex items-center gap-2 px-3 py-1 text-[10px] text-slate-500", angosto && "md:hidden")}>
      <span className={cn("inline-block size-1.5 rounded-full", enLinea ? "animate-pulse bg-emerald-500" : "bg-red-500")} />
      {enLinea ? "Conectado" : "Sin conexión"}
    </div>
  );
}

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
  const { is_admin: esAdmin, es_dueno: esDueno, restringido, permisos, franquicia, nombre } = useSesion();
  // El staff solo ve sus viajes y lo que el dueño le haya permitido: ver todo (resumen, clientes, reportes) y ver las comisiones.
  const puede = (href: string) =>
    href === "/dashboard/comisiones" ? permisos.ver_comisiones : ["/dashboard", "/dashboard/clientes", "/dashboard/reportes"].includes(href) ? permisos.ver_todo : true;
  const secciones = (restringido ? SECCIONES.map((s) => ({ ...s, items: s.items.filter((i) => puede(i.href)) })) : SECCIONES).map((s) =>
    // «Equipo» solo para los dueños de la franquicia (quien agrega o quita gente del bot).
    s.label === "Gestión" && esDueno
      ? { ...s, items: [...s.items.filter((i) => i.href !== "#configuracion"), { href: "/dashboard/equipo", icon: Users, label: "Equipo" } as Entrada, ...s.items.filter((i) => i.href === "#configuracion")] }
      : s
  );
  // Cuántas cotizaciones esperan respuesta: el número junto a «Viajes» (en el diseño nuevo, el contador junto a «Leads & Quotes»).
  const [abiertas, setAbiertas] = useState(0);
  useEffect(() => {
    getVentas()
      .then((v: { estatus: string; opcion_oculta?: boolean }[]) => setAbiertas(v.filter((x) => x.estatus === "cotizada" && !x.opcion_oculta).length))
      .catch(() => {});
  }, []);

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
          "fixed inset-y-0 left-0 z-50 flex flex-col border-r border-slate-200/80 bg-white",
          "transition-[transform,width] duration-300 ease-[cubic-bezier(0.23,1,0.32,1)]",
          "md:translate-x-0",
          // Mobile: full 260px; Desktop: 260 or 68 depending on collapsed
          "w-[240px]",
          narrow ? "md:w-[68px]" : "md:w-[240px]",
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        )}

        role="navigation"
        aria-label="Navegación principal"
      >
        {/* Brand row. On desktop-collapsed, hide the wordmark + bell and
            show only a centered toggle. On mobile + desktop-expanded,
            show the normal brand + bell + (mobile-only) close button. */}
        <div className={cn("flex h-16 items-center border-b border-slate-200/80 px-4", narrow ? "md:justify-center md:px-2" : "justify-between px-5")}>
          <div className={cn("flex items-center gap-3", narrow && "md:hidden")}>
            <div className="flex size-8 items-center justify-center rounded-lg bg-cyan-300 text-gray-900 shadow-[0_0_24px_rgba(34,211,238,.3)]">
              <VoyageLogo size={18} />
            </div>
            <div>
              <p className="text-sm font-semibold tracking-tight text-gray-900">Voyage</p>
              <p className="font-mono text-[10px] uppercase tracking-[.2em] text-slate-500">CRM de viajes</p>
            </div>
          </div>
          <div className={cn("flex items-center gap-1", narrow && "md:hidden")}>
            {/* Desktop collapse toggle — lives next to the bell when
                expanded. Hidden on mobile (mobile uses the X button). */}
            <button
              type="button"
              onClick={onToggleCollapsed}
              className="hidden h-8 w-8 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-700 md:flex"
              aria-label="Contraer menú"
              title="Contraer menú"
            >
              <PanelLeftClose className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={onMobileClose}
              className="flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-700 max-md:size-11 md:hidden"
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
              className="hidden h-9 w-9 items-center justify-center rounded-lg text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-700 md:flex"
              aria-label="Expandir menú"
              title="Expandir menú"
            >
              <PanelLeftOpen className="h-4 w-4" />
            </button>
          )}
        </div>

        {franquicia ? (
          <div className={cn("flex items-center gap-3 px-4 py-5", narrow && "md:hidden")}>
            <Avatar className="size-8 rounded-md">
              <AvatarFallback className="rounded-md bg-slate-100 text-[10px]">{franquicia.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]).join("").toUpperCase()}</AvatarFallback>
            </Avatar>
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs font-medium text-gray-900">{franquicia}</p>
              <p className="truncate text-[10px] text-slate-500">{nombre || "Tu franquicia"}</p>
            </div>
            <ChevronDown className="size-3.5 text-slate-400" aria-hidden />
          </div>
        ) : null}
        <nav className={cn("flex flex-1 flex-col gap-y-4 overflow-y-auto py-4", narrow ? "md:px-2" : "px-3")}>
          {secciones.map((section, si) => (
            <div key={si} className={cn(si > 0 && "mt-8")}>
              {section.label && (
                <p
                  className={cn(
                    "px-3 pb-2 font-mono text-[10px] uppercase tracking-[.2em] text-slate-500",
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

                  if (item.pronto) {
                    return (
                      <span
                        key={item.href}
                        aria-disabled="true"
                        title="Próximamente"
                        className={cn("flex cursor-not-allowed items-center gap-x-3 rounded-md px-3 py-2.5 text-xs text-slate-400", narrow ? "md:justify-center md:px-0" : "")}
                      >
                        <Icon className="size-4 shrink-0" aria-hidden="true" />
                        <span className={cn(narrow && "md:hidden")}>{item.label}</span>
                      </span>
                    );
                  }

                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={onMobileClose}
                      aria-label={item.label}
                      aria-current={isActive ? "page" : undefined}
                      title={narrow ? item.label : undefined}
                      className={cn(
                        "group relative flex items-center gap-x-3 rounded-md px-3 py-2.5 text-xs transition max-md:min-h-11 max-md:text-sm",
                        "hover:bg-slate-50 hover:text-slate-900",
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
                          ? "bg-slate-100 font-medium text-cyan-700"
                          : "text-slate-500"
                      )}
                    >
                      <Icon className="size-4 shrink-0" aria-hidden="true" />
                      <span className={cn(narrow && "md:hidden")}>{item.label}</span>
                      {item.href === "/dashboard/viajes" && abiertas > 0 ? (
                        <span className={cn("ml-auto rounded bg-slate-200 px-1.5 py-0.5 font-mono text-[10px] text-slate-500", narrow && "md:hidden")}>{abiertas}</span>
                      ) : null}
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
        <div className={cn("border-t border-slate-200/80 py-3", narrow ? "md:px-2" : "px-3")}>
          <EstadoConexion angosto={narrow} />
          {esAdmin && (
            <Link
              href="/dashboard/admin"
              onClick={onMobileClose}
              title={narrow ? "Administración" : undefined}
              aria-current={pathname.startsWith("/dashboard/admin") ? "page" : undefined}
              className={cn(
                "flex h-9 items-center rounded-lg text-[14px] font-medium max-md:h-11 transition-colors duration-200",
                pathname.startsWith("/dashboard/admin")
                  ? "text-slate-900"
                  : "text-slate-500 hover:text-slate-900",
                narrow ? "md:justify-center md:px-0 gap-3 px-3" : "gap-3 px-3"
              )}
            >
              <Shield className="h-[16px] w-[16px]" strokeWidth={1.5} />
              <span className={cn(narrow && "md:hidden")}>Administración</span>
            </Link>
          )}
          <Link
            href="/dashboard/cuenta"
            onClick={onMobileClose}
            title={narrow ? "Mi contraseña" : undefined}
            aria-current={pathname.startsWith("/dashboard/cuenta") ? "page" : undefined}
            className={cn(
              "flex h-9 items-center rounded-lg text-[14px] font-medium max-md:h-11 transition-colors duration-200",
              pathname.startsWith("/dashboard/cuenta") ? "text-slate-900" : "text-slate-500 hover:text-slate-900",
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
              "flex h-9 items-center rounded-lg text-[14px] font-medium max-md:h-11 text-slate-500 transition-colors duration-200 hover:text-slate-900",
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
