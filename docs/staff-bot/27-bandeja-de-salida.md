# Bandeja de salida y envío (28-sep-2026)

Documento 21, corte 0, tarea 5. Contraparte de la recepción (documento 25), en la dirección opuesta. Código en
`staff_bot_v2/envio.py`. Las decisiones marcadas como propuesta las resolvió Claude por delegación de Edgar; se
pueden revertir.

## Qué hace, en una frase
Un mensaje armado por el grafo (o por "avisar", documento 17) se guarda en `bandeja_salida` en vez de mandarse
directo; un proceso aparte lo reclama y lo manda por Twilio, con reintentos y sin mandarlo dos veces ni fuera de
orden.

## Por qué una bandeja y no mandar directo
Documento 16: "el envío lo hace un proceso aparte, para que un reintento del grafo nunca mande un mensaje dos
veces por accidente ni pierda uno". Si el nodo que arma la respuesta y el que la manda fueran el mismo paso, un
reintento del grafo (por un crash, por ejemplo) mandaría el mensaje otra vez. Separarlos, con una clave única por
entrada (`idx_bandeja_salida_clave`), hace la escritura del mensaje repetible sin efecto (constitución, principio 4).

## El mecanismo, con sus fuentes
1. **Sin ventana de cola, a diferencia de la recepción.** `rafagas_pendientes` (documento 25) espera a propósito
   a que se junten mensajes; aquí no hay ninguna razón para esperar — un mensaje pendiente se manda apenas se
   reclama.
2. **Reclamo atómico con `FOR UPDATE SKIP LOCKED`**, mismo patrón que `recepcion.py::reclamar_lote`: dos procesos
   no pueden reclamar el mismo mensaje. Se reclaman TODOS los mensajes pendientes de un destino de un golpe, no
   uno por uno — eso es lo que hace posible el orden por conversación (punto 4).
3. **Aviso instantáneo con respaldo de sondeo**, igual que la recepción: `NOTIFY`/`LISTEN` de PostgreSQL despierta
   al proceso al momento, pero la documentación oficial dice que no es confiable (se pierde si nadie escucha en
   el instante exacto); `escuchar_y_enviar` recalcula en cada vuelta cuánto falta para el próximo mensaje listo
   y usa eso como tope de espera — el respaldo real.
4. **Orden por conversación** (documento 16). Dentro de un lote reclamado, los mensajes se mandan uno por uno en
   el orden de la columna `orden`. Si uno falla, los que siguen de ESE lote no se mandan — vuelven a `'pendiente'`
   de inmediato (`_devolver_a_pendiente`) en vez de quedarse atorados en `'enviando'` para siempre. Así "confirmado"
   nunca llega antes que el resumen que se supone que confirma, y ningún mensaje se pierde en el camino.
5. **Retroceso en los reintentos.** `disponible_en` (columna nueva, no estaba en el documento 19 original — mismo
   patrón que `rafagas_pendientes`): un mensaje que falla vuelve a `'pendiente'` pero con esta columna en el futuro
   (2s, 4s), así que no se reintenta en el mismo instante. Al llegar a `MAX_INTENTOS` (3, mismo criterio que el
   resto del diseño) queda `'fallido'` para siempre — no desaparece, es cola de fallidos para revisión manual
   (documento 05, estrategia de errores).
6. **El proveedor queda aislado en una sola clase**, `TwilioProveedorEnvio`, que cumple el contrato `ProveedorEnvio`
   (un método, `enviar(mensaje) -> sid`). El resto del archivo no sabe qué proveedor hay detrás — documento 16:
   "el proveedor... queda aislado en `enviar`, así que la migración toca un solo nodo" (a Meta Cloud API directo,
   cuando se cumpla la regla del documento 22).

## Lo que SÍ y lo que NO manda el adaptador de Twilio
`TwilioProveedorEnvio` solo implementa `'texto'` y `'adjunto'` — el patrón exacto que ya usa `app.py::send_whatsapp_message`
en producción (`client.messages.create(body=, from_=, to=, media_url=[...])`), verificado ahí, no inventado aquí.
`'botones'`, `'lista'` y `'plantilla'` usan la Content API de Twilio, que **todavía no está verificada** — el
documento 21, tarea 9, la deja explícitamente pendiente ("verificar en la documentación de Twilio los límites de
botones y listas... antes de empezar el corte 1"). Ningún subgrafo que produzca esos tipos existe todavía (corte 1
en adelante), así que se deja un `NotImplementedError` explícito con el motivo, en vez de adivinar la forma de esa
API y descubrir en producción que estaba mal.

## Cola de fallidos
Igual que la recepción: `marcar_fallido_envio` suma un intento por mensaje y, al llegar a `MAX_INTENTOS`, marca
`'fallido'` para revisión manual. No se reintenta solo ni desaparece.

## Lo que la prueba con Postgres dejó como lección
1. **La primera versión de una prueba asumía que la bandeja global estaba vacía** entre pruebas del mismo archivo,
   pero `destinos_con_pendientes` es global a propósito (cualquier vendedor con algo listo) y otra prueba anterior
   del mismo archivo deja un mensaje sin reclamar (prueba solo de idempotencia). Se corrigió comprobando que el
   PAR propio no aparezca, no que la lista entera esté vacía — mismo tipo de lección que ya dejó `recepcion.py`
   sobre pruebas module-scoped compartiendo una base.
2. Las pruebas de `escuchar_y_enviar` (notificación instantánea y reconexión tras `pg_terminate_backend`) son
   copia, prácticamente línea por línea, de las de `recepcion.py::escuchar_y_reclamar` — es el mismo mecanismo,
   con la dirección de los datos invertida.

## De dónde sale
Oficial: documentación de `NOTIFY`/`LISTEN` de PostgreSQL (ya citada en el documento 25), el código de
`app.py::send_whatsapp_message` de este mismo repo (patrón de Twilio ya probado en producción). Terceros: ninguno
nuevo, reutiliza las fuentes del documento 25 para el mecanismo de reclamo y aviso. Criterio propio: `disponible_en`
con retroceso 2s/4s, `MAX_INTENTOS=3` (mismo valor que el resto del diseño), dejar `'botones'`/`'lista'`/`'plantilla'`
sin implementar en vez de adivinar su forma.

**Pendiente, con dueño ya asignado:** la forma real de `'botones'`, `'lista'` y `'plantilla'` en Twilio —
documento 21, tarea 9.
