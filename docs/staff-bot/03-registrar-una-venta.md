# Solicitud 2: registrar una venta

BORRADOR sacado del código de hoy. Edgar corrige; lo marcado con ¿? necesita decisión suya.

## Qué es
Alguien del staff manda material de un viaje que ya se vendió (o dicta los datos) y el bot lo deja
registrado. Hay dinero y un plazo del mayorista de por medio.

## Qué puede mandar
PDF, captura, liga, chat exportado (.txt o .zip) o texto dictado. Varios mensajes seguidos se juntan
en una ráfaga. Audio no.

## Qué es obligatorio hoy, en tres niveles

**Obligatorio de verdad (sin esto no se registra):** cliente o destino. Sin ninguno de los dos el bot
dice que no encontró de qué venta se trata.

**Preguntado una vez (el usuario puede decir "regístrala así" y se registra sin eso):**
- Titular con nombre y apellido.
- Si ya se vendió o es cotización.
- Precio.
- Comisión.
- Fecha límite de pago, solo si la venta ya es venta y se sabe la fecha de salida.

**Opcional (se guarda si aparece, no se pregunta):** teléfono del cliente, destino cuando hay cliente,
fechas de ida y vuelta, adultos, niños y edades, hotel y categoría, qué incluye, ciudad de salida,
costo, moneda, proveedor, número de reserva, notas.

## Qué pone el sistema solo al registrar
- Folio consecutivo por franquicia.
- Fecha de reserva: el día de hoy en hora de México (no cuándo viaja ni cuándo se paga).
- Dueño de la venta: quien la registró.
- Cliente: se busca por teléfono y, si no hay, por nombre; si no existe se crea.
- Moneda: pesos si no se dijo. Estatus: cotizada si no se dijo. Destino: "Sin destino" si quedó vacío.
- Los archivos que originaron la venta se guardan como documentos, con su texto para poder consultarlos.

## Reglas que ya existen
- Aviso de repetida: mismo cliente, mismo destino y misma fecha de salida. Avisa una vez.
- El usuario siempre ve "Esto entendí… ¿lo registro así?" y puede confirmar, corregir o descartar.
- Solo el dueño de la franquicia puede cambiar ventas de otros; cada quien cambia las suyas.
- El dinero abonado no se captura aquí: los abonos se registran aparte, después.

## Qué ha salido mal (historia real)
- Inventar datos: por eso los campos quedan vacíos.
- Titular con solo nombre de pila: la venta queda huérfana y no se vuelve a encontrar.
- Registrar sin dinero: cinco de seis casos se registraron con el precio vacío cuando no había reja.
- Fecha límite de pago olvidada: si se pasa, el mayorista cancela la reserva y se pierde la venta.
- Una venta partida en dos por llegar sus piezas separadas.
- Ligas de portales armados con JavaScript que abren pero no traen datos.
- Hotel confundido con destino.
- Un itinerario de una venta ya cerrada leído como venta nueva (arreglado el 25-sep).

## Cosas que hoy no existen y que el diseño nuevo tendría que decidir
- Pasajeros y vuelos como datos estructurados (hoy viven dentro de las notas).
- Proveedor enlazado al directorio de proveedores y a su persona de contacto (hoy es texto libre).
- El precio cotizado por separado del precio vendido, si cambia al convertir una cotización.

## Preguntas para Edgar
1. ¿Precio, comisión y titular con apellido deben seguir siendo "se pregunta una vez", o algunos
   deben ser obligatorios de verdad (sin ellos no se registra)?
2. ¿La fecha límite de pago debe ser obligatoria en una venta?
3. ¿El proveedor debe ser obligatorio, ahora que va a existir un directorio?
4. ¿Qué otro dato tiene que existir en una venta que no aparezca arriba?
5. ¿Qué te ha pasado con esto que no esté en la lista de "lo que ha salido mal"?
