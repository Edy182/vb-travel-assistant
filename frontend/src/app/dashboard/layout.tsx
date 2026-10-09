import { DashboardShell } from "@/components/dashboard-shell";
import { Toaster } from "@/components/ui/sonner";

// Server Component — no "use client". DashboardShell is the client island
// that owns the mobile sidebar drawer state.
export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    // El panel entero va en vidrio oscuro sobre una foto: `dark` activa las variantes oscuras de los componentes (ver `dashboard-shell.tsx`).
    <div className="dark">
      <DashboardShell>{children}</DashboardShell>
      <Toaster position="top-right" />
    </div>
  );
}
