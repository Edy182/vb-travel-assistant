# Proveedor de IA y canal de WhatsApp (borrador, 26-sep-2026)

Dos decisiones que el plan daba por hechas y que Edgar pidió revisar: si Anthropic es el proveedor de modelos más indicado para este bot, y si el canal de WhatsApp se queda en Twilio.
Las decisiones marcadas como propuesta las resolvió Claude por delegación de Edgar; se pueden revertir. Lo que no se pudo verificar lleva `[NEEDS CLARIFICATION]`.

**Aviso de sesgo:** quien escribe esto es un modelo de Anthropic. Por eso la conclusión de la parte A no descansa en mi opinión sino en una comparación con los datos del propio proyecto.

## A. Proveedor de modelos

### Qué exige este bot de un modelo
1. Español de México, con mensajes muy cortos que solo se entienden con el contexto ("2", "Marisol", "Sin respuesta"): más de la mitad de los mensajes reales.
2. Salida estructurada que cumpla un esquema (contratos, documento 20), sin inventar datos.
3. Leer PDF e imágenes de itinerarios y cotizaciones de mayoristas.
4. Latencia baja en lo corto (enrutar en unos 2 segundos) y costo bajo.
5. Manejo de datos personales de clientes (nombres, teléfonos, itinerarios).
6. Audio: hoy se resuelve con un paso de reconocimiento de voz antes del modelo (documento 06), así que **no depende del proveedor del modelo**. Verificado el 26-sep-2026:
   - **Anthropic no acepta audio** (su API de modelos solo declara imagen y PDF de entrada).
   - **OpenAI sí:** el modelo `gpt-audio` acepta audio y devuelve texto o salida estructurada (según su página de modelos, vía un resumen de búsqueda), y hay modelos de transcripción aparte (`gpt-transcribe`, `whisper-1`; documentación oficial, con pista de idioma `es`).
     **Pero la lista oficial de formatos de transcripción es mp3, mp4, mpeg, mpga, m4a, wav y webm, sin ogg ni opus**, y el límite es de 25 MB. Un mensaje de voz de WhatsApp suele llegar como ogg con códec opus (conocimiento mío, sin verificar con un audio real), así que habría que convertirlo antes.
   - **Google Gemini sí, y con ogg y opus en su lista oficial** de formatos; cuenta 32 tokens por segundo de audio (1,920 por minuto), es decir, del orden de una milésima de dólar por minuto con el precio de audio de Gemini 3.1 Flash-Lite (0.50 dólares por millón de tokens de audio; cálculo mío).
   - **Leer el audio directo con el modelo** (sin transcribir antes) se puede con OpenAI y con Google, pero perdería el texto que el bot muestra ("esto entendí") y la confianza de la transcripción que decide cuándo preguntar. Se mantiene el paso aparte y el corte 8 compara ambos caminos con audios reales.

### Precios (dólares por millón de tokens de entrada y salida)
| Modelo | Precio | Fuente |
|---|---|---|
| Claude Haiku 4.5 | 1 / 5 | Oficial de Anthropic |
| Claude Sonnet 5 | 2 / 10 | Oficial de Anthropic |
| Claude Opus 5.5 | 4 / 20 | Oficial de Anthropic |
| Gemini 3.5 Flash-Lite | 0.30 / 2.50 | Oficial de Google |
| Gemini 3.1 Flash-Lite | 0.25 / 1.50 (audio de entrada 0.50) | Oficial de Google |
| Gemini 3.8 Flash | 0.75 / 3.75 hasta el 31-dic-2026; después 1.50 / 7.50 | Oficial de Google |
| OpenAI GPT-5 mini | 0.25 / 2.00 | Tercero (agregadores de precios); la página oficial de OpenAI respondió 403 |
| OpenAI gpt-5.6-luna, terra y sol | 0.20 / 1.20; 2 / 12; 5 / 30 | Tercero |
Los modelos pequeños de Google y OpenAI cuestan de 3 a 5 veces menos por token que Haiku 4.5. **Aun así el costo del modelo no decide:** según el CLAUDE.md una franquicia gasta unos 2 dólares al mes en modelo, y como se ve
en la parte B, la mensajería pesa varias veces más.

