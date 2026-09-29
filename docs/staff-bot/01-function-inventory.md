# Staff bot: function inventory

Step 1 of the redesign. It only lists what exists today on `master`; it proposes nothing yet.
The **Type** column uses: `M` calls the model, `D` deterministic logic, `IO` network or disk,
`P` reads or writes Postgres, `R` builds text for the user. **Likely role** is a
hypothesis for step 2 (taxonomy), not a decision.

Function, table and file names in this document are the **old bot's real identifiers** (in Spanish, as they exist in
the code) -- they're kept as they are on purpose, since they name real existing code.

## 1. Input and output (app.py)

| Function | What it does | Type | Likely role |
|---|---|---|---|
| `whatsapp_webhook` | Receives Twilio's POST and dispatches it | IO | input |
| `_process_whatsapp_message` | Resolves tenant and salesperson by number | D P | input |
| `_procesar_mensaje_vendedor` | Opens the trace and the spend context | D | wrapper |
| `_atender_mensaje_vendedor` | Welcome, buttons, media download, queue, wait, dispatches to `manejar_lote` or `manejar_mensaje` | D IO P | big node, has to be split |
| `_responder_vendedor` | Saves the conversation memory, sends buttons or text | D IO P | output |
| `send_whatsapp_message` | Sends text or media via Twilio | IO | output |
| `marcar_bienvenida` (db) | Marks that this person has already been greeted | P | state |

## 2. Routing and turn (crm/whatsapp_flow.py, crm/turno.py)

| Function | What it does | Type | Model |
|---|---|---|---|
| `manejar_lote` | Joins the burst; if there's a file, decides whether to attach or extract | D M | Haiku, Sonnet |
| `manejar_mensaje` | Resume point: reads the pending item and dispatches by `origen`, button or text | D M | (delegates) |
| `_pendiente_vigente` | Returns the salesperson's pending item or discards it if it expired | D P | |
| `_enrutar` | With no pending item, decides: register, open link, query sales or reply | M | Sonnet |
| `_clasificar` | Confirm, correct, discard or other. Today only used for "it's another one" | M | Haiku |
| `turno.resolver` | With a sale under review: correct, register, attach, discard or talk | M | Opus |
| `_clasificar_archivo_caption` | Is the file from an existing sale? Reads the file's text and name | M | Haiku |
| `bienvenida` | First message to each person | M | Sonnet |
| `manejar_archivo` | Upload from the browser (`/subir/<token>`): creates a sale from a file | D M | (delegates) |

## 3. Tools the model can call

| Tool | Who offers it | Effect |
|---|---|---|
| `corregir` | `turno.resolver` | Changes the proposal's fields |
| `registrar` | `turno.resolver` | Asks to confirm the sale (goes through the gates) |
| `adjuntar` | `turno.resolver` | Attaches the file to an existing sale |
| `descartar` | `turno.resolver` | Throws away the proposal |
| `es_de_venta_existente` | `_clasificar_archivo_caption` | Returns client and document type |
| `buscar_ventas` | `consulta.atender` | Reads sales |
| `editar_venta` | `consulta.atender` | Changes fields of a registered sale |
| `cancelar_venta` | `consulta.atender` | Cancels with a mandatory reason |
| `registrar_abono` | `consulta.atender` | Records a payment |
| `leer_documentos` | `consulta.atender` | Returns the text of a sale's documents |
| `enviar_documento` | `consulta.atender` | Returns a signed link so Twilio attaches the file |

`consulta.atender` runs a tool loop with Opus; `_ejecutar` dispatches each one and
`_resumen_venta` shapes the result.

## 4. Extracting a new sale (crm/extraction.py, whatsapp_flow.py)

| Function | What it does | Type | Model |
|---|---|---|---|
| `extraer_venta` | Text, PDF or image to a structured `VentaExtraida` | M | Sonnet |
| `_cache_leer`, `_cache_guardar`, `_clave_cache` | Extraction cache by content | D P | |
| `_extraer_de_liga` | Opens a link and extracts from its text | IO M | Sonnet |
| `_sumar_liga`, `_sumar_archivo` | Adds material to an open proposal and re-extracts | D M | Sonnet |
| `_empezar_con_archivo` | Discards the proposal and starts another with the new file | D M | Sonnet |
| `_fuentes_de` | Gathers the text and PDFs that fed a proposal | D P | |
| `_no_aporto_nada`, `_liga_no_dio_nada`, `_falta_lo_minimo` | Detect empty extractions | D | |
| `VentaExtraida` | The sale's schema (the fields the model fills in) | schema | state |
| `campos_de_venta` (vocabulario) | Derives from that schema the fields that can be corrected | D | schema |

## 5. Gates before registering (whatsapp_flow.py, db.py)

