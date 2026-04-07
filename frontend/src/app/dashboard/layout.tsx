import { DashboardShell } from "@/components/dashboard-shell";
import { NotificationsHost } from "@/components/notifications-host";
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
      <NotificationsHost />
      <Toaster position="top-right" />
    </>
  );
}