### Privacidad de los datos
- **Anthropic (oficial, `platform.claude.com/docs/en/manage-claude/api-and-data-retention`):** los datos retenidos nunca se usan para entrenar sin permiso expreso; el contenido de los mensajes no se retiene por defecto, salvo en los "modelos cubiertos"
  (Fable 5, Fable 5.1, Mythos 5 y Mythos 5.1), que exigen 30 días de retención. Los modelos que proponemos (Haiku 4.5, Sonnet 5, Opus 5.5) no están entre ellos.
- **OpenAI y Google (resúmenes de terceros):** ninguno entrena con datos de la API por defecto; Google guarda entradas y salidas 24 horas por defecto y hay que apagarlo por proyecto. No leí sus políticas oficiales.
- **Pendiente para cualquiera de los tres `[NEEDS CLARIFICATION]`:** los datos de clientes salen a servidores en Estados Unidos. Hay que revisar qué exige la ley mexicana de protección de datos personales de particulares (transferencias y aviso de privacidad)
  y el contrato de tratamiento de cada proveedor. No lo verifiqué y no soy abogado.

### Lo que sé y lo que no
- **No verificado:** cuál modelo entiende mejor el español corto de tus vendedores, cuál lee mejor tus PDF, cuál cumple mejor el esquema. No encontré una fuente confiable que responda esto para este caso, y los índices públicos no miden tu tarea.
- Las tres familias ofrecen salida estructurada y herramientas. Como los contratos (documento 20) son esquemas JSON, son portables: no atan a un proveedor.
- El bot ya tiene integrado y grabado Anthropic (grabadora, caché, herramientas estrictas), así que cambiar tiene un costo real.

### Propuesta
1. **Anthropic sigue como proveedor de partida.** No hay evidencia para cambiarlo y sí un costo de cambio.
2. **Comparar con datos, no con opinión.** Tarea nueva del corte 0: una comparación de tres proveedores (Anthropic, un modelo pequeño de Google y uno de OpenAI) sobre las tareas cortas y cerradas: el enrutador (89 casos), el clasificador de archivos, el motivo de cancelación
   y el pago, más la extracción de `evals/crm/run.py` para los PDF. Mide exactitud, latencia y costo por corrida. Costo estimado: de 1 a 3 dólares por proveedor con las cifras de arriba (es una estimación mía).
3. **Cambiar un nodo solo si gana con datos:** igual o mayor exactitud y menor costo o latencia. Cada nodo puede tener su proveedor porque cada uno ya tiene su contrato.
4. **Una interfaz mínima para llamar al modelo** (entrada de nodo, esquema, salida validada) con un adaptador por proveedor, sin abstraer más que eso: las funciones propias de cada uno (caché, herramientas estrictas, lectura de PDF) se aprovechan dentro de su adaptador.
5. **Riesgo de depender de uno solo:** si el proveedor cae, el bot cae. Un segundo proveedor de respaldo no es prioridad ahora; queda anotado para cuando haya clientes reales.
La decisión de proveedor del reconocimiento de voz es aparte (corte 8): probar de 5 a 10 audios reales con al menos dos proveedores.

## B. Canal de WhatsApp: Twilio o Meta directo

### Qué dijo Edgar y qué encuentro
Edgar prefiere quedarse en Twilio. No encuentro en este proyecto una decisión previa de "quedarse en Twilio": lo que hay es que el diseño aísla el proveedor en un adaptador ("Twilio hoy, Meta directo después", documentos 16 y 17), y que el plan
pedía iniciar la migración a Meta desde la fase 0. Eso último lo puse yo, y venía del CLAUDE.md anterior al rediseño ("migrar de Twilio a Meta"). Con la preferencia de Edgar, la decisión cambia, y el diseño lo permite sin rehacer nada.

