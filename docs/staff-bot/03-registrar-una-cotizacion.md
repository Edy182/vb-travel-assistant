# Solicitud 1: registrar una cotización

BORRADOR sacado del código de hoy. Edgar corrige; lo marcado con ¿? necesita decisión suya.

## Qué es
Alguien del staff manda material de algo que todavía no se vende y el bot lo deja registrado
para darle seguimiento. Hoy el bot no distingue cotización de venta como solicitudes: es una
venta con estatus "cotizada".

## Qué puede mandar
PDF, captura de pantalla, liga, chat exportado (.txt o .zip) o texto dictado. Varios mensajes
seguidos se juntan en una sola ráfaga (12 s de espera con archivos, 4 s con texto). Audio no.

## Qué datos intenta sacar el bot (veinte campos, casi todos pueden quedar vacíos)
- Cliente: nombre, teléfono.
- Viaje: destino, fecha de ida, fecha de vuelta, adultos, niños y sus edades, hotel, categoría del
  hotel, qué incluye, ciudad de salida.
- Dinero: precio, costo, comisión, moneda.
- Proveedor, número de reserva, tipo de documento, estatus, notas, fecha límite de pago.
Regla de fondo: si un dato no aparece, se deja vacío; nunca se inventa.

## Qué exige hoy antes de registrar
Pregunta una sola vez, en una sola frase, y si el usuario dice "regístrala así" la registra sin eso:
titular con nombre y apellido, si es cotización o venta, precio y comisión. La fecha límite de
pago solo se pregunta si ya es venta y se sabe la fecha de salida.
- ¿? Para una cotización, ¿se sigue pidiendo comisión, o el mínimo es cliente y destino?
- ¿? ¿Qué es lo mínimo sin lo cual no vale la pena registrarla?

## Reglas que ya existen
- Aviso de repetida: mismo cliente (por teléfono o por nombre), mismo destino y misma fecha de
  salida. Avisa una vez.
- El usuario siempre ve "Esto entendí… ¿lo registro así?" y puede confirmar, corregir o descartar.
- Sin cliente ni destino no hay nada que registrar.

## Qué ha salido mal (historia real)
- Inventar datos: por eso los campos quedan vacíos.
- Titular con solo nombre de pila: la venta queda huérfana, no se vuelve a encontrar.
- Dos piezas de la misma venta llegadas juntas quedaron como dos ventas: por eso la ráfaga.
- Ligas de portales armados con JavaScript que abren pero no traen datos.
- Hotel confundido con destino.
- Un itinerario de una venta ya cerrada se leyó como cotización nueva (arreglado el 25-sep).
- Chats muy largos: se recorta a los últimos 150 mil caracteres.

## Preguntas para Edgar
1. ¿Cuál es el mínimo para una cotización?
2. ¿Una cotización necesita seguimiento (fecha de vencimiento, recordatorio automático)? Se
   conecta con la solicitud 10 (recordatorios).
3. ¿Qué te ha pasado con esto que no esté en la lista de arriba?
