# Subgrafo: registrar y convertir (borrador, 26-sep-2026)

Solicitudes 1 (registrar una cotización), 2 (registrar una venta) y 3 (convertir una cotización en
venta). Diagrama y tabla de nodos: artefacto "Subgrafo registrar y convertir". Edgar confirma.

## Nodos (18): el modelo decide solo en tres
- **Modelo:** `leer_material` (extrae datos de PDF, imagen, chat o texto), `completar_borrador`
  (interpreta la respuesta corta contra la pregunta pendiente), `transcribir_documentos` (después de
  registrar, en segundo plano, sin bloquear; nunca para identificación ni pasaporte).
- **Recuperación:** `preparar_material`, `buscar_o_crear_cliente`, `resolver_proveedor`, `buscar_cotizacion`.
- **Reglas en código:** `validar_extraccion`, `aplicar_reglas_del_tipo`, `revisar_duplicado`,
  `proponer_fecha`, `calcular_faltantes_de_venta`, `fuera_de_alcance`, y la decisión de qué solicitud es.
- **Acciones:** `guardar_borrador`, `escribir_operacion`, `programar_seguimiento`, `convertir_en_venta`,
  `apagar_seguimiento`.
- **Pausas:** `pedir_dato` (compartido) y `confirmar_antes_de_escribir` (pieza compartida).

## Decisiones (confirmadas por Edgar)
1. La transcripción de documentos ocurre **después** de registrar y sin bloquear; si falla, la venta ya
   está registrada y se reintenta aparte.
2. La salida del modelo se **valida antes de seguir**; si no cumple el esquema, un reintento con el error.
3. **Confianza por campo:** `leer_material` devuelve valor, duda y el fragmento del documento de donde lo
   sacó. Los datos dudosos se marcan en el resumen de confirmación ("lo leí con duda"). Apoyo: guías de
   extracción de documentos (repositorios y blogs, no documentación oficial).
4. **Validaciones cruzadas** en código dentro de `validar_extraccion`: regreso posterior a la salida,
   comisión menor que el precio, entre otras.

## Audio como canal de entrada (confirmado por Edgar)
- Verificado con la API de Anthropic (26-sep-2026): los modelos reportan `image_input` y `pdf_input`, **no
  audio**. Hace falta un servicio de voz a texto aparte.
- El audio no es una solicitud nueva: es un canal, como texto y archivos. Cualquiera de las 14 puede llegar
  dictada.
- Un paso **antes del grafo**, junto con juntar la ráfaga: se descarga el audio, se transcribe y el grafo
  recibe texto marcado con `origen: audio`.
- Buenas prácticas incorporadas: (1) umbral de confianza de la transcripción; si es baja, el bot pide
  repetir en vez de mandarla al modelo (70% es un ejemplo de una fuente; número por calibrar); (2) se le
  avisa al modelo que el texto viene de una transcripción, para que anticipe errores; (3) máximo de tres
  intentos y luego se pide que lo escriban; mensajes de error específicos, no "no te entendí".
- El resumen de confirmación repite nombres, montos y fechas entendidos.
- El audio **no se guarda** después de transcribirlo.
- Proveedor de voz a texto: por elegir con una prueba de 5 a 10 audios reales en español mexicano.
  Criterios: precisión, que devuelva confianza y que acepte Opus/OGG (formato de las notas de voz de
  WhatsApp, por verificar). Candidatos: OpenAI (Whisper, ~$0.006/min), Deepgram (~$0.0043/min por lote),
  ElevenLabs Scribe. Las fuentes no traen comparaciones en español mexicano.
- Privacidad: el proveedor de voz a texto se vuelve encargado de datos personales; va al aviso de
  privacidad y al contrato.
