import { Sidebar } from "@/components/sidebar";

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
    </div>
  );
}
