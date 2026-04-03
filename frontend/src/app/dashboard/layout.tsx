import { Sidebar } from "@/components/sidebar";

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="relative flex min-h-screen">
      {/* Gradient mesh background */}
      <div className="pointer-events-none fixed inset-0 -z-10">
        <div className="absolute inset-0 bg-[#fafafa]" />
        <div
          className="absolute -right-[100px] -top-[100px] h-[700px] w-[700px] rounded-full opacity-20 blur-[140px]"
          style={{ background: "linear-gradient(135deg, #667eea 0%, #764ba2 100%)" }}
        />
        <div
          className="absolute -bottom-[100px] -left-[100px] h-[600px] w-[600px] rounded-full opacity-15 blur-[140px]"
          style={{ background: "linear-gradient(135deg, #f093fb 0%, #f5576c 100%)" }}
        />
        <div
          className="absolute bottom-[20%] right-[10%] h-[500px] w-[500px] rounded-full opacity-12 blur-[140px]"
          style={{ background: "linear-gradient(135deg, #4facfe 0%, #00f2fe 100%)" }}
        />
        <div
          className="absolute left-[40%] top-[30%] h-[400px] w-[400px] rounded-full opacity-10 blur-[140px]"
          style={{ background: "linear-gradient(135deg, #fa709a 0%, #fee140 100%)" }}
        />
      </div>
      <Sidebar />
      <main className="ml-[260px] flex-1">{children}</main>
    </div>
  );
}
