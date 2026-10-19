"use client";

/**
 * Mi cuenta: cada persona pone su contraseña y elige el color del panel.
 *
 * Quien administra la franquicia le da una contraseña inicial a su gente (o el administrador de la plataforma a la
 * franquicia); esta página es para que cada quien la cambie por una que nadie más conozca. Pide la actual, y mientras
 * se está viendo la franquicia de otra persona ("Ver como") no se puede cambiar.
 */

import { useState } from "react";
import { cambiarMiContrasena } from "@/lib/api";
import { PageTransition } from "@/components/page-transition";
import { Encabezado, Fondo } from "@/components/tremor/shell";
import { Button } from "@/components/tremor/Button";
import { Input } from "@/components/tremor/Input";
import { SelectorDeTema } from "@/components/tema";

const VACIO = { actual: "", nueva: "", repetida: "" };

export default function CuentaPage() {
  const [formulario, setFormulario] = useState(VACIO);
  const [error, setError] = useState("");
  const [listo, setListo] = useState(false);
  const [guardando, setGuardando] = useState(false);

  async function guardar(evento: React.FormEvent) {
    evento.preventDefault();
    setError("");
    setListo(false);
    if (formulario.nueva !== formulario.repetida) {
      setError("Las dos contraseñas nuevas no son iguales.");
      return;
    }
    setGuardando(true);
    const respuesta = await cambiarMiContrasena(formulario.actual, formulario.nueva);
    setGuardando(false);
    if (!respuesta.ok) {
      setError(respuesta.error);
      return;
    }
    setFormulario(VACIO);
    setListo(true);
  }

  return (
    <PageTransition>
      <Fondo>
        <Encabezado titulo="Mi cuenta" detalle="Tu contraseña de acceso y el color del panel." />
        <section className="mt-6 max-w-md lg:mt-10">
          <h2 className="text-sm font-medium text-slate-950">Color del panel</h2>
          <p className="text-xs text-slate-500">Se guarda en este navegador.</p>
          <SelectorDeTema className="-ml-1.5 mt-1" />
        </section>
        <form onSubmit={guardar} className="mt-6 grid max-w-md grid-cols-1 gap-4">
          <h2 className="text-sm font-medium text-slate-950">Contraseña</h2>
          <label className="text-sm">
            Contraseña actual
            <Input
              type="password"
              autoComplete="current-password"
              value={formulario.actual}
              onChange={(e) => setFormulario({ ...formulario, actual: e.target.value })}
              required
            />
          </label>
          <label className="text-sm">
            Contraseña nueva
            <Input
              type="password"
              autoComplete="new-password"
              value={formulario.nueva}
              onChange={(e) => setFormulario({ ...formulario, nueva: e.target.value })}
              required
            />
          </label>
          <label className="text-sm">
            Repite la contraseña nueva
            <Input
              type="password"
              autoComplete="new-password"
              value={formulario.repetida}
              onChange={(e) => setFormulario({ ...formulario, repetida: e.target.value })}
              required
            />
          </label>
          {error && (
            <p role="alert" className="text-sm text-red-600">
              {error}
            </p>
          )}
          {listo && (
            <p role="status" className="text-sm text-green-700">
              Contraseña actualizada. Úsala la próxima vez que inicies sesión.
            </p>
          )}
          <div>
            <Button type="submit" disabled={guardando}>
              {guardando ? "Guardando…" : "Cambiar contraseña"}
            </Button>
          </div>
        </form>
      </Fondo>
    </PageTransition>
  );
}
