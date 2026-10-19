// VoyageLogo — compass-rose mark.
//
// Why a 256x256 viewBox instead of 64x64:
//   At small render sizes (the wordmark uses 22-26px) the original
//   64x64 grid placed shoulder points at 3px from center, which is
//   below 1 device pixel and forced the browser to anti-alias
//   half-pixel boundaries — looked blurry on high-DPI screens.
//   With a 256-unit grid the shoulder math has more precision and
//   the rasterizer can place sub-pixel anti-aliased edges cleanly.
//
// shape-rendering="geometricPrecision" disables per-pixel snapping
// for the same reason — slower but visibly sharper at icon sizes.
//
// The center disc is a focal anchor: small enough that it doesn't
// dominate, large enough that the eye locks onto a "point" instead
// of a fuzzy intersection of 8 thin triangles.

export function VoyageLogo({ size = 24, className = "" }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 256 256"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      shapeRendering="geometricPrecision"
      className={className}
      aria-hidden="true"
    >
      {/* 4 cardinal arms — primary, full color, slightly chunkier than
          the original 64px design so they survive small render sizes. */}
      <path d="M128 8 L142 116 L128 128 L114 116 Z" fill="currentColor" />
      <path d="M248 128 L140 142 L128 128 L140 114 Z" fill="currentColor" />
      <path d="M128 248 L114 140 L128 128 L142 140 Z" fill="currentColor" fillOpacity="0.4" />
      <path d="M8 128 L116 114 L128 128 L116 142 Z" fill="currentColor" fillOpacity="0.4" />

      {/* 4 intercardinal arms — shorter, thinner, lower opacity to
          create the depth/parallax effect of a real compass rose. */}
      <path d="M200 56 L148 108 L128 128 L140 108 Z" fill="currentColor" fillOpacity="0.6" />
      <path d="M224 200 L148 148 L128 128 L148 140 Z" fill="currentColor" fillOpacity="0.3" />
      <path d="M56 224 L108 148 L128 128 L116 148 Z" fill="currentColor" fillOpacity="0.3" />
      <path d="M32 56 L108 108 L128 128 L108 116 Z" fill="currentColor" fillOpacity="0.6" />

      {/* Center anchor — tiny disc the eye can lock onto at any size. */}
      <circle cx="128" cy="128" r="4" fill="currentColor" />
    </svg>
  );
}

export function VoyageWordmark({ className = "", palabra = "text-[#0a0a0a]" }: { className?: string; palabra?: string }) {
  // The wrapper className controls the COMPASS color via fill="currentColor"
  // inside <VoyageLogo>. The "voyage" word is always ink black regardless,
  // since the span has its own explicit text-[#0a0a0a]. This lets callers
  // tint just the mark (e.g. text-[#635bff] for Voyage pink) without
  // recoloring the word. Default mark color is the Voyage pink.
  const wrapperCls = className || "text-rose-600";
  return (
    <div className={`flex items-center gap-2.5 ${wrapperCls}`}>
      <VoyageLogo size={22} />
      <span className={`text-[16px] font-bold tracking-[-0.03em] ${palabra}`}>
        voyage
      </span>
    </div>
  );
}

/** La marca del panel: la brújula oscura sobre una ficha cian y la palabra «Voyage». Es la del menú de la computadora; la usan la barra de arriba del celular, la entrada y las páginas legales. `sinFicha`: solo la brújula cian y la palabra (la pantalla de entrada, 2026-10-18). */
export function MarcaVoyage({ className = "", sinFicha = false }: { className?: string; sinFicha?: boolean }) {
  return (
    <div className={`flex items-center gap-2.5 ${className}`}>
      {sinFicha ? (
        <VoyageLogo size={24} className="text-cyan-500" />
      ) : (
        <div className="flex size-8 items-center justify-center rounded-lg bg-cyan-300 text-gray-900 shadow-[0_0_24px_rgba(34,211,238,.3)]">
          <VoyageLogo size={18} />
        </div>
      )}
      <span className="text-sm font-semibold tracking-tight text-gray-900">Voyage</span>
    </div>
  );
}
