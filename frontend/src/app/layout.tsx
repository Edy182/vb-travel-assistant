import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { TemaInicial } from "@/components/tema";

const geistSans = Geist({
  variable: "--font-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export const metadata: Metadata = {
  title: "Voyage",
  description: "Cotizaciones inteligentes para agencias de viajes",
};

// This is a Server Component — no "use client"
export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="es" suppressHydrationWarning className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <head>
        {/* El color elegido (components/tema.tsx) se pone antes de pintar: sin parpadeo de un color a otro. La página pública (`/`) es siempre rosa (2026-10-23, Edgar); el panel usa el color guardado, cian por defecto. */}
        <script dangerouslySetInnerHTML={{ __html: "var r=location.pathname==='/';try{if(localStorage.getItem('voyage:tema')==='rosa')r=true}catch(e){}if(r)document.documentElement.setAttribute('data-tema','rosa')" }} />
      </head>
      <body className="min-h-full bg-background font-sans text-foreground">
        <TemaInicial />
        {children}
      </body>
    </html>
  );
}