### El costo que hay que ver
Fuente oficial de Twilio (`twilio.com/en-us/whatsapp/pricing`): Twilio cobra **0.005 dólares por mensaje de WhatsApp, entrante o saliente, además de las tarifas de Meta, y lo cobra también dentro de la ventana de 24 horas**, donde Meta no cobra mensajes ni plantillas de utilidad.
Con Meta directo no hay ese cargo por mensaje.

Orden de magnitud con los datos de las trazas (que son de prueba y de dos personas, así que solo sirven de referencia): 178 mensajes entrantes en unos 4 días y, según las trazas, unas 71 respuestas del bot en 88 turnos; suponiendo entre 1 y 1.5 mensajes de salida por turno, son entre 65 y 75 mensajes al día para 2 personas, unos 1,000 al mes por persona.
| Suposición | Personas por franquicia | Mensajes al mes por franquicia | Cargo de Twilio por franquicia (dólares) | Con 20 franquicias |
|---|---|---|---|---|
| Uso como en las pruebas | 3 | 3,000 | 15 | 300 |
| Uso la mitad | 3 | 1,500 | 7.50 | 150 |
| Uso como en las pruebas | 5 | 5,000 | 25 | 500 |
Contra un precio de 999 pesos (unos 50 dólares al mes, con el tipo de cambio implícito de las tarifas de Meta), el cargo de Twilio sería de entre el 15 % y el 50 % del ingreso por franquicia, y con 20 franquicias supera por sí solo el presupuesto total de unos 225 dólares al mes del CLAUDE.md
(que contaba Meta directo). **El volumen real es lo que falta:** se mide con las primeras franquicias.

### Qué sigue igual con Twilio
1. **La verificación del negocio y la aprobación de las seis plantillas siguen siendo necesarias**: las plantillas las aprueba Meta aunque se envíen por Twilio (Twilio las gestiona y muestra su estado: aprobada, pendiente, rechazada, pausada).
   Lo que cambia es que "migrar a Meta Cloud API" sale del camino crítico y se sustituye por registrar el remitente de WhatsApp en Twilio. `[NEEDS CLARIFICATION]` los requisitos exactos de Twilio para el remitente y la verificación.
2. **Los botones y listas:** los límites que verifiqué son de la API de Meta (3 botones de 20 caracteres, listas de 10 filas). La documentación de Twilio que leí no los da ni dice cómo llega el botón tocado al webhook (solo confirma el parámetro `ButtonText`).
   `[NEEDS CLARIFICATION]` verificar en Twilio antes del corte 1, porque el diseño de `pedir_dato` y `confirmar_antes_de_escribir` depende de ello.

### Propuesta
1. **Twilio para el desarrollo y las primeras franquicias**, como prefiere Edgar; el diseño no cambia.
2. **Medir el volumen real** desde el primer día (la bandeja de salida y la de entrada ya lo cuentan) y registrar el cargo de Twilio por franquicia junto con `gasto_llm`.
3. **Regla de cambio, propuesta:** pasar a Meta directo cuando el cargo de Twilio por franquicia pase del 10 % del precio de la suscripción, o al llegar a 5 franquicias, lo que ocurra primero. El cambio toca solo el adaptador de `enviar` y la lectura del mensaje entrante.
4. **Actualizar el CLAUDE.md** del proyecto, que dice "no recomiendes Twilio para funciones nuevas; nos estamos moviendo fuera de él". Contradice la decisión de Edgar y confundiría a las próximas sesiones. Solo se cambia con su visto bueno.
5. Actualizar la tabla de costos de `memory/project_v1_costs.md` cuando haya volumen medido: hoy cuenta WhatsApp como barato.

