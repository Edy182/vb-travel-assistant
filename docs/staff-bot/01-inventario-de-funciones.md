# Staff bot: inventario de funciones

Paso 1 del rediseño. Solo lista lo que existe hoy en `master`; no propone nada todavía.
La columna **Tipo** usa: `M` llama al modelo, `D` lógica determinista, `IO` red o disco,
`P` lee o escribe Postgres, `R` arma texto para el usuario. **Rol probable** es una
hipótesis para el paso 2 (taxonomía), no una decisión.

## 1. Entrada y salida (app.py)

| Función | Qué hace | Tipo | Rol probable |
|---|---|---|---|
| `whatsapp_webhook` | Recibe el POST de Twilio y lo despacha | IO | entrada |
| `_process_whatsapp_message` | Resuelve tenant y vendedor por número | D P | entrada |
| `_procesar_mensaje_vendedor` | Abre la traza y el contexto de gasto | D | envoltura |
| `_atender_mensaje_vendedor` | Bienvenida, botones, descarga de media, cola, espera, despacha a `manejar_lote` o `manejar_mensaje` | D IO P | nodo grande, hay que partirlo |
| `_responder_vendedor` | Guarda la memoria de conversación, manda botones o texto | D IO P | salida |
| `send_whatsapp_message` | Envía texto o media por Twilio | IO | salida |
| `marcar_bienvenida` (db) | Marca que ya se saludó a esa persona | P | estado |

## 2. Enrutado y turno (crm/whatsapp_flow.py, crm/turno.py)

| Función | Qué hace | Tipo | Modelo |
|---|---|---|---|
| `manejar_lote` | Une la ráfaga; si hay archivo decide adjuntar o extraer | D M | Haiku, Sonnet |
| `manejar_mensaje` | Punto de reanudación: lee el pendiente y despacha por `origen`, botón o texto | D M | (delega) |
| `_pendiente_vigente` | Devuelve el pendiente del vendedor o lo descarta si caducó | D P | |
| `_enrutar` | Sin pendiente, decide: registrar, abrir liga, consultar ventas o responder | M | Sonnet |
| `_clasificar` | Confirmar, corregir, descartar u otro. Hoy solo se usa para "es otra" | M | Haiku |
| `turno.resolver` | Con una venta a revisar: corregir, registrar, adjuntar, descartar o hablar | M | Opus |
| `_clasificar_archivo_caption` | ¿El archivo es de una venta existente? Lee texto y nombre del archivo | M | Haiku |
| `bienvenida` | Primer mensaje de cada persona | M | Sonnet |
| `manejar_archivo` | Subida por navegador (`/subir/<token>`): crea venta desde un archivo | D M | (delega) |

## 3. Herramientas que el modelo puede llamar

| Herramienta | Quién la ofrece | Efecto |
|---|---|---|
| `corregir` | `turno.resolver` | Cambia campos de la propuesta |
| `registrar` | `turno.resolver` | Pide confirmar la venta (pasa por las rejas) |
| `adjuntar` | `turno.resolver` | Pega el archivo a una venta existente |
| `descartar` | `turno.resolver` | Tira la propuesta |
| `es_de_venta_existente` | `_clasificar_archivo_caption` | Devuelve cliente y tipo de documento |
| `buscar_ventas` | `consulta.atender` | Lee ventas |
| `editar_venta` | `consulta.atender` | Cambia campos de una venta registrada |
| `cancelar_venta` | `consulta.atender` | Cancela con motivo obligatorio |
| `registrar_abono` | `consulta.atender` | Registra un pago |
| `leer_documentos` | `consulta.atender` | Devuelve el texto de los documentos de una venta |
| `enviar_documento` | `consulta.atender` | Devuelve una liga firmada para que Twilio adjunte el archivo |

`consulta.atender` corre un ciclo de herramientas con Opus; `_ejecutar` despacha cada una y
`_resumen_venta` da forma al resultado.

## 4. Extracción de una venta nueva (crm/extraction.py, whatsapp_flow.py)

| Función | Qué hace | Tipo | Modelo |
|---|---|---|---|
| `extraer_venta` | Texto, PDF o imagen a `VentaExtraida` estructurada | M | Sonnet |
| `_cache_leer`, `_cache_guardar`, `_clave_cache` | Caché de extracciones por contenido | D P | |
| `_extraer_de_liga` | Abre una liga y extrae de su texto | IO M | Sonnet |
| `_sumar_liga`, `_sumar_archivo` | Suma material a una propuesta abierta y vuelve a extraer | D M | Sonnet |
| `_empezar_con_archivo` | Descarta la propuesta y empieza otra con el archivo nuevo | D M | Sonnet |
| `_fuentes_de` | Junta texto y PDFs que alimentaron una propuesta | D P | |
| `_no_aporto_nada`, `_liga_no_dio_nada`, `_falta_lo_minimo` | Detectan extracciones vacías | D | |
| `VentaExtraida` | Esquema de la venta (los campos que el modelo llena) | esquema | estado |
| `campos_de_venta` (vocabulario) | Deriva de ese esquema los campos que se pueden corregir | D | esquema |

## 5. Rejas antes de registrar (whatsapp_flow.py, db.py)

