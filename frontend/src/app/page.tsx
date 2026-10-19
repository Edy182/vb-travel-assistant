/**
 * La página pública de Voyage. Todo el contenido está en `components/landing.tsx` (los videos y el contacto se llenan ahí, arriba del archivo).
 * Antes esta ruta mandaba a la entrada porque la página vieja vendía un producto que ya no es; ahora dibuja la nueva.
 */

import type { Metadata } from "next";
import { Landing } from "@/components/landing";

export const metadata: Metadata = {
  title: "Voyage: el CRM que se llena solo, desde WhatsApp",
  description: "El asistente inteligente de tu agencia de viajes: convierte tus capturas, PDFs, audios y chats de WhatsApp en cotizaciones, ventas, cobros y comisiones dentro de tu CRM.",
};

export default function Inicio() {
  return <Landing />;
}
