"use client";

import dynamic from "next/dynamic";

// Sin render en el servidor: el saludo y la foto dependen de la fecha y la hora de quien mira (ver `franja.tsx` y `foto-de-fondo.tsx`).
export const Franja = dynamic(() => import("@/components/franja"), {
  ssr: false,
  loading: () => <div className="h-[260px] w-full sm:h-[320px]" aria-hidden="true" />,
});

export const FotoDeFondo = dynamic(() => import("@/components/foto-de-fondo"), {
  ssr: false,
  loading: () => <div className="-mb-[100vh] h-screen bg-slate-900" aria-hidden="true" />,
});
