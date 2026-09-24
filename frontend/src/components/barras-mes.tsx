"use client";

/**
 * Vendidas, abiertas y canceladas por mes.
 *
 * Es la única gráfica del panel y es deliberado: aquí el ojo ve la
 * tendencia y una tabla de doce renglones no. En Resumen y Comisiones el
 * número grande ya es lo correcto — una gráfica de un solo mes no dice nada
 * que el número no diga, y llenar un panel de gráficas es cómo se deja de
 * mirar cualquiera de ellas.
 *
 * Barras apiladas y no tres series sueltas: la altura total es cuántos
 * viajes entraron ese mes, que es la primera pregunta, y el color dice en
 * qué acabaron.
 */

import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { mes } from "@/components/panel";

interface PorMes {
  mes: string;
  vendidas: number;
  cotizadas: number;
  canceladas: number;
}

// Los mismos colores que las etiquetas de estatus en las tablas. Que el
// verde signifique lo mismo en los dos lados es la mitad de poder leer un
// panel sin instrucciones.
const COLORES = {
  vendidas: "#059669",
  cotizadas: "#d97706",
  canceladas: "#ef4444",
};

export function BarrasMes({ datos }: { datos: PorMes[] }) {
  // Llegan del más reciente al más viejo, que es como se lee una tabla.
  // Una gráfica se lee al revés: el tiempo corre hacia la derecha.
  const serie = [...datos].reverse().map((d) => ({ ...d, etiqueta: mes(d.mes) }));

  return (
    <div
      className="rounded-lg border border-[#e5e7eb] bg-white p-4"
      style={{ boxShadow: "0 2px 8px rgba(0,0,0,0.03)" }}
    >
      <ResponsiveContainer width="100%" height={260}>
        <BarChart data={serie} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#f0f0f0" vertical={false} />
          <XAxis
            dataKey="etiqueta"
            tick={{ fontSize: 12, fill: "#999" }}
            axisLine={false}
            tickLine={false}
          />
          <YAxis
            tick={{ fontSize: 12, fill: "#999" }}
            axisLine={false}
            tickLine={false}
            allowDecimals={false}
          />
          <Tooltip
            cursor={{ fill: "rgba(0,0,0,0.03)" }}
            contentStyle={{
              borderRadius: 8,
              border: "1px solid #e5e7eb",
              fontSize: 13,
              boxShadow: "0 4px 12px rgba(0,0,0,0.06)",
            }}
          />
          <Legend wrapperStyle={{ fontSize: 12, paddingTop: 8 }} />
          <Bar dataKey="vendidas" stackId="a" fill={COLORES.vendidas} name="Vendidas" />
          <Bar dataKey="cotizadas" stackId="a" fill={COLORES.cotizadas} name="Abiertas" />
          <Bar
            dataKey="canceladas"
            stackId="a"
            fill={COLORES.canceladas}
            name="Canceladas"
            radius={[4, 4, 0, 0]}
          />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
