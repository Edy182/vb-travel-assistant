# Índice: rediseño del staff bot (LangGraph)

Empezar por `00-constitucion.md`. Todo lo demás es la especificación, de arriba hacia abajo: qué hace el bot, la
taxonomía, el grafo, cada subgrafo y pieza compartida, el modelo de datos, los contratos y el plan de trabajo.

| # | Documento | Qué contiene |
|---|---|---|
| 00 | `00-constitucion.md` | Reglas no negociables y cómo se trabaja para no desviarse sin avisar |
| 01 | `01-inventario-de-funciones.md` | Qué hace hoy el bot en producción, función por función |
| 02 | `02-lo-que-hace-el-bot.md` | Las 14 solicitudes del bot nuevo, con sus reglas confirmadas |
| 03 | `03-registrar-una-cotizacion.md`, `03-registrar-una-venta.md` | Detalle de las solicitudes 1 y 2, obligatorios por tipo |
| 04 | `04-taxonomia.md` | Objetos, acciones, herramientas, memoria y los 9 guardrails transversales |
| 05 | `05-grafo.md` | Hilo, estado, verificación contra LangGraph, decisiones de framework, pasos del grafo, prueba con Postgres |
| 06 | `06-subgrafo-registrar-convertir.md` | Solicitudes 1, 2, 3: registrar cotización/venta y convertir |
| 07 | `07-subgrafo-consultar.md` | Solicitudes 4, 12: consultar y preguntas generales |
| 08 | `08-subgrafo-cambiar-cancelar.md` | Solicitudes 5, 6: cambiar un dato y cancelar |
| 09 | `09-subgrafo-documentos.md` | Solicitudes 7, 8: guardar y pedir un archivo |
| 10 | `10-subgrafo-pagos.md` | Solicitud 9: apuntar y corregir un pago |
| 11 | `11-subgrafo-recordatorios.md` | Solicitud 10: poner, ver, cambiar y quitar recordatorios |
| 12 | `12-subgrafo-proveedores.md` | Solicitud 11: directorio de proveedores |
| 13 | `13-pieza-entender.md` | El enrutador: atajos, clasificación, compuerta |
| 14 | `14-pieza-confirmar.md` | Confirmar antes de escribir: la pausa compartida |
| 15 | `15-pieza-pedir-dato.md` | Pedir un dato que falta: la pausa compartida |
| 16 | `16-pieza-responder.md` | Armar la respuesta y la bandeja de salida |
| 17 | `17-pieza-avisar.md` | El reloj: avisos automáticos y seguimiento |
| 18 | `18-plan-de-desarrollo.md` | Fases, pirámide de pruebas, gasto mínimo, latencia, SDD, API de Anthropic |
| 19 | `19-modelo-de-datos.md` | Esquema de base de datos completo, verificado contra LangGraph y PostgreSQL |
| 20 | `20-contratos.md` | Vocabulario, esquema del estado, fichas de los 13 nodos de modelo, plantillas |
| 21 | `21-plan-por-cortes.md` | Los 9 cortes de desarrollo, con sus reglas, tareas y "terminado" |
| 22 | `22-proveedor-de-ia-y-canal.md` | Anthropic vs. otros proveedores; Twilio vs. Meta directo; SDK vs. LangChain |
| 23 | `23-observabilidad-langsmith.md` | Cuándo integrar LangSmith, con umbral numérico |
| 24 | `24-contenido-no-confiable.md` | Guardrail 9: contenido de terceros como dato, no como instrucción |
| 25 | `25-recepcion-rafaga.md` | Recepción: idempotencia por sid, ráfaga con ventana de cola (sin Redis), cola de fallidos |
| 26 | `26-durabilidad-postgres.md` | Checkpointer de LangGraph: modo de durabilidad, `LANGGRAPH_STRICT_MSGPACK` (CVE real), `search_path`, poda |
| 27 | `27-bandeja-de-salida.md` | Envío: reclamo con SKIP LOCKED, orden por conversación, retroceso en reintentos, adaptador de Twilio |
| 28 | `28-limites-de-twilio.md` | Límites reales de botones/lista de Twilio, corrección de un error en `contratos.py`, cómo llega un botón al webhook |
| 29 | `29-interfaz-de-modelo.md` | Adaptador por proveedor (Anthropic/OpenAI/Google), verificado con llamadas reales; comparación de 3 proveedores bloqueada hasta corte 1 |
| 30 | `30-gasto-llm.md` | Traza por llamada, topes diario/mensual por franquicia, errores de tope de Anthropic identificados |
| 31 | `31-langsmith-apagado.md` | Clientes envueltos con LangSmith siempre, `LANGSMITH_TRACING` decide; bug real de compatibilidad encontrado y parchado |
| 32 | `32-conteo-de-mensajes.md` | Cuenta mensajes entrantes/salientes y el cargo de Twilio por franquicia, junto con `gasto_llm` |

`staff_bot_v2/` tiene el código del corte 0: `contratos.py`, `esquema.py`, `recepcion.py`, `envio.py`,
`modelo.py`, `gasto.py`, `costo_mensajes.py`, `dev.py` (bases de pruebas locales) y sus pruebas en
`staff_bot_v2/tests/`.
`diagramas/` tiene el HTML fuente de cada artefacto publicado, con su URL en `diagramas/README.md`.
`evals/staff_v2/` tiene el conjunto de evaluación del enrutador y la tabla regla-caso (`reglas.json`), con dos
validadores gratuitos: `validar_casos.py` y `validar_reglas.py`.

## Estado (28-sep-2026)
Diseño completo. Las 10 tareas de plomería del corte 0 (documento 21) tienen código y pruebas: esquema de base
de datos, contratos, recepción, durabilidad con Postgres (primer uso real de `langgraph` en el repo), bandeja de
salida, límites de Twilio, interfaz de modelo con los 3 proveedores, gasto por franquicia, LangSmith apagado y
conteo de mensajes. **Falta escribir los casos de conversación de las reglas `TRA-01` a `TRA-08`** para que el
corte 0 cumpla su "Terminado" completo (documento 21) — la plomería no es lo mismo que las reglas con caso.
Pendiente de Edgar: workspace de desarrollo en la consola de Anthropic (ya con saldo cargado en OpenAI/Gemini
para pruebas de comparación futuras), remitente de WhatsApp en Twilio con las seis plantillas.
