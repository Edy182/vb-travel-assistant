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
      <DrawerContent className="sm:max-w-lg">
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
