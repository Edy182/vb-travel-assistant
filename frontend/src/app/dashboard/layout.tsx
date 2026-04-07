import { Sidebar } from "@/components/sidebar";
import { NotificationsHost } from "@/components/notifications-host";
import { Toaster } from "@/components/ui/sonner";

// Server Component — no "use client"
export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="relative flex min-h-screen">
      <Sidebar />
      <main className="ml-[260px] flex-1" role="main" aria-label="Contenido principal">
        {children}
      </main>
      <NotificationsHost />
      <Toaster position="top-right" />
    </div>
  );
}
