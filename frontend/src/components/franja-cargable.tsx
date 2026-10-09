"use client";

import dynamic from "next/dynamic";

// Sin render en el servidor: el saludo y la foto dependen de la fecha y la hora de quien mira (ver `franja.tsx`).
export const Franja = dynamic(() => import("@/components/franja"), {
  ssr: false,
  loading: () => <div className="h-[340px] w-full animate-pulse bg-slate-800 sm:h-[400px]" aria-hidden="true" />,
});
