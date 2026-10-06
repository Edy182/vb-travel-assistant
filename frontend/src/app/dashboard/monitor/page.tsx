"use client";

/**
 * El monitor del Staff Bot: lo que el equipo de cada franquicia le escribe al bot, con los fallos a la vista.
 *
 * Solo para quien administra la plataforma. Antes había además una pestaña «Clientes» (el bot viejo que atendía a
 * los clientes finales): se quitó al retirar el servidor viejo (2026-10-06); su código sigue en el historial.
 */

import { PageTransition } from "@/components/page-transition";
import { useSesion } from "@/hooks/useSesion";
import { Encabezado, Fondo } from "@/components/tremor/shell";
import { MonitorStaff } from "@/components/monitor-staff";

export default function MonitorPage() {
  const { is_admin: esAdmin } = useSesion();
  return (
    <PageTransition>
      <Fondo>
        <Encabezado
          titulo="Monitor"
          detalle={esAdmin ? "Lo que el equipo de cada franquicia le escribe al Staff Bot" : "Solo el administrador de la plataforma puede ver esta página."}
        />
        {esAdmin && <MonitorStaff />}
      </Fondo>
    </PageTransition>
  );
}
