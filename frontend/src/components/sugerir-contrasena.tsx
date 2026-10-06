"use client";

/**
 * El botón «Sugerir contraseña» de los formularios donde alguien le da la contraseña inicial a otra persona.
 *
 * Genera tres palabras comunes y dos números (`pino-luna-mesa-47`), la pone en el campo y la muestra a la vista:
 * el campo es de tipo contraseña y después ya no se puede leer, así que esta es la ocasión de anotarla o dictarla.
 */

import { useState } from "react";
import { Button } from "@/components/tremor/Button";
import { sugerirContrasena } from "@/lib/contrasena";

export function SugerirContrasena({ onSugerida }: { onSugerida: (contrasena: string) => void }) {
  const [frase, setFrase] = useState("");

  return (
    <div className="flex flex-wrap items-center gap-3 text-sm sm:col-span-2">
      <Button
        type="button"
        variant="secondary"
        onClick={() => {
          const nueva = sugerirContrasena();
          setFrase(nueva);
          onSugerida(nueva);
        }}
      >
        Sugerir contraseña
      </Button>
      {frase && (
        <span>
          Contraseña sugerida: <strong className="font-mono">{frase}</strong>. Anótala o díctala ahora: después ya no se puede ver.
        </span>
      )}
    </div>
  );
}