| Función | Qué hace |
|---|---|
| `_falta_lo_importante`, `_pregunta_faltantes`, `_solo_nombre_de_pila` | Titular con apellido, precio, comisión, fecha límite |
| `venta_duplicada`, `_aviso_repetida`, `marcar_duplicado_avisado` | Misma venta ya registrada |
| `marcar_precio_preguntado`, `marcar_limite_preguntado` | Banderas de lo que ya se preguntó |
| `confirmar_extraccion` | Crea cliente, venta y documentos (con su texto) en una transacción |
| `guardar_borrador`, `descartar_extraccion` | Actualiza o tira la propuesta |

## 6. Documentos

| Función | Qué hace | Tipo |
|---|---|---|
| `_adjuntar_a_venta` | Adjunta cuando hay una propuesta abierta (herramienta `adjuntar`) | D P |
| `_adjuntar_archivo_suelto` | Adjunta un archivo solo; si no sabe de cuál, crea el checkpoint `archivo_sin_dueno` | D P |
| `_resolver_archivo_sin_dueno` | Usa la respuesta corta como búsqueda, sin modelo | D P |
| `_adjuntar_liga` | Guarda una liga y el texto de su página | IO P |
| `_buscar_venta_para_adjuntar`, `_guardar_archivos_en_venta` | Búsqueda y guardado compartidos | D P |
| `_texto_del_archivo`, `_textos_de_archivos` | Texto de un archivo (PDF por modelo; .txt y .zip sin modelo) | D M |
| `_transcribir_pdf` | Transcribe un PDF con el modelo | M (Sonnet) |
| `guardar_documento`, `eliminar_documento`, `get_documento`, `listar_documentos`, `texto_de_documentos` | Tabla `documentos` | P |
| `crear_token`, `leer_token`, `liga_de_descarga` (descarga.py) | Ligas firmadas de 7 días | D |
| `almacen.guardar`, `leer`, `borrar`, `ruta_absoluta` | Disco del volumen de Railway | IO |
| `descargar_documento_firmado`, `crm_descargar_documento`, `crm_eliminar_documento`, `crm_documentos` | Rutas HTTP de documentos | IO P |

## 7. Media y ligas

`media.py`: `es_pdf`, `es_imagen`, `tipo_de_imagen`, `es_audio`, `_descargar` (Twilio, con reintentos),
`texto_desde_bytes`, `_texto_de_zip`, `_decodificar`. `navegador.py`: `leer_pagina`, `_es_publica`.
`whatsapp_flow.py`: `trae_liga`, `_pide_liga`, `_respuesta_liga`, `_primera_liga`.
`subida.py`: `crear_token`, `leer_token`, `liga_de_subida`, `pagina`.

## 8. Memoria y estado

| Qué | Dónde | Función |
|---|---|---|
| Últimas dos frases de la conversación | `vendedores.ultima_conversacion` | `recordar_conversacion` |
| Propuesta o archivo en espera (el checkpoint) | tabla `extracciones` | `crear_extraccion`, `listar_extracciones`, `get_extraccion`, `agregar_archivo_a_extraccion`, `marcar_archivo_decidido` |
| Ráfaga de mensajes en cola | tabla `mensajes_entrantes` | `encolar_mensaje`, `reclamar_lote`, `limpiar_mensajes_viejos` |
| Saludo ya dado | `vendedores` | `marcar_bienvenida` |
| Historial de una venta | tabla de historial | `historial_venta` |

## 9. Consultas y cambios sobre ventas (db.py)

`buscar_ventas`, `puede_editar`, `editar_venta`, `editar_cliente`, `cancelar_venta`, `registrar_pago`,
`saldo_de_venta`, `pagos_de_venta`, `proximos`, `_upsert_cliente`, `motivos_numerados`, `motivo_por_numero`.

## 10. Presentación

`resumen`, `_pedir_confirmacion`, `_fecha`, `_rango`, `_linea`, `Respuesta` (texto, plantilla de botones,
variable, adjunto), `botones.enviar`, `botones.content_sid`, `INSTRUCCIONES_TONO`, `CAPACIDADES`.

## 11. Observabilidad y costo

`traza.abrir`, `traza.paso`, `registrar_paso`, `leer_traza`; `gasto.anotar`, `costo`, `huella`,
`poner_tope`, `registrar_gasto`, `resumen_gasto`.

## 12. Pruebas que ya existen

`evals/crm/conversacion.py` con grabadora tipo VCR (`grabadora.py`), `sin_nombres_rotos.py`,
`sin_puntos_ciegos.py`, `run.py` (extracción), casos en `casos_conversacion.json`.

## 13. Posible código muerto (sin llamadas encontradas)

- `extraction.aplicar_correccion`: la reemplazó `turno.resolver`.
- `media.texto_desde_media`: solo se menciona en un docstring.
- `_clasificar` sigue vivo pero con un solo uso (decidir "es otra").
- Rutas `crm_extraer`, `crm_listar_extracciones`, `crm_confirmar`, `crm_descartar`: el frontend nuevo no las llama; hay que confirmar antes de borrar.

## 14. Cifras

Tres modelos en el camino (Haiku, Sonnet, Opus), once herramientas,
un solo tipo de checkpoint (`extracciones`) con tres usos.
