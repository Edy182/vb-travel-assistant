# Contratos del staff bot v2 (borrador, 26-sep-2026)

Qué recibe y qué devuelve cada pieza, escrito antes del código. Es la parte "contratos" de la especificación anclada (documento 18, fase 0):
el esquema del estado, la forma de los mensajes, la ficha de cada nodo de modelo, las herramientas de solo lectura, las plantillas de mensaje y los errores.
Las decisiones marcadas como propuesta las resolvió Claude por delegación de Edgar; se pueden revertir. Lo que no se pudo resolver lleva `[NEEDS CLARIFICATION]`.

**Regla de este documento: una sola fuente para cada vocabulario.** El código anterior declaraba los mismos campos tres veces (extracción, turno y consulta) y cada copia se desincronizó
(`crm/vocabulario.py` lo cuenta: el bot ofreció estatus que no existían). Aquí cada lista cerrada se define una vez, en la sección 0, y todo lo demás la cita. Al programar, esa
sección se vuelve un solo módulo (`staff_bot_v2/contratos.py`) y de él se derivan los esquemas de las herramientas del modelo.

## 0. Vocabulario compartido
| Nombre | Valores |
|---|---|
| `Solicitud` | Enteros 1 a 12 (documento 02). Las 13 y 14 no las manda el usuario: son la pregunta y el aviso |
| `Grupo` | `registrar_convertir`, `consultar`, `cambiar_cancelar`, `documentos`, `pagos`, `recordatorios`, `proveedores`, más `no_claro` y `fuera_de_alcance` |
| `TipoOperacion` / `EstadoOperacion` | `cotizacion` o `venta` / `vigente`, `cancelada` o `perdida` (`perdida` solo en cotizaciones y `cancelada` solo en ventas) |
| `TipoDocumento` | `itinerario`, `cotizacion`, `voucher`, `comprobante_pago`, `identificacion`, `pasaporte`, `otro` |
| `MotivoCierre` | `Desistió`, `Sin respuesta`, `Sin disponibilidad`, `Falta de pago`, `Mejor precio afuera`, `Pospuesto`, `Error de captura`, `Otro` (la lista y sus razones vienen de `crm/vocabulario.py`) |
| `RespondePendiente` | `si`, `no`, `dudoso`, `no_aplica` |
| `OrigenCanal` | `texto` o `audio` |
| `Rol` | `dueno` o `vendedor` |
| `Moneda` | Código de tres letras; por defecto `MXN`; `USD` admitido. `[NEEDS CLARIFICATION]` qué otras monedas admite una operación |
| Dinero | Decimal con dos cifras, guardado como `NUMERIC(12,2)`; en los contratos viaja como texto decimal (`"2500.00"`), nunca como número flotante |
| Fecha / instante | Fecha `YYYY-MM-DD`; instante en UTC (ISO 8601). La hora de pared local va aparte con su zona (documento 19) |
| Teléfono | Formato internacional E.164, con México como región por defecto |
| Identificadores de botón | `c:<propuesta_id>:ok|fix|no`, `aviso:<aviso_id>:hecho|posponer|registrar_pago|cancelar_venta|entendido|retomar|descartar|sigue_interesado|acepto|se_cayo`, `p:<pregunta_id>:<indice>` (opción de una pregunta), `l:<pregunta_id>:<indice>` (fila de una lista). Máximo 256 caracteres |

## 1. Estado del grafo
Un estado por conversación (`thread_id = tenant_id:vendedor_id`). Los borradores, las preguntas, los avisos, las propuestas y las bandejas viven en tablas (documento 19), no aquí. Regla oficial de la documentación
de LangGraph: el estado guarda datos crudos y no texto ya formateado.

