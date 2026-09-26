# Pieza compartida: pedir dato (borrador, 26-sep-2026)

Diagrama y tablas: artefacto "Pieza pedir dato". Las decisiones marcadas como propuesta las resolvió Claude por
delegación de Edgar; se pueden revertir. La usan todos los subgrafos cuando falta un dato o hay que elegir.

## Estructura
`armar_pregunta` → `guardar_pregunta_pendiente` → `preguntar` (la pausa) → `leer_respuesta`. Si no se entiende:
`repreguntar` (máximo dos) y luego `dejar_en_espera`. **Sin modelo:** el texto libre lo interpreta el nodo de
modelo del subgrafo que preguntó (por ejemplo `completar_borrador` en el documento 06), que ya tiene el contexto.

## Decisiones (propuesta)
1. **Una pregunta por turno, que nombra la operación y junta lo que falte**, hasta tres datos; si son más, se
   piden los tres más importantes. Son las reglas 2 y 4 de la solicitud 13. Las guías de diseño de diálogo
   (Microsoft Copilot Studio y Google Dialogflow CX, documentación oficial de esos productos, no de LangGraph)
   coinciden en preguntar de a una cosa. El tope de tres datos es criterio mío.
2. **Opciones cerradas como botones o lista.** Fuente oficial de Meta: hasta 3 botones con título de 20
   caracteres; una lista admite hasta 10 filas con título de 24 caracteres y descripción de 72; el webhook
   devuelve el id del botón (`button_reply`) o de la fila (`list_reply`). Con más de 10 opciones, texto libre y una
   pregunta para acotar. No verifiqué los límites en Twilio.
3. **Una sola pausa por nodo; las repreguntas por aristas, no por un ciclo con la pausa dentro.** Fuente oficial de
   LangGraph (docs.langchain.com/oss/python/langgraph/interrupts): un ciclo con la pausa repite todas las
   iteraciones al reanudar; se guarda la repregunta en el estado y se vuelve al nodo con una arista condicional.
4. **Repreguntar con otra redacción y con opciones, máximo dos veces.** El patrón (repregunta distinta de la
   primera) es de la documentación oficial de Dialogflow CX; el número dos y no repetir el resumen (regla 8) son
   criterio mío y regla del usuario.
5. **Al agotar las repreguntas, la pregunta queda en espera, no se descarta.** El reloj (`avisar`) la recuerda a
   1 y 3 días y avisa del descarte a los 7, con los números de la regla 7 de la solicitud 13, propuestos por
   Claude y por confirmar en uso. La pregunta guarda su vencimiento para que el reloj la encuentre.
6. **Varias preguntas pendientes:** cada una se guarda ligada a su operación en la base; el estado del grafo solo
   recuerda la última. La respuesta corta se lee contra la última; si podría ser de otra, `entender`
   pregunta cuál (documento 13).
7. **Sin modelo en esta pieza:** las preguntas salen de plantillas por tipo de dato, con montos y fechas
   formateados por el código. Criterio propio, coherente con los documentos 07 y 14.

## Reglas de la solicitud 13 que aplica
1 cada pregunta ligada a su borrador o tarea; 2 con varios borradores dice de cuál trata; 4 una sola pregunta por
turno; 7 recordatorio a 1 y 3 días y descarte a los 7; 8 cuando no entiende, lo dice y ofrece opciones en vez de
repetir el resumen. Las reglas 3, 5 y 6 las aplican `entender` (documento 13) y `confirmar_antes_de_escribir`
(documento 14).

## De dónde sale cada decisión
Oficial: pausas de LangGraph, botones y listas de Meta, reprompt de Dialogflow CX y prácticas de Copilot Studio.
Criterio propio: tope de tres datos, máximo dos repreguntas, plantillas sin modelo.

**No verificado:** los límites de botones y listas en Twilio; que dos repreguntas sea el número adecuado con
usuarios reales; los plazos de 1, 3 y 7 días.
