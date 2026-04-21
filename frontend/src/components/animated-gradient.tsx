"use client";

interface AnimatedGradientProps {
  variant?: "default" | "warm" | "cool" | "emerald" | "error" | "purple";
  intensity?: "soft" | "medium" | "strong";
}

/**
 * Kayak-pass flat background. The animated blob variant shipped until
 * ad9a51a; removed in favor of a clean off-white surface so result
 * cards and dashboards read like a professional booking tool rather
 * than a fintech landing page. Props are preserved so callers don't
 * need to change.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export function AnimatedGradient(_: AnimatedGradientProps) {
  return (
    <div className="pointer-events-none fixed inset-0 -z-10 bg-[#fafafa]" />
  );
}