## Cambios a otros documentos por estas decisiones
- Documento 18 (fase 0) y 21 (corte 0 y corte 6): "Meta Cloud API en paralelo" pasa a "registrar el remitente en Twilio y las plantillas"; se añade la comparación de proveedores al corte 0.
- Documento 20: cada ficha de modelo de partida se lee como "proveedor de partida Anthropic, por comparar".

## C. LangGraph, LangChain y el SDK de Anthropic (26-sep-2026)
**Qué usa cada cosa hoy.** El bot actual llama al SDK de Anthropic directo (`import anthropic` en `crm/consulta.py`, `crm/turno.py`, `crm/whatsapp_flow.py` y `crm/extraction.py`). El spike del rediseño
(`spike/langgraph-solicitud-7`) usó LangGraph para el grafo y el SDK de Anthropic para el modelo; no usó LangChain.

**Qué está decidido.** LangGraph, la biblioteca, para el grafo: estado, nodos, aristas, pausas y puntos de guardado (documento 05, sección 8). LangChain quedó como "piezas opcionales donde ahorren trabajo". Las dos cosas se pueden combinar: LangGraph no exige LangChain.

**Qué hay que decidir: cómo se llama al modelo dentro de cada nodo.**
| Opción | A favor | En contra |
|---|---|---|
| SDK de Anthropic directo, detrás de la interfaz mínima del punto A.4 | Acceso completo a lo propio del proveedor; la grabadora de `evals/crm/` ya envuelve el cliente del SDK, y de ahí sale el ahorro en pruebas | Un adaptador propio por cada proveedor que se compare |
| Modelos de LangChain (`ChatAnthropic` y equivalentes) | Un mismo formato para varios proveedores; modelos de mentira listos para pruebas | Otra capa entre nosotros y la API; la grabadora habría que reescribirla |
Según la página oficial de `ChatAnthropic` (docs.langchain.com), soporta salida estricta con herramientas, `tool_choice` forzado, `cache_control`, PDF e imágenes como bloques, y el conteo de tokens con lecturas de caché.
**La misma página no dice si se puede pasar un cliente propio**, y de eso depende que la grabadora de pruebas siga funcionando; tampoco documenta `init_chat_model`. Es un punto por verificar, no un impedimento.

**Propuesta (criterio mío, revertible):** el SDK de Anthropic directo dentro de los nodos, con la interfaz mínima del punto A.4, y LangChain solo si la comparación de proveedores del corte 0 muestra que sus adaptadores ahorran trabajo de verdad
(para OpenAI y Google). Se reevalúa con datos y no por costumbre. Si Edgar quiere LangChain en la capa de modelos por otra razón (por ejemplo LangSmith más adelante), es un cambio acotado a esa interfaz.

**Mejores prácticas consultadas (26-sep-2026):**
- **Anthropic, oficial ("Building effective agents"):** los marcos "a menudo crean capas extra de abstracción que pueden ocultar los prompts y las respuestas, y hacen más difícil depurar"; recomienda empezar llamando a la API directamente,
  porque muchos patrones caben en pocas líneas, y, si se usa un marco, entender el código de abajo. Respalda el SDK directo dentro de los nodos.
- **LangChain, oficial (visión general de LangGraph):** "no necesitas LangChain para usar LangGraph". LangGraph es el entorno de ejecución de la orquestación (ejecución durable, pausas, persistencia) y LangChain es el marco de agentes
  con abstracciones e integraciones de modelos, herramientas y bucles. Son capas independientes; lo que LangChain añade en los modelos es portabilidad entre proveedores, no algo que LangGraph necesite.
- **LangSmith, oficial:** funciona también con el SDK de Anthropic directo (envoltorio `wrap_anthropic` y el decorador `@traceable`). Si algún día se usa LangSmith no obliga a los modelos de LangChain. No lo usamos hoy (documento 18).
Conclusión: la propuesta de arriba coincide con lo que recomiendan las dos partes; no hay un incentivo oficial para meter LangChain en la capa de modelos. Sigue por verificar solo la comparación de proveedores del corte 0.
