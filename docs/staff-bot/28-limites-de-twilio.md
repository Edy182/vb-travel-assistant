# Límites de botones y listas en Twilio (28-sep-2026)

Documento 21, corte 0, tarea 9: "verificar en la documentación de Twilio los límites de botones y listas y cómo
llega un botón tocado al webhook, antes de empezar el corte 1". Sin código nuevo — esto es lo que hacía falta
para confirmar (o corregir) lo que `staff_bot_v2/contratos.py` ya asumía.

## Botones (`twilio/quick-reply`)
- **Máximo 3 botones** en un mensaje dentro de sesión (sin plantilla aprobada por Meta) — un límite distinto y
  más chico que el de una plantilla (hasta 10). `pedir_dato` y `confirmar_antes_de_escribir` mandan dentro de
  sesión, así que el límite real para ellos es 3, no 10.
- **Título del botón: máximo 20 caracteres.**
- **Id/postback del botón: máximo 200 caracteres.**

## Lista (`twilio/list-picker`)
- **Máximo 10 filas.**
- **Cuerpo del mensaje: máximo 1024 caracteres.**
- **Título de cada fila: máximo 24 caracteres. Descripción: máximo 72. Id de cada fila: máximo 200.**
- **No puede iniciar una conversación**: solo se puede mandar dentro de una sesión de 24h ya abierta por el
  usuario. No es una restricción que nos afecte — `pedir_dato` y `confirmar_antes_de_escribir` solo mandan una
  lista como respuesta dentro de una conversación que el vendedor ya inició.

## Contra `contratos.py` (verificado, no solo leído)
- `FilaLista` (id≤200, título≤24, descripción≤72) y `MensajeLista.filas` (máximo 10) ya estaban exactamente bien.
- `MensajeBotones.botones` (máximo 3) y `BotonMensaje.titulo` (máximo 20) ya estaban bien.
- **`BotonMensaje.id` permitía hasta 256 caracteres; el límite real es 200.** Corregido. Sin esto, un id de
  201-256 caracteres habría pasado la validación de `contratos.py` y Twilio lo habría rechazado hasta llegar ahí
  — el mismo tipo de hallazgo que ya dejó una lección en este proyecto (`feedback_verify_field_names`): confiar
  en un número puesto antes sin volver a verificarlo contra la fuente real.

## Cómo llega un botón tocado al webhook
El POST de Twilio al webhook de mensajes entrantes trae dos campos de formulario nuevos, además de los usuales
(`Body`, `From`, etc.):
- **`ButtonPayload`**: el id que se le puso al botón al armarlo (el mismo valor que va en `BotonMensaje.id`
  o `FilaLista.id`). Esto es con lo que el código decide qué se tocó — nunca el texto.
- **`ButtonText`**: el texto visible del botón, solo para mostrarlo o loguearlo, no para decidir nada.

Esto confirma el diseño de "atajos" del documento 13: un botón con su identificador va directo a su destino, sin
pasar por el modelo — porque `ButtonPayload` ya trae el id exacto, no hay que interpretar texto libre. Falta
conectar esto al webhook real de `staff_bot_v2` (todavía no existe; es corte 1, pieza `entender`) — aquí solo se
deja confirmado de dónde sale el dato.

## De dónde sale
Oficial, todo de `twilio.com/docs`: `twilio/quick-reply`, `twilio/list-picker` (nota: la URL real es
`/docs/content/twiliolist-picker`, sin guión entre "twilio" y "list-picker" — la que aparece enlazada desde otras
páginas de Twilio sí lleva guión y da 404), `content-types-overview`, y `docs/whatsapp/buttons` para el payload
del webhook (`ButtonPayload`/`ButtonText`).