| Campo | Contenido | Lo escribe | ¿Se guarda entre turnos? |
|---|---|---|---|
| `entrada` | `sid`, `texto`, `boton` (`id`, `titulo`) o nulo, `archivos` (lista de `nombre`, `mime`, `tamano_bytes`, `documento_id`), `origen_canal`, `stt_confianza`, `recibido_en` | Recepción, fuera del grafo | No |
| `usuario` | `tenant_id`, `vendedor_id`, `nombre`, `rol`, `zona_horaria` | `leer_contexto`, de la sesión | Sí |
| `pregunta_pendiente` | `id`, `tipo`, `borrador_id`, `operacion_id`, `datos_faltantes`, `opciones` | `pedir_dato` | Sí |
| `operacion_activa` | `operacion_id` o `borrador_id` con el que se habla | Subgrafos | Sí |
| `solicitudes` | Lista de hasta dos `Solicitud`; `no_claro` o `fuera_de_alcance` van solas | `clasificar_solicitud` | No |
| `cola_solicitudes` | Solicitudes que esperan su turno, con su texto | `guardar_cola` | Sí |
| `referencia_operacion` | Texto con que la persona nombró la operación, tal como lo dijo | `clasificar_solicitud` | No |
| `responde_a_pendiente` | `RespondePendiente` | `clasificar_solicitud` | No |
| `trabajo` | `borrador_id`, `propuesta_id`, `version_leida`, `iteraciones` (consultar) | Subgrafos | No |
| `resultado` | Un objeto con `tipo` y datos crudos (sección 2.3) | Subgrafos | No |
| `salida` | Lista de mensajes de salida (sección 2.2) | `armar_mensaje` | No |
| `control` | `traza_id`, `errores` (lista), `reintentos` | Todos | No |
Las últimas frases del bot no se guardan en el estado: `leer_contexto` las lee de `bandeja_salida` (documento 19).

## 2. Mensajes
### 2.1 Entrada
Ya viene con la ráfaga junta y el audio transcrito (documentos 05 y 06). Un botón llega con su identificador y nunca pasa por el modelo (documento 13, atajos).

### 2.2 Salida (límites oficiales de Meta, verificados en el documento 15 y 16)
| Tipo | Campos | Límites |
|---|---|---|
| `texto` | `cuerpo` | 4096 caracteres |
| `botones` | `cuerpo`, `botones` de `id` y `titulo` | Hasta 3 botones; título 20 caracteres; cuerpo 1024; `id` 256 |
| `lista` | `cuerpo`, `boton`, `filas` de `id`, `titulo`, `descripcion` | Hasta 10 filas; título de fila 24; descripción 72; `id` 200 |
| `adjunto` | `documento_id` o `url`, `nombre` | 16 MB por archivo (Twilio); uno por mensaje |
| `plantilla` | `nombre`, `variables` | Solo para mensajes que el bot inicia fuera de la ventana de 24 horas |
No verifiqué los límites de botones y listas en Twilio, donde el bot corre hoy.

### 2.3 Resultado (lo que un subgrafo entrega a `responder`)
Unión con etiqueta `tipo`: `registrada`, `convertida`, `cambiada`, `cancelada`, `pago_apuntado`, `pago_corregido`, `documento_guardado`, `documento_en_espera`, `documento_entregado`,
`consulta` (texto ya verificado), `respuesta_general` (texto), `recordatorio_creado`, `recordatorio_cambiado`, `recordatorios_listados`, `proveedor_guardado`, `proveedor_borrado`,
`no_encontrada`, `sin_permiso`, `no_disponible` (cuota o falla) y `no_se_hizo` (con `razon`). Cada uno lleva sus datos crudos; `responder` los convierte en texto (sección 5).

## 3. Los nodos de modelo (fichas)
Trece fichas: son los nodos de modelo de los documentos 06 a 13, con `transcribir_documento` una sola vez (aparece en los documentos 06 y 09) y el reconocimiento de voz fuera de la lista, porque no es un modelo de Claude.
**Forma común:** cada nodo llama a la API con una herramienta cuyo esquema es su salida y `tool_choice` forzado, con `strict: true` (documentación oficial de Anthropic, "Structured outputs" y "Strict tool use");
los campos de lista cerrada se declaran como `enum`. El código valida la salida después. Si falla la validación, un reintento con el error como contexto; si falla otra vez, el subgrafo pregunta
al usuario o responde `no_se_hizo`. **Ningún nodo decide permisos, franquicia ni identidad**: eso viene de `usuario`. El modelo y el proveedor de partida son una propuesta y se deciden con la evaluación (documentos 18 y 22; Anthropic es el proveedor de partida y se compara con otros dos):
Haiku 4.5 ($1/$5 por millón de tokens) para lo corto y cerrado, Sonnet 5 ($2/$10) para leer documentos y para el agente de consulta.

