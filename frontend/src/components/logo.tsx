export function VoyageLogo({ size = 24, className = "" }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
    >
      {/* 4 cardinal points — long, sharp */}
      <path d="M32 2L35 28L32 32L29 28Z" fill="currentColor" />
      <path d="M62 32L36 35L32 32L36 29Z" fill="currentColor" />
      <path d="M32 62L29 36L32 32L35 36Z" fill="currentColor" opacity="0.4" />
      <path d="M2 32L28 29L32 32L28 35Z" fill="currentColor" opacity="0.4" />

      {/* 4 intercardinal points — shorter, thinner */}
      <path d="M50 8L37 27L32 32L35 27Z" fill="currentColor" opacity="0.6" />
      <path d="M56 50L37 35L32 32L37 37Z" fill="currentColor" opacity="0.3" />
      <path d="M14 56L27 37L32 32L29 37Z" fill="currentColor" opacity="0.3" />
      <path d="M8 14L27 29L32 32L27 27Z" fill="currentColor" opacity="0.6" />
    </svg>
  );
}

export function VoyageWordmark({ className = "" }: { className?: string }) {
  return (
    <div className={`flex items-center gap-2.5 ${className}`}>
      <VoyageLogo size={22} />
      <span className="text-[16px] font-bold tracking-[-0.03em]">voyage</span>
    </div>
  );
}
