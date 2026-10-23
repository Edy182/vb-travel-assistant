/**
 * La página pública de Voyage. Todo el contenido está en `components/landing.tsx` (los videos y el contacto se llenan ahí, arriba del archivo).
 * Antes esta ruta mandaba a la entrada porque la página vieja vendía un producto que ya no es; ahora dibuja la nueva.
 */

import type { Metadata } from "next";
import { Landing } from "@/components/landing";

export const metadata: Metadata = {
  title: "Voyage pone tu agencia en orden desde WhatsApp",
  description: "El asistente de WhatsApp para agencias de viajes: registra cotizaciones y ventas, lleva tus comisiones y recuerda a quién dar seguimiento.",
  // Lo que se ve al compartir el enlace por WhatsApp y redes (2026-10-23): la imagen es `opengraph-image.jpg` (1200 × 630), hecha con el título nuevo. WhatsApp guarda la vista previa de cada enlace: al cambiarla, compartir con `?v=2` la fuerza.
  openGraph: {
    type: "website",
    siteName: "Voyage",
    locale: "es_MX",
    title: "Voyage pone tu agencia en orden desde WhatsApp",
    description: "Registra cotizaciones y ventas, lleva tus comisiones y recuerda a quién dar seguimiento.",
  },
  twitter: { card: "summary_large_image" },
};

export default function Inicio() {
  return <Landing />;
}
