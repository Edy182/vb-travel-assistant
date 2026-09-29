# Conteo de mensajes y cargo de Twilio (28-sep-2026)

Documento 21, corte 0, tarea 10 — la última del corte. Código en `staff_bot_v2/costo_mensajes.py`.

## Qué hace, en una frase
Cuenta mensajes entrantes y salientes por franquicia, hoy y este mes, y los multiplica por lo que Twilio cobra
por cada uno — junto con `gasto_llm` (documento 30), para tener en un solo lugar cuánto cuesta correr una
franquicia: canal y modelo.

## El precio, ya verificado, no re-investigado
$0.005 USD por mensaje de WhatsApp, entrante o saliente, además de las tarifas de Meta — fuente oficial de
Twilio, ya citada en el documento 22 (`twilio.com/en-us/whatsapp/pricing`). No se volvió a buscar: ese documento
ya lo dejó sourced.

## Por qué no hay una tabla ni una columna nueva
`gasto_llm` (documento 30) necesitó una tabla propia (`trazas_llm`) porque el costo de una llamada al modelo
**varía** por tokens — hay que guardarlo por fila o se pierde. El cargo de Twilio es la misma cifra fija por
mensaje, así que no hay nada que perder por no guardarlo: contar filas de `bandeja_entrada` y `bandeja_salida`
al leer, y multiplicar, da el mismo resultado. Menos una tabla que mantener.

## Qué cuenta y qué no
- `bandeja_entrada`: completa. La idempotencia por `sid` (documento 25) ya garantiza que no hay filas de más.
- `bandeja_salida`: solo `estado = 'enviado'`, por `enviado_at` (cuándo se mandó de verdad, no cuándo se puso en
  la cola). Un mensaje que se quedó en `'pendiente'` o llegó a `'fallido'` (documento 27) nunca le costó nada a
  nadie en Twilio — contarlo habría inflado el número sin motivo.
- El día y el mes son los de la franquicia (`tenants.zona_horaria`), mismo criterio que `gasto_llm`.

## Probado con inserciones reales, no con números inventados
Las pruebas usan `recepcion.recibir_mensaje` y `envio.encolar_mensaje`/`marcar_enviado` de verdad — los mismos
caminos que usaría el bot en producción — en vez de insertar filas a mano con una forma que podría no coincidir
con la real.

## Corte 0: completo
Con esta tarea se cierran las diez tareas del documento 21 para el corte 0. Lo que sigue es corte 1 (documento
21): las piezas compartidas (`entender`, `pedir_dato`, `responder`) y el subgrafo de documentos, sobre lo que
ya existe aquí.

## De dónde sale
Oficial: el precio de Twilio, ya citado en el documento 22 (no se repite la fuente). Criterio propio: contar en
vez de guardar por fila, y el corte por `enviado_at` en vez de `created_at` para lo saliente.
