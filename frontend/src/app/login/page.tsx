"use client";

/**
 * Entrada al panel.
 *
 * La forma sale tal cual de `tremorlabs/template-insights`: alineada a la
 * izquierda, sin tarjeta y sin degradado. La anterior era una tarjeta de
 * vidrio flotando sobre un degradado pastel violeta —de la marca vieja— y
 * no se parecía en nada al panel que abre después.
 *
 * La lógica de autenticación es la de siempre; lo único que cambió es cómo
 * se ve.
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import { login } from "@/lib/api";
import { Button } from "@/components/tremor/Button";
import { Divider } from "@/components/tremor/Divider";
import { Input } from "@/components/tremor/Input";
import { Label } from "@/components/tremor/Label";
import { MarcaVoyage } from "@/components/logo";
import { SelectorDeTema } from "@/components/tema";
import { SISTEMA } from "@/components/tremor/shell";

export default function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(false);
  const router = useRouter();

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(false);
    setLoading(true);
    try {
      const res = await login(email, password);
      const data = await res.json();
      if (data?.success) {
        router.push("/dashboard");
        return;
      }
      setError(true);
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div
      style={SISTEMA}
      className="relative flex min-h-dvh items-center justify-center overflow-hidden bg-slate-50 p-4 selection:bg-cyan-200/60 sm:p-6 dark:bg-gray-950"
    >
      {/* El mismo resplandor cian tenue que el fondo del panel. */}
      <div aria-hidden className="pointer-events-none absolute -left-32 -top-32 size-96 rounded-full bg-cyan-500/[.08] blur-3xl dark:hidden" />
      <SelectorDeTema className="absolute right-3 top-3 z-10" />
      <div className="relative flex w-full flex-col items-center sm:max-w-md">
        <MarcaVoyage className="scale-125" />

        <div className="mt-8 flex flex-col items-center text-center">
          <h1 className="text-2xl font-semibold text-gray-900 dark:text-gray-50">
            Entra a tu panel
          </h1>
        </div>

        <div className="mt-10 w-full">
          <form onSubmit={onSubmit} className="flex w-full flex-col gap-y-4">
            <div>
              <Label htmlFor="email" className="text-base font-medium">
                Correo electrónico
              </Label>
              <Input
                id="email"
                name="email"
                type="email"
                autoComplete="email"
                placeholder="tu@agencia.com"
                className="mt-2 py-2.5"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>
            <div>
              <Label htmlFor="password" className="text-base font-medium">
                Contraseña
              </Label>
              <Input
                id="password"
                name="password"
                type="password"
                autoComplete="current-password"
                placeholder="••••••••"
                className="mt-2 py-2.5"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>

            {error && (
              <p className="text-sm text-red-600 dark:text-red-500">
                Correo o contraseña incorrectos.
              </p>
            )}

            <Button type="submit" isLoading={loading} className="mt-2 w-full py-2.5 text-base">
              Entrar
            </Button>
          </form>

          <Divider />

          <p className="text-xs text-gray-500 dark:text-gray-500">
            ¿Problemas para entrar? Escríbele a quien administra tu agencia.
          </p>
          <p className="mt-2 text-xs text-gray-500 dark:text-gray-500">
            Al entrar, tus datos se tratan como explica el{" "}
            <a href="/privacy" className="underline hover:text-gray-700">
              aviso de privacidad
            </a>
            .
          </p>
        </div>
      </div>
    </div>
  );
}
