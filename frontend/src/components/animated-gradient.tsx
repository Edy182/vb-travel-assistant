"use client";

interface AnimatedGradientProps {
  variant?: "default" | "warm" | "cool" | "emerald" | "error" | "purple" | "seismic";
  intensity?: "soft" | "medium" | "strong";
}

const colors = {
  default: ["#635bff", "#f093fb", "#4facfe", "#fa709a"],
  warm: ["#f6d365", "#fda085", "#fa709a"],
  cool: ["#4facfe", "#00f2fe", "#635bff"],
  emerald: ["#43e97b", "#38f9d7", "#0cebeb"],
  error: ["#ff6b6b", "#ee5a24", "#f6d365"],
  purple: ["#a855f7", "#6366f1", "#635bff"],
  // Seismic — blue-dominant aurora. Three blue notes (deep, electric,
  // sky) plus a single warm cyan accent for depth. Stripe's signature
  // purple (#635bff) at low weight keeps brand continuity.
  seismic: ["#0066ff", "#3b82f6", "#06b6d4", "#635bff"],
};

export function AnimatedGradient({ variant = "default", intensity = "soft" }: AnimatedGradientProps) {
  const c = colors[variant];
  // Aurora-glass tuning: the gradient needs to be bright enough that
  // semi-transparent surfaces (bg-white/60 backdrop-blur) on top of it
  // pick up a real color tint, not just a hint. "soft" was previously
  // ~10% opacity which made the blobs nearly invisible and the
  // backdrop-blur surfaces looked identical to opaque white. Bumped
  // ~3x so the glass layer has actual color to refract.
  const mult = intensity === "strong" ? 1.6 : intensity === "medium" ? 1.2 : 1.0;

  return (
    <div className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      {/* Base color: a near-white with a faint warm tint reads better
          under glass than #fafafa neutral. */}
      <div className="absolute inset-0 bg-[#f7f6fb]" />

      <div
        className="absolute h-[700px] w-[700px] rounded-full animate-blob1"
        style={{
          background: c[0],
          opacity: 0.45 * mult,
          filter: "blur(140px)",
          top: "-15%",
          right: "-8%",
        }}
      />
      <div
        className="absolute h-[600px] w-[600px] rounded-full animate-blob2"
        style={{
          background: c[1],
          opacity: 0.38 * mult,
          filter: "blur(140px)",
          bottom: "-12%",
          left: "-8%",
        }}
      />
      <div
        className="absolute h-[550px] w-[550px] rounded-full animate-blob3"
        style={{
          background: c[2] || c[0],
          opacity: 0.32 * mult,
          filter: "blur(140px)",
          bottom: "15%",
          right: "12%",
        }}
      />
      {c[3] && (
        <div
          className="absolute h-[500px] w-[500px] rounded-full animate-blob4"
          style={{
            background: c[3],
            opacity: 0.28 * mult,
            filter: "blur(140px)",
            top: "28%",
            left: "28%",
          }}
        />
      )}
    </div>
  );
}