| Function | What it does |
|---|---|
| `_falta_lo_importante`, `_pregunta_faltantes`, `_solo_nombre_de_pila` | Primary passenger with last name, price, commission, due date |
| `venta_duplicada`, `_aviso_repetida`, `marcar_duplicado_avisado` | Same sale already registered |
| `marcar_precio_preguntado`, `marcar_limite_preguntado` | Flags for what's already been asked |
| `confirmar_extraccion` | Creates client, sale and documents (with their text) in one transaction |
| `guardar_borrador`, `descartar_extraccion` | Updates or throws away the proposal |

## 6. Documents

| Function | What it does | Type |
|---|---|---|
| `_adjuntar_a_venta` | Attaches when there's an open proposal (the `adjuntar` tool) | D P |
| `_adjuntar_archivo_suelto` | Attaches a lone file; if it doesn't know which sale, creates the `archivo_sin_dueno` checkpoint | D P |
| `_resolver_archivo_sin_dueno` | Uses the short reply as a search, without a model | D P |
| `_adjuntar_liga` | Saves a link and its page's text | IO P |
| `_buscar_venta_para_adjuntar`, `_guardar_archivos_en_venta` | Shared search and saving | D P |
| `_texto_del_archivo`, `_textos_de_archivos` | A file's text (PDF via model; .txt and .zip without one) | D M |
| `_transcribir_pdf` | Transcribes a PDF with the model | M (Sonnet) |
| `guardar_documento`, `eliminar_documento`, `get_documento`, `listar_documentos`, `texto_de_documentos` | `documentos` table | P |
| `crear_token`, `leer_token`, `liga_de_descarga` (descarga.py) | 7-day signed links | D |
| `almacen.guardar`, `leer`, `borrar`, `ruta_absoluta` | Railway volume's disk | IO |
| `descargar_documento_firmado`, `crm_descargar_documento`, `crm_eliminar_documento`, `crm_documentos` | Document HTTP routes | IO P |

## 7. Media and links

`media.py`: `es_pdf`, `es_imagen`, `tipo_de_imagen`, `es_audio`, `_descargar` (Twilio, with retries),
`texto_desde_bytes`, `_texto_de_zip`, `_decodificar`. `navegador.py`: `leer_pagina`, `_es_publica`.
`whatsapp_flow.py`: `trae_liga`, `_pide_liga`, `_respuesta_liga`, `_primera_liga`.
`subida.py`: `crear_token`, `leer_token`, `liga_de_subida`, `pagina`.

## 8. Memory and state

| What | Where | Function |
|---|---|---|
| The conversation's last two lines | `vendedores.ultima_conversacion` | `recordar_conversacion` |
| Proposal or file waiting (the checkpoint) | `extracciones` table | `crear_extraccion`, `listar_extracciones`, `get_extraccion`, `agregar_archivo_a_extraccion`, `marcar_archivo_decidido` |
| Burst of queued messages | `mensajes_entrantes` table | `encolar_mensaje`, `reclamar_lote`, `limpiar_mensajes_viejos` |
| Greeting already given | `vendedores` | `marcar_bienvenida` |
| A sale's history | history table | `historial_venta` |

## 9. Queries and changes on sales (db.py)

`buscar_ventas`, `puede_editar`, `editar_venta`, `editar_cliente`, `cancelar_venta`, `registrar_pago`,
`saldo_de_venta`, `pagos_de_venta`, `proximos`, `_upsert_cliente`, `motivos_numerados`, `motivo_por_numero`.

## 10. Presentation

`resumen`, `_pedir_confirmacion`, `_fecha`, `_rango`, `_linea`, `Respuesta` (text, button template,
variable, attachment), `botones.enviar`, `botones.content_sid`, `INSTRUCCIONES_TONO`, `CAPACIDADES`.

## 11. Observability and cost

`traza.abrir`, `traza.paso`, `registrar_paso`, `leer_traza`; `gasto.anotar`, `costo`, `huella`,
`poner_tope`, `registrar_gasto`, `resumen_gasto`.

## 12. Tests that already exist

`evals/crm/conversacion.py` with a VCR-style recorder (`grabadora.py`), `sin_nombres_rotos.py`,
`sin_puntos_ciegos.py`, `run.py` (extraction), cases in `casos_conversacion.json`.

## 13. Possibly dead code (no calls found)

- `extraction.aplicar_correccion`: replaced by `turno.resolver`.
- `media.texto_desde_media`: only mentioned in a docstring.
- `_clasificar` is still alive but with a single use (deciding "it's another one").
- Routes `crm_extraer`, `crm_listar_extracciones`, `crm_confirmar`, `crm_descartar`: the new frontend doesn't call them; needs confirming before deleting.

## 14. Figures

Three models in the path (Haiku, Sonnet, Opus), eleven tools,
a single kind of checkpoint (`extracciones`) with three uses.
