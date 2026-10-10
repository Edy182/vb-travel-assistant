import { DashboardShell } from "@/components/dashboard-shell";
import { TemaPanel } from "@/components/tema-panel";
import { Toaster } from "@/components/ui/sonner";

// Server Component — no "use client". DashboardShell is the client island
// that owns the mobile sidebar drawer state.
export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    // El panel entero va en vidrio sobre una foto, oscuro o claro según la preferencia de quien mira (ver `tema-panel.tsx`).
    <TemaPanel>
      <DashboardShell>{children}</DashboardShell>
      <Toaster position="top-right" />
    </TemaPanel>
  );
}
