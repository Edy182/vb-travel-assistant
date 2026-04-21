"use client";

import { motion } from "framer-motion";
import { VoyageWordmark } from "@/components/logo";
import {
  MessageSquare,
  Bot,
  Globe,
  Clock,
  BarChart3,
  Shield,
  Search,
  Zap,
  CheckCircle2,
} from "lucide-react";

const ease = [0.23, 1, 0.32, 1] as const;

const FEATURES = [
  {
    icon: <Bot className="h-5 w-5" />,
    title: "Asistente IA 24/7",
    desc: "Tu bot atiende clientes en WhatsApp a cualquier hora, recopila datos y prepara solicitudes de cotización automáticamente.",
  },
  {
    icon: <Globe className="h-5 w-5" />,
    title: "100+ idiomas",
    desc: "Atiende turistas internacionales en su idioma. Inglés, francés, portugués, alemán — sin configuración extra.",
  },
  {
    icon: <Search className="h-5 w-5" />,
    title: "Cotización automática",
    desc: "Busca opciones reales en portales de proveedores y te presenta hoteles, vuelos y precios listos para enviar.",
  },
  {
    icon: <Clock className="h-5 w-5" />,
    title: "De 20 min a 2 min",
    desc: "El bot hace las 7 preguntas por ti. Tú solo revisas, ajustas precios y envías la cotización al cliente.",
  },
  {
    icon: <MessageSquare className="h-5 w-5" />,
    title: "WhatsApp nativo",
    desc: "No es un widget en una página web. Es WhatsApp real — donde ya están tus clientes.",
  },
  {
    icon: <Shield className="h-5 w-5" />,
    title: "Datos protegidos",
    desc: "Cada agencia tiene su espacio privado. Nadie más ve tus conversaciones ni tus clientes.",
  },
  {
    icon: <BarChart3 className="h-5 w-5" />,
    title: "Dashboard en tiempo real",
    desc: "Ve todas las solicitudes pendientes, cotizaciones enviadas y métricas de tu agencia en un solo lugar.",
  },
  {
    icon: <Zap className="h-5 w-5" />,
    title: "Cero instalación",
    desc: "No necesitas descargar nada. Accede desde cualquier navegador. Listo en minutos.",
  },
];

const INCLUDED = [
  "Asistente IA en WhatsApp 24/7",
  "100+ idiomas automáticos",
  "Cotización automática desde proveedores",
  "Dashboard de agente",
  "Notificaciones en tiempo real",
  "Soporte por WhatsApp",
  "Actualizaciones incluidas",
  "Sin contratos — cancela cuando quieras",
];