| # | Nodo | Modelo de partida | Ve | Nunca ve | Salida |
|---|---|---|---|---|---|
| 1 | `clasificar_solicitud` (entender, doc 13) | Haiku 4.5 | Texto, nombres y tipos de archivo (no su contenido), `origen_canal`, la pregunta pendiente, las últimas cuatro frases, un resumen de los borradores abiertos (cliente, destino, qué falta, máximo 5) y las últimas 5 operaciones (cliente, destino) | Contenido de archivos, datos de otras franquicias, dinero | `solicitudes` (hasta 2, de `Solicitud`, o `no_claro` o `fuera_de_alcance`), `referencia_operacion` (texto o nulo), `responde_a_pendiente` |
| 2 | `leer_material` (registrar, doc 06) | Sonnet 5 | Texto, PDF, imagen, chat, transcripción; fecha de hoy; nombres del directorio de proveedores | Nada de otras operaciones | `DatosOperacion`: cada campo como `{valor, duda, evidencia}`; campos: titular, teléfono, destino, ciudad de salida, fechas de salida y regreso, adultos, niños y edades, hotel, categoría, precio y su unidad (total o por persona), moneda, costo, comisión, proveedor, número de reserva, fecha del documento, `tipo_sugerido`; listas opcionales de pasajeros, vuelos y servicios |
| 3 | `completar_borrador` (doc 06) | Haiku 4.5 | La pregunta pendiente (datos que faltan y opciones), la respuesta, el borrador actual solo en los campos preguntados | Otros borradores | `actualizaciones` (campo y valor, solo de lo preguntado o corregido expresamente), `no_entendio` |
| 4 | `transcribir_documento` (docs 06 y 09) | Sonnet 5 | Un archivo | Nada más | `texto`, `legible`, `sensible` |
| 5 | `clasificar_archivo` (doc 09) | Haiku 4.5 | Mensaje, nombre del archivo, operaciones abiertas (cliente y destino, máximo 10) | El contenido del archivo | `tipo_documento` o nulo, `operacion_ref` o nulo, `es_de_operacion_existente`, `duda_tipo` |
| 6 | `interpretar_pedido` (doc 09) | Haiku 4.5 | Mensaje, operaciones (máximo 10) | Contenido de documentos | `operacion_ref`, `tipo_documento` o nulo |
| 7 | `agente_consulta` (doc 07) | Sonnet 5 | La pregunta, el contexto y las cuatro herramientas (sección 4) | Tablas y columnas fuera de las herramientas | Llamadas a herramientas o el texto de la respuesta |
| 8 | `responder_general` (doc 07) | Sonnet 5 | La pregunta | Datos de la franquicia; no tiene herramientas | `texto` (máximo 600 caracteres) |
| 9 | `interpretar_cambio` (doc 08) | Haiku 4.5 | Mensaje, los campos editables (lista fija) y los valores actuales de la operación | Otras operaciones | `cambios` (campo de la lista fija, `valor_nuevo`, `alcance`: operación o cliente) o `ambiguo` con su razón |
| 10 | `interpretar_motivo` (doc 08) | Haiku 4.5 | La respuesta (número o texto) y la lista de `MotivoCierre` | Todo lo demás | `motivo` (de la lista) o nulo, `detalle` (máximo 200 caracteres) |
| 11 | `interpretar_pago` (doc 10) | Haiku 4.5 | Mensaje, la moneda y el saldo de la operación, fecha de hoy | Otras operaciones | `monto`, `moneda`, `fecha`, `equivalente_en_moneda_de_la_operacion`; cada uno puede ser nulo |
| 12 | `interpretar_recordatorio` (doc 11) | Haiku 4.5 | Mensaje, fecha y día de la semana de hoy, la zona, operaciones (máximo 10) | Nada más | `accion` (crear, ver, cambiar, posponer, quitar), `texto`, `cuando_literal`, `cuando_propuesto`, `operacion_ref` |
| 13 | `interpretar_proveedor` (doc 12) | Haiku 4.5 | Mensaje | Otros proveedores | `accion` (agregar, cambiar, borrar), `proveedor_nombre`, `contactos` (nombre, teléfono, correo), `cambio` (campo y valor) |

