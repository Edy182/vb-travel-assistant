"use client";

import { motion } from "framer-motion";
import { cn } from "@/lib/utils";

interface ShimmerSkeletonProps {
  className?: string;
  children?: React.ReactNode;
  delay?: number;
}

export function ShimmerSkeleton({ className, children, delay = 0 }: ShimmerSkeletonProps) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay, duration: 0.4, ease: [0.23, 1, 0.32, 1] }}
      className={cn("relative overflow-hidden rounded-2xl border border-white/60 bg-white/50 backdrop-blur-xl", className)}
      style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
    >
      {/* Diagonal shimmer */}
      <div className="absolute inset-0 -translate-x-full animate-[shimmer_2s_infinite]"
        style={{
          background: "linear-gradient(105deg, transparent 40%, rgba(255,255,255,0.8) 50%, transparent 60%)",
        }}
      />
      {children}
    </motion.div>
  );
}

export function QuoteCardSkeleton({ delay = 0 }: { delay?: number }) {
  return (
    <ShimmerSkeleton delay={delay} className="p-6">
      <div className="flex items-center gap-4">
        <div className="h-11 w-11 rounded-full bg-slate-100" />
        <div className="flex-1">
          <div className="h-4 w-36 rounded-md bg-slate-100" />
          <div className="mt-2 h-3 w-52 rounded-md bg-slate-50" />
        </div>
        <div className="h-6 w-20 rounded-full bg-slate-50" />
      </div>
      <div className="mt-1 h-px bg-black/[0.03]" />
      <div className="mt-5 grid grid-cols-4 gap-6">
        {[1, 2, 3, 4].map((j) => (
          <div key={j}>
            <div className="h-2.5 w-14 rounded bg-slate-50" />
            <div className="mt-2 h-3.5 w-24 rounded bg-slate-100" />
          </div>
        ))}
      </div>
    </ShimmerSkeleton>
  );
}

export function TableRowSkeleton({ delay = 0 }: { delay?: number }) {
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ delay, duration: 0.3 }}
      className="flex items-center gap-4 border-b border-black/[0.03] px-5 py-3.5"
    >
      <div className="h-4 w-28 rounded bg-slate-100" />
      <div className="h-4 w-24 rounded bg-slate-50" />
      <div className="ml-auto h-5 w-16 rounded-full bg-slate-50" />
    </motion.div>
  );
}
