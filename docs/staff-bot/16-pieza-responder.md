# Pieza compartida: responder (borrador, 26-sep-2026)

Diagrama y tablas: artefacto "Pieza responder". Las decisiones marcadas como propuesta las resolvió Claude por
delegación de Edgar; se pueden revertir. Es la salida del grafo. Sin modelo.

## Estructura
`armar_mensaje` → `aplicar_limites` → `retomar_cola` → `guardar_contexto` → `escribir_outbox`. Después, **fuera
del grafo**, `enviar` (con reintentos y cola de fallidos) y `registrar_traza`. Un resultado vacío va a `falla_segura`.

## Decisiones (propuesta)
1. **Los mensajes se escriben en una bandeja de salida y los manda un proceso aparte** (patrón *outbox*), en
   vez de mandarlos desde el nodo. Motivo: al reanudar o reintentar, un nodo se vuelve a ejecutar, y ni Twilio
   ni Meta traen clave de idempotencia para el envío. Fuentes de terceros (AWS Prescriptive Guidance,
   microservices.io y otras) describen el patrón; la reclamación con `FOR UPDATE SKIP LOCKED` viene de las mismas
   guías, y coincide con la cola con reclamo atómico que ya existe (documento 05).
2. **Entrega al menos una vez, y se acepta un duplicado raro.** Las mismas guías dicen que el patrón nunca
   pierde un mensaje pero puede repetirlo si el proceso cae justo entre mandar y marcar enviado. Para un chat
   es mucho más barato repetir un mensaje que perder una confirmación, y las escrituras ya son idempotentes.
   Criterio mío.
3. **Escribir a la bandeja es idempotente** con una clave única por entrada y orden, así que repetir el nodo no
   duplica filas.
4. **El proveedor queda aislado en `enviar`.** Twilio hoy, Meta directo después: la migración toca un nodo.
5. **Límites del canal.** Fuente oficial de Meta: el cuerpo de un mensaje de texto llega a 4096 caracteres, el de
   uno con botones a 1024, y Twilio limita los adjuntos a 16 MB. La documentación de Twilio que pude leer no
   dice el largo máximo del texto; no lo di por sabido. Regla propia: mensajes cortos, partidos por párrafos, con
   un máximo de tres mensajes por turno.
6. **Un adjunto por mensaje, en mensajes aparte del texto.** Criterio propio y coherente con el límite de un
   archivo por mensaje del documento 09.
7. **Orden:** se manda en secuencia por conversación, esperando a que el proveedor acepte cada mensaje. Meta no
   garantiza el orden de llegada en lo que pude leer; se anota como riesgo y no se promete.
8. **La cola de solicitudes se retoma preguntando**, con botones "Sí, sigue" y "Ya no", no ejecutándola sola.
   Criterio mío, por la regla de una pregunta por turno y porque una acción no pedida no debe correr.
9. **Sin modelo:** los textos salen de plantillas por tipo de resultado, con montos y fechas formateados por el
   código; el texto de consultar y de preguntas generales llega ya verificado (documento 07).
10. **Los avisos del reloj usan la misma bandeja y el mismo envío**, para tener un solo punto de reintentos,
    fallidos y trazas.

## Efecto en el webhook
Como el grafo no manda directo, el webhook puede contestar rápido y el envío ocurre después. Eso ayuda con el
punto 13.2 del documento 05 (límites de tiempo de Twilio, aún sin verificar), aunque la espera de 12 s por
las ráfagas sigue pendiente de revisar.

## De dónde sale cada decisión
Oficial: límites de mensaje de Meta y de adjuntos de Twilio. Terceros: outbox y reclamo con `SKIP LOCKED`.
Criterio propio: entrega al menos una vez, tres mensajes máximo por turno, retomar la cola con botones.

**No verificado:** el largo máximo del texto en Twilio, la garantía de orden de llegada, y el máximo de tres
mensajes por turno con uso real.
