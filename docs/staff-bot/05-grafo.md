# Staff bot: diseño del grafo (borrador)

Paso 4 del rediseño. Se construye sobre `04-taxonomia.md`. Edgar corrige.

## 1. Decisión: qué es un hilo (decidida)

- Un **hilo por vendedor**: `thread_id = franquicia:vendedor`, el equivalente a su chat de WhatsApp.
- Los **borradores viven en la base de datos**, como operaciones con etapa `borrador`. No están
  dentro del estado del grafo.
- El **estado del grafo** solo guarda lo de la conversación: el mensaje actual, quién escribe, la
  pregunta pendiente y las últimas frases.
- Por qué: los borradores duran días y no deben depender de cuánto se conserve un checkpoint; el
  estado se queda chico; encaja con que el borrador es una etapa de la operación.
- Costo: la regla de "¿de cuál borrador es esta respuesta?" la escribimos nosotros dentro del
  grafo, leyendo la pregunta pendiente.
- Este es un patrón común y defendible, no una regla universal. Verificar contra la documentación
  vigente de LangGraph al construir.

## 2. Estado del grafo (borrador)

Lo que viaja de paso en paso dentro del hilo:

| Grupo | Campos | Para qué |
|---|---|---|
| **Entrada** | Texto, botón tocado, archivos (nombre, tipo, ruta), momento | Lo que llegó en esta ráfaga |
| **Usuario** | Persona (id, nombre, rol: vendedor o dueño), franquicia | Permisos y a quién pertenece cada cosa |
| **Conversación** | Pregunta pendiente (sobre qué operación, qué dato o decisión, qué opciones se dieron); últimas frases; operación activa (puntero) | Entender respuestas cortas |
| **Decisión** | Qué solicitud detectó el paso de entender (una de las 14) y sobre qué operación | Lo que el siguiente paso necesita para actuar |
| **Salida** | Texto a enviar, botones, adjuntos | Lo que se le responde al usuario |
| **Control** | Identificador de traza, errores, número de reintentos | Observabilidad y fallas |

**No va en el estado** (vive en la base de datos y se consulta con herramientas): operaciones,
borradores, clientes, documentos, pagos, proveedores, recordatorios, historial.

## 3. Puntos abiertos
1. Los **archivos en espera de dueño** (llegó un archivo y falta saber de cuál operación es): ¿dónde
   viven? Propuesta: en la base de datos, como documentos sin operación y marcados pendientes; el
   estado solo guarda el puntero.
2. **Ráfagas:** varios mensajes seguidos se juntan en una sola entrada. ¿Se juntan antes de entrar al
   grafo (como hoy) o dentro?