export default function PricingPage() {
  return (
    <div className="relative min-h-screen overflow-hidden bg-[#fafafa]">
      {/* Background blobs */}
      <div
        className="pointer-events-none fixed inset-0 -z-10"
        aria-hidden="true"
      >
        <div
          className="absolute -left-32 -top-32 h-[500px] w-[500px] rounded-full opacity-[0.08]"
          style={{
            background:
              "radial-gradient(circle, #ec4899 0%, transparent 70%)",
            animation: "blob1 30s ease-in-out infinite",
          }}
        />
        <div
          className="absolute -bottom-32 -right-32 h-[400px] w-[400px] rounded-full opacity-[0.06]"
          style={{
            background:
              "radial-gradient(circle, #764ba2 0%, transparent 70%)",
            animation: "blob2 25s ease-in-out infinite",
          }}
        />
      </div>

      {/* Nav */}
      <nav className="mx-auto flex max-w-5xl items-center justify-between px-6 py-6">
        <VoyageWordmark />
        <a
          href="/login"
          className="rounded-full border border-[#ec4899]/20 bg-white/80 px-4 py-2 text-[14px] font-semibold text-[#ec4899] backdrop-blur-sm transition-all hover:bg-[#ec4899] hover:text-white"
        >
          Iniciar sesión
        </a>
      </nav>

      {/* Hero */}
      <motion.section
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.6, ease }}
        className="mx-auto max-w-3xl px-6 pb-16 pt-12 text-center"
      >
        <h1 className="text-[36px] font-extrabold leading-tight tracking-tight text-[#0a0a0a] sm:text-[44px]">
          Tu agencia de viajes,{" "}
          <span className="bg-gradient-to-r from-[#ec4899] to-[#764ba2] bg-clip-text text-transparent">
            atendiendo 24/7
          </span>
        </h1>
        <p className="mx-auto mt-4 max-w-xl text-[16px] leading-relaxed text-[#666]">
          Un asistente de inteligencia artificial en WhatsApp que atiende a tus
          clientes, recopila sus datos de viaje y te entrega cotizaciones listas
          para enviar — incluso a las 3 de la mañana.
        </p>
      </motion.section>

      {/* Pricing card */}
      <motion.section
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.6, delay: 0.15, ease }}
        className="mx-auto max-w-md px-6 pb-20"
      >
        <div
          className="relative overflow-hidden rounded-3xl border-2 border-[#ec4899]/20 bg-white p-8 text-center"
          style={{
            boxShadow:
              "0 8px 40px rgba(236, 72, 153, 0.08), 0 1px 3px rgba(0,0,0,0.04)",
          }}
        >
          {/* Promo badge */}
          <div className="absolute -right-8 top-6 rotate-45 bg-gradient-to-r from-emerald-500 to-emerald-600 px-10 py-1 text-[12px] font-bold uppercase tracking-wider text-white shadow-sm">
            Promo
          </div>

          <p className="text-[13px] font-bold uppercase tracking-[0.15em] text-[#ec4899]">
            Todo incluido
          </p>

          <div className="mt-4">
            <span className="text-[15px] text-[#999] line-through">
              $999/mes
            </span>
          </div>
          <div className="mt-1 flex items-baseline justify-center gap-1">
            <span className="text-[48px] font-extrabold tracking-tight text-[#0a0a0a]">
              $499
            </span>
            <span className="text-[16px] font-medium text-[#888]">
              MXN/mes
            </span>
          </div>
          <p className="mt-1 text-[14px] text-emerald-600">
            Precio early adopter — solo 5 lugares disponibles
          </p>
          <p className="mt-0.5 text-[12px] text-[#aaa]">
            Primeros 6 meses. Después $999 MXN/mes.
          </p>

          <div className="my-6 h-px bg-gradient-to-r from-transparent via-[#ec4899]/15 to-transparent" />

          <ul className="space-y-2.5 text-left">
            {INCLUDED.map((item) => (
              <li
                key={item}
                className="flex items-start gap-2.5 text-[14px] text-[#444]"
              >
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" />
                {item}
              </li>
            ))}
          </ul>

          <a
            href="https://wa.me/5215518542255?text=Hola%2C%20me%20interesa%20Voyage%20para%20mi%20agencia"
            target="_blank"
            rel="noopener noreferrer"
            className="mt-8 flex h-12 w-full items-center justify-center gap-2 rounded-2xl bg-gradient-to-r from-[#ec4899] to-[#764ba2] text-[15px] font-bold text-white shadow-lg shadow-[#ec4899]/20 transition-all hover:shadow-xl hover:shadow-[#ec4899]/30"
          >
            <MessageSquare className="h-4 w-4" />
            Solicitar demo por WhatsApp
          </a>

          <p className="mt-3 text-[12px] text-[#bbb]">
            Sin contratos. Sin tarjeta. Solo una conversación.
          </p>
        </div>
      </motion.section>

      {/* Features grid */}
      <section className="mx-auto max-w-5xl px-6 pb-20">
        <motion.h2
          initial={{ opacity: 0 }}
          whileInView={{ opacity: 1 }}
          viewport={{ once: true }}
          className="mb-10 text-center text-[24px] font-bold text-[#0a0a0a]"
        >
          Todo lo que necesitas para no perder ni un cliente
        </motion.h2>
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {FEATURES.map((f, i) => (
            <motion.div
              key={f.title}
              initial={{ opacity: 0, y: 12 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true }}
              transition={{ delay: i * 0.05, ease }}
              className="rounded-2xl border border-black/[0.04] bg-white p-5"
              style={{
                boxShadow: "0 2px 8px rgba(0,0,0,0.02)",
              }}
            >
              <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-xl bg-[#ec4899]/10 text-[#ec4899]">
                {f.icon}
              </div>
              <h3 className="text-[15px] font-semibold text-[#0a0a0a]">
                {f.title}
              </h3>
              <p className="mt-1.5 text-[13px] leading-relaxed text-[#888]">
                {f.desc}
              </p>
            </motion.div>
          ))}
        </div>
      </section>

      {/* Social proof placeholder */}
      <section className="mx-auto max-w-3xl px-6 pb-20 text-center">
        <div className="rounded-2xl border border-dashed border-[#ec4899]/20 bg-[#ec4899]/[0.02] p-8">
          <p className="text-[15px] font-medium text-[#ec4899]">
            &ldquo;Pensaba que era imposible atender clientes de madrugada.
            Ahora me despierto con las cotizaciones listas.&rdquo;
          </p>
          <p className="mt-3 text-[13px] text-[#aaa]">
            — Próximamente: testimonios de agencias reales
          </p>
        </div>
      </section>

      {/* Final CTA */}
      <section className="mx-auto max-w-md px-6 pb-16 text-center">
        <h2 className="text-[20px] font-bold text-[#0a0a0a]">
          ¿Listo para dejar de perder clientes?
        </h2>
        <p className="mt-2 text-[14px] text-[#888]">
          Solo 5 lugares con precio early adopter. Escríbenos y te hacemos una
          demo en vivo en 10 minutos.
        </p>
        <a
          href="https://wa.me/5215518542255?text=Hola%2C%20quiero%20ver%20la%20demo%20de%20Voyage"
          target="_blank"
          rel="noopener noreferrer"
          className="mt-5 inline-flex h-11 items-center gap-2 rounded-full bg-[#0a0a0a] px-6 text-[15px] font-semibold text-white transition-all hover:bg-[#333]"
        >
          <MessageSquare className="h-4 w-4" />
          Ver demo ahora
        </a>
      </section>

      {/* Footer */}
      <footer className="border-t border-black/[0.04] py-6 text-center text-[12px] text-[#bbb]">
        Voyage · Plataforma AI para agencias de viajes ·{" "}
        <a href="/privacy" className="underline hover:text-[#888]">
          Privacidad
        </a>{" "}
        ·{" "}
        <a href="/terms" className="underline hover:text-[#888]">
          Términos
        </a>
      </footer>
    </div>
  );
}
