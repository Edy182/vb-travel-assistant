"use client";

interface AnimatedGradientProps {
  variant?: "default" | "warm" | "cool" | "emerald" | "error" | "purple";
  intensity?: "soft" | "medium" | "strong";
}

const colors = {
  default: ["#635bff", "#f093fb", "#4facfe", "#fa709a"],
  warm: ["#f6d365", "#fda085", "#fa709a"],
  cool: ["#4facfe", "#00f2fe", "#635bff"],
  emerald: ["#43e97b", "#38f9d7", "#0cebeb"],
  error: ["#ff6b6b", "#ee5a24", "#f6d365"],
  purple: ["#a855f7", "#6366f1", "#635bff"],
};

export function AnimatedGradient({ variant = "default" }: AnimatedGradientProps) {
  // The `intensity` prop is part of the public API but not actually
  // wired to anything yet — opacity tuning lives inline below. Kept
  // in the type so callers don't break.
  const c = colors[variant];

  return (
    <div className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      <div className="absolute inset-0 bg-[#fafafa]" />

      <div
        className="absolute h-[600px] w-[600px] rounded-full animate-blob1"
        style={{
          background: c[0],
          opacity: 0.15,
          filter: "blur(120px)",
          top: "-10%",
          right: "-5%",
        }}
      />
      <div
        className="absolute h-[500px] w-[500px] rounded-full animate-blob2"
        style={{
          background: c[1],
          opacity: 0.12,
          filter: "blur(120px)",
          bottom: "-10%",
          left: "-5%",
        }}
      />
      <div
        className="absolute h-[450px] w-[450px] rounded-full animate-blob3"
        style={{
          background: c[2] || c[0],
          opacity: 0.1,
          filter: "blur(120px)",
          bottom: "20%",
          right: "15%",
        }}
      />
      {c[3] && (
        <div
          className="absolute h-[400px] w-[400px] rounded-full animate-blob4"
          style={{
            background: c[3],
            opacity: 0.08,
            filter: "blur(120px)",
            top: "30%",
            left: "30%",
          }}
        />
      )}
    </div>
  );
}