### Validaciones en código, por nodo
1. **`clasificar_solicitud`:** máximo dos solicitudes; `no_claro` y `fuera_de_alcance` solas; si `responde_a_pendiente` es `si`, se ignoran las solicitudes.
2. **`leer_material`:** cada `evidencia` debe aparecer literalmente en el material; si no, el campo se anula (propuesta mía para frenar datos inventados: el bot anterior inventó una cifra que no estaba en la conversación). Fechas coherentes y comisión menor que el precio. Un precio por persona se marca como tal y no se copia como total.
3. **`completar_borrador`:** solo campos del esquema; un número sin unidad ante dos montos pendientes se pregunta ("2 mil" no dice si es precio o comisión).
4. **`interpretar_motivo`:** `Error de captura` solo si la persona lo dice con esas palabras.
5. **`interpretar_pago`:** monto mayor que cero; moneda de la lista; fecha no futura; un monto en otra moneda exige el equivalente.
6. **`interpretar_recordatorio`:** la fecha se calcula además con una biblioteca en la zona de México y se compara con `cuando_propuesto` (documento 11).
7. **`interpretar_proveedor`:** teléfono normalizado a E.164 y correo con forma válida; nunca se inventan.
8. **`agente_consulta`:** tope de 5 vueltas contadas por el código; cada monto y fecha de la respuesta debe estar en los resultados de las herramientas (`verificar_cifras`, propuesta del documento 07).

**Riesgo residual de privacidad `[NEEDS CLARIFICATION]`:** `transcribir_documento` manda el archivo entero al modelo. Como el tipo se decide sin ver el contenido (ficha 5), una identificación clasificada mal como `otro` se enviaría a la API antes de saberse sensible. Mitigaciones propuestas: la instrucción de responder solo `sensible` sin transcribir, y no transcribir nunca un archivo cuyo nombre o mensaje sugiera identificación. El envío no se evita por completo; hay que revisar los términos de tratamiento de datos de Anthropic y el aviso de privacidad antes de lanzar.

## 4. Herramientas del agente de consulta (solo lectura)
Rol de base de datos de solo lectura; cada una recibe `tenant_id` y `vendedor_id` de la sesión, nunca del modelo; máximo 5 filas por respuesta.
| Herramienta | Entrada | Salida |
|---|---|---|
| `buscar_operaciones` | `cliente`, `destino`, `tipo`, `estado`, `desde`, `hasta`, `folio`, `numero_reserva` (todos opcionales) | Filas de `folio`, `tipo`, `estado`, `cliente`, `destino`, fechas, `precio_venta`, `moneda`, `saldo`; `comision` solo de la propia persona o del dueño |
| `resumen_agregado` | `metrica` (comisiones, pagos_por_vencer, viajes_proximos, conversion, ventas_por_periodo), `desde`, `hasta` | Cifras con su periodo; la conversión cuenta la cotización aceptada como convertida |
| `leer_documento` | `documento_id` | `texto` guardado; nunca para `identificacion` ni `pasaporte` |
| `consultar_proveedor` | `proveedor` o `persona` | Proveedor y contactos, sin los marcados como borrados |

