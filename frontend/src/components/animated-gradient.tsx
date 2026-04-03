"use client";

import { motion } from "framer-motion";

interface AnimatedGradientProps {
  variant?: "default" | "warm" | "cool" | "emerald" | "error" | "purple";
  intensity?: "soft" | "medium" | "strong";
}

const variants = {
  default: [
    { color: "rgba(99,91,255,0.5)", x: "70%", y: "10%" },
    { color: "rgba(240,147,251,0.4)", x: "10%", y: "80%" },
    { color: "rgba(79,172,254,0.35)", x: "80%", y: "70%" },
    { color: "rgba(250,112,154,0.3)", x: "40%", y: "20%" },
  ],
  warm: [
    { color: "rgba(246,211,101,0.45)", x: "75%", y: "15%" },
    { color: "rgba(253,160,133,0.4)", x: "15%", y: "75%" },
    { color: "rgba(250,112,154,0.3)", x: "60%", y: "60%" },
  ],
  cool: [
    { color: "rgba(79,172,254,0.45)", x: "65%", y: "10%" },
    { color: "rgba(0,242,254,0.35)", x: "20%", y: "75%" },
    { color: "rgba(99,91,255,0.3)", x: "80%", y: "70%" },
  ],
  emerald: [
    { color: "rgba(67,233,123,0.4)", x: "70%", y: "20%" },
    { color: "rgba(56,249,215,0.35)", x: "15%", y: "70%" },
    { color: "rgba(12,235,235,0.25)", x: "60%", y: "60%" },
  ],
  error: [
    { color: "rgba(255,107,107,0.4)", x: "75%", y: "25%" },
    { color: "rgba(238,90,36,0.3)", x: "20%", y: "70%" },
    { color: "rgba(246,211,101,0.25)", x: "50%", y: "50%" },
  ],
  purple: [
    { color: "rgba(168,85,247,0.45)", x: "65%", y: "15%" },
    { color: "rgba(99,102,241,0.35)", x: "25%", y: "75%" },
    { color: "rgba(99,91,255,0.25)", x: "75%", y: "65%" },
  ],
};

const intensityScale = { soft: 0.4, medium: 0.7, strong: 1 };

export function AnimatedGradient({ variant = "default", intensity = "soft" }: AnimatedGradientProps) {
  const blobs = variants[variant];
  const scale = intensityScale[intensity];

  return (
    <div className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      <div className="absolute inset-0 bg-[#fafafa]" />
      {blobs.map((blob, i) => (
        <motion.div
          key={i}
          className="absolute rounded-full"
          style={{
            width: `${500 + i * 80}px`,
            height: `${500 + i * 80}px`,
            background: blob.color,
            filter: `blur(${100 + i * 15}px)`,
            opacity: scale,
          }}
          initial={{ x: blob.x, y: blob.y }}
          animate={{
            x: [blob.x, `${parseInt(blob.x) + 8}%`, `${parseInt(blob.x) - 5}%`, blob.x],
            y: [blob.y, `${parseInt(blob.y) - 6}%`, `${parseInt(blob.y) + 8}%`, blob.y],
          }}
          transition={{
            duration: 15 + i * 3,
            repeat: Infinity,
            ease: "easeInOut",
          }}
        />
      ))}
      {/* Subtle noise texture */}
      <div
        className="absolute inset-0 opacity-[0.015]"
        style={{
          backgroundImage: `url("data:image/svg+xml,%3Csvg viewBox='0 0 256 256' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)' opacity='1'/%3E%3C/svg%3E")`,
        }}
      />
    </div>
  );
}
