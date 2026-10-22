"use client";

/**
 * Lo que el panel necesita saber de quién entró.
 *
 * Se consulta en cada pantalla que lo necesita en vez de pasarlo por props
 * desde el layout: `checkAuth` ya se llama de todos modos, la respuesta es
 * diminuta y el navegador la sirve del mismo viaje.
 *
 * `hayEquipo` es la pregunta que contesta si vale la pena enseñar la
 * columna de Staff. En una agencia de una persona esa columna repite el
 * mismo nombre en cada renglón, y ocultarla no es una preferencia que
 * alguien tenga que configurar: el dato ya lo dice.
 */

import { useEffect, useState } from "react";
import { checkAuth } from "@/lib/api";

interface Sesion {
  is_admin: boolean;
  bot_clientes_activo: boolean;
  staff_activos: number;
  es_dueno: boolean;
  ver_como: { id: number; nombre: string; dueno?: string } | null;
  nombre: string;         // quien entró (vacío si entró con la puerta de la franquicia)
  vendedor_id: number | null;   // su id (null con la puerta de la franquicia o al ver como otra franquicia)
  franquicia: string;
  restringido: boolean;   // staff: el panel solo le muestra sus propios viajes, salvo lo que el dueño le permita
  permisos: { ver_todo: boolean; ver_comisiones: boolean; ver_documentos_sensibles: boolean };
}

export function useSesion() {
  // Arranca en 1 para que la columna NO parpadee visible mientras carga.
  const [sesion, setSesion] = useState<Sesion>({
    is_admin: false,
    bot_clientes_activo: false,
    staff_activos: 1,
    es_dueno: false,
    ver_como: null,
    nombre: "",
    vendedor_id: null,
    franquicia: "",
    restringido: false,
    permisos: { ver_todo: true, ver_comisiones: true, ver_documentos_sensibles: true },   // sin parpadeo para el dueño; el servidor dice lo real
  });

  useEffect(() => {
    checkAuth()
      .then((s) =>
        setSesion({
          is_admin: Boolean(s?.is_admin),
          bot_clientes_activo: Boolean(s?.bot_clientes_activo),
          staff_activos: Number(s?.staff_activos ?? 1),
          es_dueno: Boolean(s?.es_dueno),
          ver_como: s?.ver_como ?? null,
          // Al ver como otra franquicia, la sesión sigue siendo la de quien entró (el admin): su nombre no es el de la persona de esa franquicia.
          // El saludo lleva el de su dueño (lo manda el servidor), y la franquicia es la que se está viendo.
          nombre: s?.ver_como ? String(s.ver_como.dueno ?? "") : String(s?.vendedor_nombre ?? ""),
          vendedor_id: typeof s?.vendedor_id === "number" ? s.vendedor_id : null,
          franquicia: String(s?.ver_como?.nombre || s?.tenant_name || ""),
          restringido: Boolean(s?.restringido),
          permisos: {
            ver_todo: s?.permisos?.ver_todo ?? !s?.restringido,
            ver_comisiones: s?.permisos?.ver_comisiones ?? !s?.restringido,
            ver_documentos_sensibles: s?.permisos?.ver_documentos_sensibles ?? !s?.restringido,
          },
        })
      )
      .catch(() => {});
  }, []);

  // El filtro y la columna de «staff» solo tienen sentido si la persona ve a más de uno: quien solo ve lo suyo (sin «ver todo») no los necesita.
  return { ...sesion, hayEquipo: sesion.staff_activos > 1 && (!sesion.restringido || sesion.permisos.ver_todo) };
}
