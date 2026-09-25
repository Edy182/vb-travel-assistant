"use client";

/**
 * El cajón que se abre al tocar un renglón: la venta completa.
 *
 * La tabla enseña siete columnas porque más no caben; una venta tiene
 * dieciocho campos. Antes, para ver el número de reserva o las notas había
 * que ir a preguntarle al bot por WhatsApp.
 *
 * Es solo de lectura por ahora. Editar desde aquí es lo siguiente, y
 * necesita una ruta que escriba — hoy los cambios pasan por la conversación,
 * que es donde está la reja del motivo y la del dinero.
 */

import { useEffect, useState } from "react";
import { RiFileTextLine } from "@remixicon/react";
import { getDocumentos } from "@/lib/api";
import {
  Drawer,
  DrawerBody,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
} from "@/components/tremor/Drawer";
import { Button } from "@/components/tremor/Button";
import { Badge } from "@/components/tremor/Badge";
import { Divider } from "@/components/tremor/Divider";
import { cuando, dinero, fecha } from "@/components/panel";
import { SISTEMA } from "@/components/tremor/shell";
import type { Viaje } from "@/components/tabla/columnas-viajes";

const VARIANTE: Record<string, "success" | "warning" | "error" | "neutral"> = {
  vendida: "success",
  cotizada: "warning",
  cancelada: "error",
};

function Dato({ etiqueta, valor }: { etiqueta: string; valor?: string | null }) {
  if (!valor) return null;
  return (
    <div className="flex items-start justify-between gap-6 py-2">
      <dt className="text-sm text-gray-500 dark:text-gray-500">{etiqueta}</dt>
      <dd className="text-right text-sm font-medium text-gray-900 dark:text-gray-50">
        {valor}
      </dd>
    </div>
  );
}

interface Documento {
  id: number;
  tipo: string;
  nombre_archivo: string;
  descarga: string;
  created_at: string;
}

/**
 * Los archivos de la venta.
 *
 * Se piden al abrir el cajón y no con la lista: son cinco o seis por venta y
 * traerlos para todas las que hay en pantalla sería pedir cien consultas
 * para enseñar ninguna.
 */
function Documentos({ ventaId }: { ventaId: number }) {
  const [docs, setDocs] = useState<Documento[]>([]);

  useEffect(() => {
    let vivo = true;
    getDocumentos(ventaId)
      .then((d) => vivo && setDocs(d))
      .catch(() => {});
    return () => {
      vivo = false;
    };
  }, [ventaId]);

  if (!docs.length) return null;
  return (
    <>
      <Divider />
      <p className="text-sm text-gray-500 dark:text-gray-500">Documentos</p>
      <ul className="mt-2 space-y-1">
        {docs.map((d) => (
          <li key={d.id}>
            <a
              href={d.descarga}
              target="_blank"
              rel="noreferrer"
              className="flex items-center gap-2 rounded-md p-1.5 text-sm text-gray-900 hover:bg-gray-50 dark:text-gray-50 dark:hover:bg-gray-900"
            >
              <RiFileTextLine className="size-4 shrink-0 text-gray-400" />
              <span className="truncate">{d.nombre_archivo}</span>
              {d.tipo && d.tipo !== "otro" ? (
                <span className="shrink-0 text-xs text-gray-400">{d.tipo}</span>
              ) : null}
            </a>
          </li>
        ))}
      </ul>
    </>
  );
}

export function CajonViaje({
  viaje,
  abierto,
  onCambio,
}: {
  viaje: Viaje | null;
  abierto: boolean;
  onCambio: (v: boolean) => void;
}) {
  if (!viaje) return null;
  const falta = (viaje.precio_venta || 0) - (viaje.abonado || 0);
  const c = cuando(viaje.fecha_limite_pago);

  return (
    <Drawer open={abierto} onOpenChange={onCambio}>
      {/* El Drawer se porta fuera de <DashboardShell> —a document.body—, así
          que no hereda el SISTEMA que compensa el font-size:62.5% de la
          raíz. Sin esto, las letras del cajón salen minúsculas aunque el
          resto del panel se vea bien: es el mismo bug de siempre, en una
          pantalla nueva que nadie se acordó de compensar. */}
      <DrawerContent className="sm:max-w-lg" style={SISTEMA}>
        <DrawerHeader>
          <DrawerTitle className="flex items-center gap-3">
            {viaje.cliente_nombre}
            <Badge variant={VARIANTE[viaje.estatus] || "neutral"}>
              {viaje.estatus}
            </Badge>
          </DrawerTitle>
          <DrawerDescription className="mt-1 text-sm">
            {viaje.destino}
            {viaje.folio ? ` · folio #${viaje.folio}` : ""}
          </DrawerDescription>
        </DrawerHeader>

        <DrawerBody>
          <dl className="divide-y divide-gray-200 dark:divide-gray-800">
            <Dato etiqueta="Teléfono" valor={viaje.cliente_telefono} />
            <Dato etiqueta="Hotel" valor={viaje.hotel} />
            <Dato
              etiqueta="Fechas"
              valor={
                viaje.fecha_ida
                  ? `${fecha(viaje.fecha_ida)}${
                      viaje.fecha_vuelta ? ` – ${fecha(viaje.fecha_vuelta)}` : ""
                    }`
                  : null
              }
            />
            <Dato etiqueta="Proveedor" valor={viaje.proveedor} />
            <Dato etiqueta="Reserva" valor={viaje.numero_reserva} />
            <Dato etiqueta="Staff" valor={viaje.vendedor_nombre} />
          </dl>

          <Divider />

          <dl className="divide-y divide-gray-200 dark:divide-gray-800">
            <Dato
              etiqueta="Precio"
              valor={dinero(viaje.precio_venta, viaje.moneda)}
            />
            <Dato etiqueta="Costo" valor={dinero(viaje.costo, viaje.moneda)} />
            <Dato
              etiqueta="Comisión"
              valor={dinero(viaje.comision, viaje.moneda)}
            />
            {viaje.abonado > 0 || viaje.fecha_limite_pago ? (
              <>
                <Dato etiqueta="Abonado" valor={dinero(viaje.abonado, viaje.moneda)} />
                <Dato
                  etiqueta="Saldo"
                  valor={falta > 0 ? dinero(falta, viaje.moneda) : "pagado"}
                />
                <Dato
                  etiqueta="Liquidar antes del"
                  valor={
                    viaje.fecha_limite_pago
                      ? `${fecha(viaje.fecha_limite_pago)} · ${c.texto}`
                      : null
                  }
                />
              </>
            ) : null}
          </dl>

          {viaje.motivo_cancelacion ? (
            <>
              <Divider />
              <dl>
                <Dato etiqueta="Motivo" valor={viaje.motivo_cancelacion} />
              </dl>
            </>
          ) : null}

          <Documentos ventaId={viaje.id} />

          {viaje.notas ? (
            <>
              <Divider />
              <p className="text-sm text-gray-500 dark:text-gray-500">Notas</p>
              <p className="mt-1 whitespace-pre-wrap text-sm text-gray-900 dark:text-gray-50">
                {viaje.notas}
              </p>
            </>
          ) : null}
        </DrawerBody>

        <DrawerFooter>
          <DrawerClose asChild>
            <Button variant="secondary" className="w-full">
              Cerrar
            </Button>
          </DrawerClose>
        </DrawerFooter>
      </DrawerContent>
    </Drawer>
  );
}
