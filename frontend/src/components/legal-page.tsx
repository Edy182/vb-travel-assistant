import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { VoyageWordmark } from "@/components/logo";

/**
 * Shared layout for static legal pages (Privacy, Terms). Server component
 * so the content is statically rendered. Renders a minimal header with the
 * brand and a back link, the main article, and a footer.
 */
export function LegalPage({
  title,
  updatedAt,
  children,
}: {
  title: string;
  updatedAt: string;
  children: React.ReactNode;
}) {
  return (
    <div className="min-h-screen bg-[#fafafa]">
      {/* Header */}
      <header className="border-b border-black/[0.05] bg-white/80 backdrop-blur-xl">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-6 py-5">
          <Link href="/login" className="text-[#0a0a0a]" aria-label="Volver al inicio">
            <VoyageWordmark className="text-[#3b82f6]" />
          </Link>
          <Link
            href="/login"
            className="flex items-center gap-1.5 text-[13px] font-medium text-[#666] transition-colors hover:text-[#0a0a0a]"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Volver
          </Link>
        </div>
      </header>

      {/* Article */}
      <main className="mx-auto max-w-3xl px-6 py-12">
        <p className="text-[13px] font-semibold uppercase tracking-[0.12em] text-[#888]">
          Legal
        </p>
        <h1 className="mt-2 text-[32px] font-bold tracking-[-0.03em] text-[#0a0a0a]">
          {title}
        </h1>
        <p className="mt-2 text-[14px] text-[#888]">Última actualización: {updatedAt}</p>

        <article className="prose prose-sm mt-10 max-w-none text-[15px] leading-[1.7] text-[#333]">
          {children}
        </article>
      </main>

      {/* Footer */}
      <footer className="mx-auto max-w-3xl border-t border-black/[0.05] px-6 py-8 text-[13px] text-[#888]">
        <div className="flex flex-wrap items-center gap-4">
          <span>© Voyage AI</span>
          <span aria-hidden="true">·</span>
          <Link href="/privacy" className="hover:text-[#0a0a0a]">Privacidad</Link>
          <span aria-hidden="true">·</span>
          <Link href="/terms" className="hover:text-[#0a0a0a]">Términos</Link>
        </div>
      </footer>
    </div>
  );
}

// Helpers for consistent typography inside legal articles. Tailwind 4 has
// no @tailwindcss/typography plugin loaded here, so we style our own.

export function H2({ children }: { children: React.ReactNode }) {
  return (
    <h2 className="mt-10 text-[20px] font-semibold tracking-[-0.02em] text-[#0a0a0a]">
      {children}
    </h2>
  );
}

export function H3({ children }: { children: React.ReactNode }) {
  return (
    <h3 className="mt-6 text-[15px] font-semibold text-[#0a0a0a]">{children}</h3>
  );
}

export function P({ children }: { children: React.ReactNode }) {
  return <p className="mt-3 text-[15px] leading-[1.7] text-[#333]">{children}</p>;
}

export function UL({ children }: { children: React.ReactNode }) {
  return <ul className="mt-3 list-disc space-y-1.5 pl-6 text-[15px] leading-[1.7] text-[#333]">{children}</ul>;
}
