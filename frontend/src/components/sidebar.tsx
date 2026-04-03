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
} from "lucide-react";
import { cn } from "@/lib/utils";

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

export function Sidebar() {
  const pathname = usePathname();

  return (
    <aside
      className="fixed inset-y-0 left-0 z-50 flex w-[260px] flex-col border-r border-white/60 bg-white/60 backdrop-blur-2xl"
      style={{
        boxShadow: "1px 0 12px rgba(0,0,0,0.03), inset -1px 0 0 rgba(255,255,255,0.5)",
      }}
      role="navigation"
      aria-label="Navegación principal"
    >
      {/* Brand */}
      <div className="flex h-16 items-center gap-3 px-6">
        <div
          className="flex h-8 w-8 items-center justify-center rounded-lg"
          style={{
            background: "linear-gradient(135deg, #635bff 0%, #764ba2 100%)",
            boxShadow: "0 2px 8px rgba(99,91,255,0.25)",
          }}
        >
          <svg className="h-4 w-4 text-white" viewBox="0 0 24 24" fill="none">
            <path d="M12 2L2 19.5h20L12 2z" fill="currentColor" />
          </svg>
        </div>
        <span className="text-[16px] font-bold tracking-[-0.03em] text-[#0a0a0a]">
          voyage
        </span>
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
  );
}
