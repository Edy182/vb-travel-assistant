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
    <>
      <DashboardShell>{children}</DashboardShell>
      <Toaster position="top-right" />
    </>
  );
}
