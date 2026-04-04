"use client";

import { motion } from "framer-motion";
import { cn } from "@/lib/utils";

const ease = [0.23, 1, 0.32, 1] as const;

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
      transition={{ delay, duration: 0.4, ease }}
      className={cn(
        "relative overflow-hidden rounded-2xl border border-white/60 bg-white/50 backdrop-blur-xl",
        className
      )}
      style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
    >
      {/* Diagonal shimmer with framer-motion */}
      <motion.div
        className="absolute inset-0 z-10"
        style={{
          background:
            "linear-gradient(105deg, transparent 30%, rgba(255,255,255,0.6) 45%, rgba(255,255,255,0.8) 50%, rgba(255,255,255,0.6) 55%, transparent 70%)",
        }}
        initial={{ x: "-100%" }}
        animate={{ x: "200%" }}
        transition={{
          duration: 1.8,
          repeat: Infinity,
          repeatDelay: 0.5,
          ease: "easeInOut",
        }}
      />
      {children}
    </motion.div>
  );
}

export function QuoteCardSkeleton({ delay = 0 }: { delay?: number }) {
  return (
    <ShimmerSkeleton delay={delay} className="p-6">
      {/* Avatar + name + badge — matches real card header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-4">
          <div className="h-11 w-11 rounded-full bg-slate-100" />
          <div>
            <div className="h-4 w-36 rounded-md bg-slate-100" />
            <div className="mt-2 h-3 w-52 rounded-md bg-slate-50" />
          </div>
        </div>
        <div className="h-6 w-20 rounded-full bg-slate-50" />
      </div>

      {/* Divider */}
      <div className="my-5 h-px bg-slate-50" />

      {/* 4 detail columns — matches real card body */}
      <div className="grid grid-cols-4 gap-6">
        {[1, 2, 3, 4].map((j) => (
          <div key={j}>
            <div className="flex items-center gap-1.5">
              <div className="h-3 w-3 rounded bg-slate-50" />
              <div className="h-2.5 w-14 rounded bg-slate-50" />
            </div>
            <div className="mt-2 h-3.5 w-24 rounded bg-slate-100" />
          </div>
        ))}
      </div>

      {/* Form skeleton */}
      <div className="mt-6 border-t border-slate-50 pt-6">
        <div className="h-2.5 w-28 rounded bg-slate-50" />
        <div className="mt-4 rounded-xl border border-slate-50 p-5">
          <div className="h-3 w-16 rounded bg-slate-50" />
          <div className="mt-3 grid grid-cols-2 gap-3">
            <div className="h-9 rounded-lg bg-slate-50" />
            <div className="h-9 rounded-lg bg-slate-50" />
            <div className="col-span-2 h-9 rounded-lg bg-slate-50" />
            <div className="h-9 rounded-lg bg-slate-50" />
            <div className="h-9 rounded-lg bg-slate-50" />
          </div>
        </div>
        <div className="mt-4 h-11 rounded-xl bg-slate-100" />
      </div>
    </ShimmerSkeleton>
  );
}

export function TravelResultSkeleton({ delay = 0 }: { delay?: number }) {
  return (
    <ShimmerSkeleton delay={delay} className="overflow-hidden">
      {/* 16:9 image area */}
      <div className="aspect-video w-full bg-slate-100" />

      {/* Content area */}
      <div className="p-5 space-y-3">
        {/* Title — widest line */}
        <div className="h-4 w-[75%] rounded-md bg-slate-100" />

        {/* Location — medium line with icon */}
        <div className="flex items-center gap-2">
          <div className="h-3 w-3 rounded-full bg-slate-50" />
          <div className="h-3 w-[55%] rounded-md bg-slate-50" />
        </div>

        {/* Stars + meal plan row */}
        <div className="flex items-center gap-3">
          <div className="flex gap-0.5">
            {[1, 2, 3, 4, 5].map((s) => (
              <div key={s} className="h-3 w-3 rounded bg-slate-50" />
            ))}
          </div>
          <div className="h-3 w-20 rounded-md bg-slate-50" />
        </div>

        {/* Divider */}
        <div className="h-px bg-slate-50" />

        {/* Price — bold, right-aligned */}
        <div className="flex items-end justify-between">
          <div className="space-y-1.5">
            <div className="h-2.5 w-24 rounded bg-slate-50" />
            <div className="h-2.5 w-16 rounded bg-slate-50" />
          </div>
          <div className="text-right space-y-1">
            <div className="ml-auto h-5 w-20 rounded-md bg-slate-100" />
            <div className="ml-auto h-2.5 w-14 rounded bg-slate-50" />
          </div>
        </div>
      </div>
    </ShimmerSkeleton>
  );
}

export function TravelResultGridSkeleton() {
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {[0, 1, 2, 3, 4, 5].map((i) => (
        <TravelResultSkeleton key={i} delay={i * 0.05} />
      ))}
    </div>
  );
}

export function TableRowSkeleton({ delay = 0 }: { delay?: number }) {
  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ delay, duration: 0.3, ease }}
      className="flex items-center gap-4 border-b border-black/[0.03] px-5 py-3.5"
    >
      <div className="h-4 w-28 rounded bg-slate-100" />
      <div className="h-4 w-24 rounded bg-slate-50" />
      <div className="ml-auto h-5 w-16 rounded-full bg-slate-50" />
    </motion.div>
  );
}
