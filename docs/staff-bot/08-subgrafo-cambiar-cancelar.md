# Subgrafo: cambiar y cancelar (borrador, 26-sep-2026)

Solicitudes 5 (cambiar un dato de una venta o cotización) y 6 (cancelar). Diagrama y tablas: artefacto
"Subgrafo cambiar y cancelar". Confirmado por Edgar.

## Estructura
Los dos caminos empiezan con `identificar_operacion` (con varias coincidencias pregunta cuál; si no hay,
lo dice) y después se separan.
- **Cambiar (5):** `interpretar_cambio` (modelo: qué dato y qué valor nuevo, en una lista cerrada de datos
  editables), `validar_cambio` (permiso, dato editable, venta no cancelada, coherencia, valor ambiguo),
  `clasificar_riesgo` (dinero o plazos piden confirmación; lo demás se aplica y se avisa),
  `confirmar_antes_de_escribir` (pieza compartida) y `aplicar_cambio`.
- **Cancelar (6):** `verificar_cancelable`, `pedir_motivo`, `interpretar_motivo` (modelo), `revisar_abonos`,
  confirmación obligatoria, `cancelar` y `apagar_recordatorios`.
- Dos nodos de modelo: `interpretar_cambio` e `interpretar_motivo`. El resto es código, lecturas o pausas.

## Decisiones
1. **Control de versión al escribir** (bloqueo optimista): `aplicar_cambio` y `cancelar` comparan la versión
   de la operación con la que se leyó; si otra persona la cambió mientras se esperaba la confirmación, no se
   escribe, se relee, se avisa qué cambió y se vuelve a preguntar. Apoyo: referencias generales de control de
   concurrencia, no una fuente específica de bots.
2. **La confirmación muestra el antes y el después** ("de 15,988 a 16,500").
3. **Historial antes y después de ejecutar:** se anota la intención (con sus argumentos) antes y el
   resultado después. Práctica recomendada para acciones de agentes.
4. **Motivo de cancelación con texto libre:** `interpretar_motivo` lleva un número o un texto libre a un
   motivo de la lista fija, con una salida que solo admite esos valores. Si no entiende, vuelve a mostrar la
   lista. "Error de captura" solo se elige si la persona lo dice con esas palabras, y la confirmación
   muestra el motivo escogido.
5. Niveles de riesgo (apoyo: guías de terceros): leer se aprueba solo; escribir se aprueba y se registra;
   lo destructivo se detiene. Cancelar siempre se detiene; cambiar depende del dato.

## Reglas de las solicitudes que aplica
- Dinero y plazos (precio, comisión, moneda, fecha de salida, fecha límite) piden confirmación.
- Los datos obligatorios no se pueden dejar vacíos. Folio y etapa no se cambian; la fecha de venta sí.
- Cada quien cambia y cancela lo suyo; el dueño de la franquicia cualquiera.
- Una operación cancelada no se edita; reactivarla solo lo hace el dueño desde el panel.
- Al cambiar datos del cliente, el bot pregunta si aplica a todas sus ventas o solo a esa.
- Al cancelar, se apagan los recordatorios y seguimientos y se conservan los documentos. Una cotización
  que se cae queda como "perdida", con motivo. "Error de captura" no cuenta en reportes.