## 5. Plantillas de mensaje del bot
Texto en español de México; el formato de WhatsApp usa un solo asterisco para resaltar (`crm/vocabulario.py`). Montos con formato de pesos (`$2,500.00`) y fechas con día y mes, hechos por el código.
| Resultado | Texto de partida |
|---|---|
| `registrada` | Listo, registré la {tipo} de {cliente} a {destino} ({fechas}), folio {folio}. |
| `convertida` | Listo, la cotización de {cliente} a {destino} ya es una venta, folio {folio}. |
| `cambiada` | Hecho: en la venta de {cliente} a {destino}, {campo} pasó de {antes} a {despues}. |
| `cancelada` | Cancelé la venta de {cliente} a {destino}. Motivo: {motivo}. {abonos}. |
| `pago_apuntado` | Apunté el abono de {monto} a la venta de {cliente}. Faltan {saldo}. / Queda un saldo a favor de {saldo}. |
| `documento_guardado` | Guardé el {tipo} en la venta de {cliente} a {destino}. |
| `documento_en_espera` | Guardé {nombre_archivo} sin dueño. ¿De quién es? |
| `no_encontrada` | No encontré esa venta. Dime el nombre del cliente o el destino y la busco otra vez. |
| `sin_permiso` | Eso solo lo puede hacer {quien}. ¿Quieres que le avise? |
| `no_se_borra` | No borro operaciones para que quede el historial. Sí puedo cancelarla con un motivo. |
| `no_reactivar` | Reactivar una venta cancelada lo hace el dueño desde el panel. ¿Le aviso? |
| `saludo` | Hola, soy Voyage. Puedo registrar una venta, consultar una operación o apuntar un abono. ¿Qué necesitas? |
| `fuera_de_alcance` | Con eso no te puedo ayudar; me encargo de tus ventas y cotizaciones. |
| `no_claro` | No estoy seguro de lo que necesitas. ¿Es alguna de estas? |
| `no_disponible` | Algo falló de mi lado. Intenta de nuevo en un momento. |
Las preguntas (`pedir_dato`) y los resúmenes de confirmación salen de plantillas propias por tipo de dato y por acción (documentos 14 y 15).

### Plantillas de Meta (mensajes que inicia el bot, categoría utilidad)
Seis, una por tipo de aviso (documento 17). Meta las revisa hasta en 24 horas y puede reclasificarlas como marketing, lo que las encarece (documento 17). Deben leerse como información al vendedor, no como promoción.
| Nombre | Variables | Botones |
|---|---|---|
| `recordatorio` | `{{1}}` texto, `{{2}}` operación (opcional) | Hecho, Posponer |
| `pago_por_vencer` | cliente, destino, monto pendiente, fecha límite | Registrar pago, Entendido |
| `pago_vencido` | cliente, destino, días de retraso | Registrar pago, Cancelar venta, Entendido |
| `viaje_proximo` | cliente, destino, fecha de salida | Entendido |
| `seguimiento_cotizacion` | cliente, destino, días desde la cotización | Sigue interesado, Aceptó, Se cayó |
| `borrador_sin_respuesta` | cliente, qué falta | Retomar, Descartar |
`[NEEDS CLARIFICATION]` las reglas de Meta sobre saltos de línea y largo dentro de una variable (documento 17); si no se permiten, el resumen de varios avisos va en una línea con separadores.

## 6. Errores
| Tipo | Cómo se reconoce | Qué se hace |
|---|---|---|
| Pasajero (red, modelo, base de datos) | Excepción de conexión o de tiempo | Reintento con espera creciente, máximo 3, solo donde repetir es seguro |
| Salida del modelo inválida | Falla la validación de la sección 3 | Un reintento con el error; después, preguntar o `no_se_hizo` |
| Tope de gasto de Anthropic | 429 con código `enforced_spend_limit_reached` (sin `retry-after`) o 400 "specified API usage limits" | No se reintenta; `no_disponible`; alerta al dueño (documento 18) |
| Límite de velocidad | 429 con `retry-after` | Espera ese tiempo y reintenta una vez |
| Versión cambiada, propuesta vencida o ya ejecutada | `revalidar` (documento 14) | Mensaje específico; se vuelve a proponer |
| Inesperado | Cualquier otra excepción | Traza, cola de fallidos y mensaje breve; alerta al dueño si ocurre al escribir |

## 7. De dónde sale y qué falta
Oficial: salida estructurada y herramienta forzada con `strict` (Anthropic), límites de botones, listas y texto (Meta), estado y pausas (LangGraph). Del código: los motivos de cierre y la lección de una sola fuente (`crm/vocabulario.py`).
Criterio propio: el modelo de partida de cada nodo, la verificación literal de la evidencia, los límites de contexto (5 borradores, 5 operaciones, 10 en archivos), el texto de las plantillas y los identificadores de botón.
**No verificado:** el rendimiento de Haiku 4.5 en las fichas 1, 5, 6 y 9 a 13 (se mide con el conjunto de evaluación); los límites en Twilio; las reglas de variables de plantillas de Meta; los términos de datos de Anthropic.
Al programar, este documento se convierte en `staff_bot_v2/contratos.py` (modelos de Pydantic) y sus pruebas leen estas tablas; el documento y el módulo no se contradicen porque el módulo se deriva de aquí.
