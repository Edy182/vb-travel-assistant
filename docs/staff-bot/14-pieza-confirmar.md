# Pieza compartida: confirmar antes de escribir (borrador, 26-sep-2026)

Diagrama y tablas: artefacto "Pieza confirmar antes de escribir". Las decisiones marcadas como propuesta las
resolvió Claude por delegación de Edgar; se pueden revertir. La usan registrar y convertir (06), cancelar y los
cambios de dinero o plazos (08), pagos (10), recordatorios nuevos (11) y borrar proveedores (12). No la usan los
documentos (09), agregar proveedores (12) ni los cambios sin riesgo.

## Estructura
`revisar_rejas` → `guardar_propuesta` → `mostrar_y_esperar` (la pausa) → `interpretar_respuesta` →
`revalidar` → `escribir`. Salidas: `descartar`, `vencida`, `ya_ejecutada`, `conflicto`, o volver al subgrafo que
preguntó. **Sin modelo:** el resumen lo arma el código con datos crudos y una plantilla por acción.

## Decisiones (propuesta)
1. **Una sola pausa por nodo, en su propio nodo, con lo previo repetible.** Fuente oficial de LangGraph
   (docs.langchain.com/oss/python/langgraph/interrupts): el nodo se vuelve a ejecutar desde el principio al
   reanudar; los efectos previos a la pausa deben ser idempotentes; el orden de varias pausas cuenta; no se
   envuelve la pausa en `try/except`; y no se hace un ciclo con la pausa dentro, sino una arista condicional que
   vuelve al nodo. Por eso `guardar_propuesta` va antes y aparte, y las repreguntas se hacen por aristas.
2. **Aprobar o rechazar como valor de reanudación:** patrón oficial (`Command(resume=...)` que decide el
   camino), ampliado a tres salidas: confirmar, corregir, descartar.
3. **Botones de WhatsApp: máximo tres, título de hasta 20 caracteres, cuerpo de hasta 1024 e id de hasta 256**
   (fuente oficial de Meta, developers.facebook.com, "Interactive reply buttons"). Cabe "Confirmar", "Corregir"
   y "Descartar". El id lleva la propuesta y la decisión, por ejemplo `c:<id>:ok`, y al tocarlo llega en el
   objeto `button_reply`. Esto es de la API de Meta directo; hoy el bot pasa por Twilio y no verifiqué que sus
   límites sean iguales.
4. **Vencimiento en el servidor, no en el botón.** Un botón de WhatsApp sigue siendo tocable para siempre;
   la propuesta guarda su vencimiento y, al confirmar, `revalidar` rechaza lo vencido con un mensaje y ofrece
   prepararla otra vez. Una propuesta vencida no se reabre. Apoyo de terceros (documentación de Agno y
   repositorios de agentes): fallar hacia el lado seguro (no ejecutar) al vencer, y que el vencido no se pueda
   accionar. **El plazo (propuesta: 24 horas) es criterio mío.** Los borradores duran días (documento 05); lo que
   vence es el resumen mostrado, no el borrador.
5. **Revalidar antes de escribir:** vencimiento, ya ejecutada, versión de la operación y permiso. Es la misma
   comprobación de versión de los documentos 08 y 10, hecha en una sola pieza. Criterio propio.
6. **Idempotencia por id de propuesta:** tocar Confirmar dos veces, o reintentar tras una falla, devuelve el
   resultado de la primera vez y no escribe otra.
7. **Solo confirma un botón o un sí claro.** Un texto que no es un sí claro no confirma: pasa por `entender`
   con la confirmación pendiente (documento 13). La lista de "sí claros" es corta y de código; hay que
   escribirla con casos de eval reales ("dale", "sí, regístrala", "confirmo").
8. **Los números y los nombres los pone el código.** El resumen se arma con plantillas y formato de dinero y
   fechas en código; el modelo no participa. Criterio propio, coherente con `verificar_cifras` del documento 07.

## Reglas que aplica
Dinero y plazos siempre piden confirmación; registrar y cancelar también; confirmar exige un sí claro o el botón
(solicitud 13, regla 5); los cambios muestran el antes y el después (documento 08); nunca datos a medias
(documento 05).

## De dónde sale cada decisión
Oficial: pausas y reanudación (LangGraph), botones (Meta). Terceros: vencimiento y fallar cerrado. Criterio
propio: el plazo de 24 horas, revalidar en una sola pieza, la lista de "sí claros" y el resumen por plantilla.

**No verificado:** los límites de botones en Twilio; el plazo de vencimiento adecuado en uso real; cómo se
comporta un botón tocado después de que el grafo cambió de versión (punto 13.3 del documento 05).
