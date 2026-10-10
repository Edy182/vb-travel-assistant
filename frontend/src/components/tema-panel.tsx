"use client";

import { useEffect } from "react";
import { useTema } from "@/lib/tema";

/**
 * Pone `dark` (las variantes oscuras de los componentes) cuando el vidrio es oscuro. También va en la raíz del documento, porque los menús y
 * diálogos de Radix se pintan en el `body`, fuera de este contenedor; se quita al salir del panel para que el login y las páginas legales
 * sigan claros.
 */
export function TemaPanel({ children }: { children: React.ReactNode }) {
  const tema = useTema();
  useEffect(() => {
    document.documentElement.classList.toggle("dark", tema === "oscuro");
    return () => document.documentElement.classList.remove("dark");
  }, [tema]);
  return <div className={tema === "oscuro" ? "dark" : undefined}>{children}</div>;
}
