"use client";

/**
 * La barra de abajo del celular (solo bajo `md`): lo que más se usa, al alcance del pulgar.
 *
 * Resumen, Viajes, Clientes y «Más», que abre el menú completo. Sin botón de «+»: lo que se registra llega por el bot de WhatsApp (Edgar, 2026-10-18); el formulario sigue en la barra de arriba de la computadora.
 * Respeta lo que cada persona puede ver (las mismas reglas del menú): un staff sin «ver todo» ve Viajes y Más. Cada toque mide al menos 44 × 44 px
 * y responde con un `active:scale-95`.
 */

import Link from "next/link";
import { usePathname } from "next/navigation";
import { LayoutDashboard, Menu, Receipt, Users, type LucideIcon } from "lucide-react";
import { useSesion } from "@/hooks/useSesion";
import { cn } from "@/lib/utils";

interface Props {
  onMas: () => void;
}

function Enlace({ href, icono: Icono, texto, activo }: { href: string; icono: LucideIcon; texto: string; activo: boolean }) {
  return (
    <Link
      href={href}
      aria-current={activo ? "page" : undefined}
      className={cn(
        "flex min-h-11 min-w-11 flex-1 flex-col items-center justify-center gap-0.5 rounded-lg text-xs font-medium transition active:scale-95",
        activo ? "text-cyan-700" : "text-slate-500"
      )}
    >
      <Icono className="size-5" aria-hidden />
      {texto}
    </Link>
  );
}

export function BarraInferior({ onMas }: Props) {
  const pathname = usePathname();
  const { permisos } = useSesion();
  const en = (ruta: string) => (ruta === "/dashboard" ? pathname === ruta : pathname.startsWith(ruta));
  return (
    <nav
      aria-label="Navegación rápida"
      className="fixed inset-x-0 bottom-0 z-30 flex items-center gap-1 border-t border-slate-200/80 bg-white/95 px-2 pt-1.5 backdrop-blur-md md:hidden"
      style={{ paddingBottom: "max(0.375rem, env(safe-area-inset-bottom))" }}
    >
      {permisos.ver_todo ? <Enlace href="/dashboard" icono={LayoutDashboard} texto="Resumen" activo={en("/dashboard")} /> : null}
      <Enlace href="/dashboard/viajes" icono={Receipt} texto="Viajes" activo={en("/dashboard/viajes")} />
      {permisos.ver_todo ? <Enlace href="/dashboard/clientes" icono={Users} texto="Clientes" activo={en("/dashboard/clientes")} /> : null}
      <button
        type="button"
        onClick={onMas}
        className="flex min-h-11 min-w-11 flex-1 flex-col items-center justify-center gap-0.5 rounded-lg text-xs font-medium text-slate-500 transition active:scale-95"
      >
        <Menu className="size-5" aria-hidden />
        Más
      </button>
    </nav>
  );
}
