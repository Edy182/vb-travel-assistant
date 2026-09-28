# Subgrafo: documentos (borrador, 26-sep-2026)

Solicitudes 7 (guardar un archivo en una venta o cotización) y 8 (pedir un archivo de vuelta). Diagrama y
tablas: artefacto "Subgrafo documentos". Pendiente de confirmación de Edgar en lo marcado como propuesta.

## Estructura
- **Guardar (7):** `validar_archivo` (lista permitida, firma real del archivo, máximo 16 MB), `abrir_liga`
  (si es liga), `calcular_huella`, `clasificar_archivo` (modelo), `buscar_operacion`, `revisar_duplicado`,
  `guardar_documento` y `transcribir_documento` (modelo, en segundo plano).
- **Pedir (8):** `interpretar_pedido` (modelo), `buscar_operacion`, `elegir_documento`, `verificar_permiso`,
  `preparar_entrega` y `registrar_entrega`.
- Tres nodos de modelo. El resto es código, lecturas o pausas. Guardar un documento no pide confirmación;
  entregarlo es de lectura, pero deja registro.

## Decisiones
1. **El modelo no ve el contenido al clasificar.** `clasificar_archivo` solo lee el mensaje y el nombre del
   archivo, porque el contenido podría ser una identificación o un pasaporte. Si el tipo es dudoso, se
   pregunta. WhatsApp rellena el mensaje con el nombre del archivo cuando no se escribe nada.
2. **Archivo sin dueño = documento pendiente en la base, sin operación.** El estado del grafo guarda solo la
   referencia. La respuesta corta ("Duarte") lo conecta sin reenviar.
3. **Entrega por liga firmada con caducidad** cuando el archivo pasa del límite de WhatsApp (16 MB por
   archivo, uno por mensaje). Nunca ligas permanentes.
4. **Validación de tipo por firma real, lista permitida y tamaño máximo.** Apoyo: guías generales de carga
   segura de archivos (no una fuente específica de bots).
5. **Identificación y pasaporte:** se guardan, no se transcriben, no se leen en consultas y solo los pide el
   dueño de esa operación o el dueño de la franquicia. Cada entrega queda registrada.
6. **`abrir_liga` solo se dispara para una liga que llega como el mensaje mismo del vendedor** (decisión del
   documento 24, contenido no confiable). Una liga que aparece dentro del texto de un chat exportado por un
   cliente no se abre sola: `leer_material` (documento 06) la guarda como texto plano dentro del material, y si
   hace falta consultarla el vendedor la reenvía él mismo como mensaje. Evita que el bot siga un enlace que
   nadie de la franquicia decidió abrir.

## Pendiente a propósito: antivirus
Escanear cada archivo con antivirus es lo que recomiendan las guías de carga segura. **No se implementa en
la primera versión.** Motivo: cada archivo lo manda personal de la propia franquicia, no el público, y
añadir el escaneo agrega un servicio nuevo que mantener. **Se retoma** cuando ocurra lo primero de esto:
una franquicia empiece a recibir archivos de clientes finales sin pasar por su personal, o aparezca un
archivo malicioso real. No se fija un número de franquicias: no encontramos ninguna fuente que lo respalde
y el riesgo depende de quién manda los archivos, no de cuántas franquicias haya. Hasta
entonces la mitigación es la validación de tipo y tamaño y guardar fuera de cualquier ruta pública.

## Reglas de las solicitudes que aplica
- Solicitud 7: guarda directo si el mensaje o el nombre nombran la operación; si no, pregunta "¿de quién
  es?" y conserva el archivo; con dos coincidencias, pregunta cuál; el texto del PDF se guarda salvo
  identificación y pasaporte; las ligas se guardan con el texto de la página; el mismo archivo dos veces
  contesta "ya lo tenía".
- El tipo de documento es obligatorio: itinerario, cotización, voucher, comprobante de pago,
  identificación, pasaporte u otro.
- Solicitud 8: se manda como archivo o liga; si no hay de ese tipo lo dice; con varios vouchers pregunta
  cuál; del itinerario manda el más reciente y avisa.
- Borrar documentos no entra por WhatsApp.
