"use client";

interface AnimatedGradientProps {
  variant?: "default" | "warm" | "cool" | "emerald" | "error" | "purple";
  intensity?: "soft" | "medium" | "strong";
  /** When true, render the animated pink-blob background (Voyage
   *  brand personality). When omitted, render the plain surface used
   *  on agent workflow screens. Opt-in only — the Trivago pass keeps
   *  agent surfaces clean by default. */
  brandPersonality?: boolean;
}

/**
 * Dual-mode background:
 *
 *  - Default (Trivago pass): flat bg-white so result cards and
 *    dashboards read like a professional booking tool.
 *  - brandPersonality={true}: the pink-blob animated gradient from
 *    commit b4f2b99 — the one the user specifically liked. Use on
 *    login / landing / marketing surfaces, NOT on agent work screens.
 *
 * Props preserved so existing callers keep working.
 */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export function AnimatedGradient({ brandPersonality }: AnimatedGradientProps = {}) {
  if (!brandPersonality) {
    return <div className="pointer-events-none fixed inset-0 -z-10 bg-white" />;
  }

  // The pink palette keepsake — #f093fb and #fa709a are the two the
  // user called out as "the pinks I liked". #ec4899 is the new single
  // accent, and #fdf2f8 (pink-50) grounds the background.
  const colors = ["#ec4899", "#f093fb", "#fa709a", "#fdf2f8"];

  return (
    <div className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      <div className="absolute inset-0 bg-white" />
      <div
        className="absolute h-[600px] w-[600px] rounded-full animate-blob1"
        style={{
          background: colors[0],
          opacity: 0.14,
          filter: "blur(120px)",
          top: "-10%",
          right: "-5%",
        }}
      />
      <div
        className="absolute h-[500px] w-[500px] rounded-full animate-blob2"
        style={{
          background: colors[1],
          opacity: 0.18,
          filter: "blur(120px)",
          bottom: "-10%",
          left: "-5%",
        }}
      />
      <div
        className="absolute h-[450px] w-[450px] rounded-full animate-blob3"
        style={{
          background: colors[2],
          opacity: 0.16,
          filter: "blur(120px)",
          bottom: "20%",
          right: "15%",
        }}
      />
      <div
        className="absolute h-[400px] w-[400px] rounded-full animate-blob4"
        style={{
          background: colors[3],
          opacity: 0.22,
          filter: "blur(100px)",
          top: "30%",
          left: "30%",
        }}
      />
    </div>
  );
}
