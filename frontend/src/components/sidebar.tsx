"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion } from "framer-motion";
import {
  Inbox,
  Clock,
  BarChart3,
  Monitor,
  AlertTriangle,
  Users,
  LogOut,
  Star,
} from "lucide-react";
import { cn } from "@/lib/utils";

const navItems = [
  { label: "PRINCIPAL", items: [
    { href: "/", icon: Inbox, label: "Pendientes" },
    { href: "/history", icon: Clock, label: "Historial" },
    { href: "/metrics", icon: BarChart3, label: "Métricas" },
  ]},
  { label: "SISTEMA", items: [
    { href: "/monitor", icon: Monitor, label: "Monitor" },
    { href: "/errors", icon: AlertTriangle, label: "Errores" },
    { href: "/admin", icon: Users, label: "Franquicias" },
  ]},
];

export function Sidebar() {
  const pathname = usePathname();

  return (
    <aside className="fixed inset-y-0 left-0 z-50 flex w-[260px] flex-col bg-gradient-to-b from-[#001d3d] to-[var(--deep)] shadow-xl">
      {/* Brand */}
      <div className="flex items-center gap-3 border-b border-white/[0.08] px-5 py-6">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-[var(--teal)]/20">
          <Star className="h-5 w-5 text-[var(--teal-bright)]" />
        </div>
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-white">
            Polaris
          </h1>
          <p className="text-[10px] font-medium uppercase tracking-[0.2em] text-white/30">
            Travel AI Platform
          </p>
        </div>
      </div>

      {/* Navigation */}
      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
        {navItems.map((section) => (
          <div key={section.label}>
            <p className="mb-2 mt-4 px-3 text-[10px] font-semibold uppercase tracking-[0.15em] text-white/20">
              {section.label}
            </p>
            {section.items.map((item) => {
              const isActive = pathname === item.href || (item.href !== "/" && pathname.startsWith(item.href));
              const Icon = item.icon;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={cn(
                    "group relative flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-all duration-200",
                    isActive
                      ? "bg-[var(--teal)]/15 text-white"
                      : "text-white/50 hover:bg-white/[0.06] hover:text-white/80"
                  )}
                >
                  {isActive && (
                    <motion.div
                      layoutId="sidebar-active"
                      className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r-full bg-[var(--teal-bright)]"
                      transition={{ type: "spring", stiffness: 350, damping: 30 }}
                    />
                  )}
                  <Icon className={cn(
                    "h-[18px] w-[18px] shrink-0 transition-opacity",
                    isActive ? "opacity-100" : "opacity-60 group-hover:opacity-80"
                  )} />
                  <span>{item.label}</span>
                </Link>
              );
            })}
          </div>
        ))}
      </nav>

      {/* Footer */}
      <div className="border-t border-white/[0.08] px-5 py-4">
        <a
          href="/logout"
          className="flex items-center gap-2.5 text-xs font-medium text-white/30 transition-colors hover:text-white/60"
        >
          <LogOut className="h-4 w-4" />
          Cerrar sesión
        </a>
      </div>
    </aside>
  );
}
