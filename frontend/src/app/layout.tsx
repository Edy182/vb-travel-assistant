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
        {/* El color elegido (components/tema.tsx) se pone antes de pintar: sin parpadeo de un color a otro. La página pública (`/`) abre en rosa para quien no ha elegido (2026-10-23, Edgar); el panel sigue en cian. */}
        <script dangerouslySetInnerHTML={{ __html: "try{var t=localStorage.getItem('voyage:tema');if(t==='rosa'||(t===null&&location.pathname==='/'))document.documentElement.setAttribute('data-tema','rosa')}catch(e){}" }} />
      </head>
      <body className="min-h-full bg-background font-sans text-foreground">
        <TemaInicial />
        {children}
      </body>
    </html>
  );
}
