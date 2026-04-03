"use client";

import { motion } from "framer-motion";

const ease = [0.23, 1, 0.32, 1] as const;

export function PageTransition({ children }: { children: React.ReactNode }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -4 }}
      transition={{ duration: 0.35, ease }}
    >
      {children}
    </motion.div>
  );
}
