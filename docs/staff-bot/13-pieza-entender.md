# Pieza compartida: entender (borrador, 26-sep-2026)

Diagrama y tablas: artefacto "Pieza entender". Las decisiones marcadas como propuesta las resolvió Claude por
delegación de Edgar; se pueden revertir. Es la puerta del grafo: decide qué quiere la persona y a qué paso va.

## Estructura
`leer_contexto` (recuperación) → `atajos` (código) → `clasificar_solicitud` (modelo) → `compuerta` (código) →
`enrutar`. Si algo no queda claro: `pedir_dato`; si es ajeno al trabajo: `fuera_de_alcance`; si el modelo falla:
`falla_segura`. Es un subgrafo con un solo nodo de modelo.

## Decisiones (propuesta)
1. **Los botones con identificador no pasan por el modelo.** Confirmar o Cancelar reanuda su pausa; Hecho y
   Posponer van a recordatorios; Registrar pago va a pagos. Criterio propio, apoyado en el principio de reglas
   en código antes que en el modelo.
2. **Salida con esquema estricto y una etiqueta forzada.** Fuente oficial de Anthropic (platform.claude.com,
   "Structured outputs" y "Strict tool use"): para clasificar se usa una herramienta con un campo de valores
   fijos (enum) y `tool_choice` que obliga a usarla; con `strict: true` la salida cumple el esquema.
3. **Enrutamiento:** patrón *routing* y `Command` o aristas condicionales, oficiales de LangGraph
   (docs.langchain.com/oss/python/langgraph/graph-api).
4. **Sin porcentaje de confianza del modelo.** Guías de terceros (futureagi, Respan y otras) dicen que la
   confianza que dice el modelo está mal calibrada, y que los umbrales no sirven hasta calibrarlos con datos.
   En su lugar hay una salida "no está claro" y la compuerta actúa por reglas. Es fuente de terceros, no oficial.
5. **El modelo propone y el código decide:** el modelo dice qué solicitud cree y si el mensaje responde a la
   pregunta pendiente; la compuerta aplica las reglas de la solicitud 13 (responder a la pendiente, preguntar
   si es duda, aclarar, rechazar). Apoyo de terceros: "el clasificador propone; una compuerta por delante de
   cada acción exige los datos validados y la autenticación".
6. **Hasta dos solicitudes por mensaje, una a la vez.** La segunda espera en una cola del estado y se retoma
   al terminar la primera, diciendo cuál va primero. Apoyo de terceros (ML6 y otros): manejar las intenciones
   por separado y confirmar las detectadas. Tres o más: se atiende la primera y se dice que el resto espere.
7. **Dos solicitudes con archivo:** el enrutador recibe los nombres de archivo, el texto que lo acompaña y un
   resumen de los borradores abiertos, para distinguir "material para registrar" de "archivo de una venta
   existente". Es el caso que ya falló en producción (un itinerario leído como venta nueva).
8. **Falla segura:** si el modelo falla o su salida no cumple el esquema, un reintento y luego se pregunta al
   usuario; nunca hay un paso por defecto. Apoyo de terceros (ejemplos de agentes financieros en LangGraph):
   fallar hacia el lado seguro.
9. **Modelo:** empezar con Haiku 4.5, que ya es el clasificador actual, y decidir por evals si conviene Sonnet.
   No se decide sin datos.

## Bloqueo que hay que resolver antes de fijar el modelo: falta el conjunto de evaluación
No hay un conjunto etiquetado de mensajes reales para el enrutador. Sin él, elegir modelo, ajustar el prompt o
decidir cuándo pregunta "no está claro" es iterar a ciegas. Propuesta: armar de 60 a 100 mensajes reales de las
trazas de producción con su solicitud correcta (incluyendo los que fallaron: apellido suelto, archivo sin
dueño, respuesta corta ambigua) y correrlos con el mecanismo de grabaciones (`--grabar` una vez, luego
reproducir gratis), como ya se hace en `evals/crm/`.

## Contradicción abierta, ya anotada en el documento 05 (§13.1 y §14.6)
La compuerta supone que una respuesta a una pregunta pendiente **sí pasa por `entender`** (para detectar si es
respuesta o material nuevo). Los subgrafos 06 a 12 y el diagrama v2 suponían que la respuesta reanuda directo en
el paso que preguntó. Este documento resuelve la contradicción a favor de pasar por `entender`, porque es la
única forma de cumplir la regla de "cambia de tema y el borrador espera" de la solicitud 13; el costo es una
llamada al modelo por respuesta corta. Los atajos de botón la evitan cuando se puede. Hay que confirmarlo con la
prueba de LangGraph con Postgres del documento 05.

## De dónde sale cada decisión
Oficial: salida estructurada y herramienta forzada (Anthropic), enrutamiento (LangGraph). Terceros:
confianza mal calibrada, varias intenciones, falla segura. Criterio propio: los atajos por botón, la cola de
dos solicitudes y que la respuesta pase por `entender`.

**No verificado:** cómo se comporta LangGraph si llega un mensaje con una pausa abierta (punto 13.1); el
rendimiento de Haiku como enrutador con nuestros mensajes reales.
