# Plan y tareas por corte (borrador, 26-sep-2026)

Deriva de la especificación: los subgrafos y piezas (documentos 06 a 17), el modelo de datos (19), los contratos (20) y la tabla regla-caso (`evals/staff_v2/reglas.json`).
Sustituye a las fases 1 a 3 del documento 18 con tareas concretas; la fase 0 sigue siendo la del documento 18. Sin fechas ni horas: no hay base para estimarlas y el primer corte dará la medida.
Las decisiones marcadas como propuesta las resolvió Claude por delegación de Edgar; se pueden revertir.

## Cómo se trabaja cada corte
1. **Antes de programar**, en este orden: los casos de las reglas del corte que no tienen ninguno (`python evals/staff_v2/validar_reglas.py`), el detalle de contratos que falte y las pruebas unitarias de los nodos de código.
2. **Programar** en `staff_bot_v2/`, rama corta desde master y un PR por pieza; el merge lo hace Edgar después de ver el diff.
3. **Evaluar** con el orden de menor a mayor costo (documento 18): unitarias, doble de modelo, grabaciones, y `--real` una vez al día.
4. **Terminado** cuando: todas las reglas del corte tienen caso completo (no parcial), pasan `sin_nombres_rotos.py` y `sin_puntos_ciegos.py`, el costo por turno está medido, y el documento y el diagrama del subgrafo están al día.
5. **Dependencias entre cortes:** un corte no puede terminar con reglas que dependen de uno posterior; si una lo hace, se marca aquí.

## Reparto de las 120 reglas (estado de hoy)
| Corte | Reglas | Con caso completo | Parcial | SIN CASO |
|---|---|---|---|---|
| 0 Cimientos | 8 (`TRA`) | 0 | 2 | 6 |
| 1 Entender, pedir dato, responder y documentos | 25 (`DOC`, `PED` salvo `PED-07`) | 6 | 8 | 11 |
| 2 Registrar y convertir | 14 (`REG` salvo 12 y 13, `CNV-01` a `03`) | 3 | 5 | 6 |
| 3 Consultar y preguntas generales | 14 (`CST`, `GEN`) | 2 | 6 | 6 |
| 4 Cambiar y cancelar | 18 (`CMB`, `CAN`) | 2 | 6 | 10 |
| 5 Pagos | 9 (`PAG`) | 1 | 3 | 5 |
| 6 Recordatorios y avisos | 22 (`REC`, `AVI`, `CNV-04` a `06`, `PED-07`) | 0 | 3 | 19 |
| 7 Proveedores | 9 (`PRV`, `REG-13`) | 0 | 3 | 6 |
| 8 Audio | 1 (`REG-12`) | 0 | 1 | 0 |

## Corte 0: cimientos (sin subgrafos)
**Reglas:** `TRA-01` a `TRA-08`.
**Tareas**
1. ~~Prueba con Postgres en Docker...~~ **Hecho (28-sep-2026, `staff_bot_v2/tests/test_durabilidad_postgres.py`,
   documento 26):** pausa dentro de subgrafo + reanudar tras reinicio simulado, `LANGGRAPH_STRICT_MSGPACK`
   (incluye un CVE real, CVE-2026-28277, y su gotcha de orden de import), `search_path` propio (funciona,
   no se usa todavía por PgBouncer sin confirmar), `delete_thread` y latencia medida por modo de
   durabilidad (`async` por default). 6 pruebas, primer uso real de `langgraph` en el repo.
2. Script `crear_esquema` con el modelo de datos completo (documento 19), la vista `pagos_vigentes` y las extensiones `pg_trgm` y `unaccent`; corrido contra la base local desechable.
3. `staff_bot_v2/contratos.py`: enums, estado, mensajes y resultados (documento 20, secciones 0 a 2).
4. ~~Recepción: idempotencia por `sid`, ráfaga sobre `bandeja_entrada` y cola de fallidos.~~ **Hecho
   (28-sep-2026, `staff_bot_v2/recepcion.py`, documento 25):** ventana de cola con `rafagas_pendientes` y
   `NOTIFY`/`LISTEN` con respaldo de sondeo, no la ventana fija que se había asumido aquí. 6 pruebas contra
   Postgres real.
5. ~~Bandeja de salida y proceso `enviar`...~~ **Hecho (28-sep-2026, `staff_bot_v2/envio.py`, documento 27):**
   reclamo con `FOR UPDATE SKIP LOCKED`, aviso instantáneo con respaldo (mismo patrón que la recepción), orden
   por conversación (si un mensaje falla, los que le siguen en el lote no se mandan fuera de orden), retroceso en
   reintentos y adaptador de Twilio para `'texto'`/`'adjunto'` (verificado contra `app.py`, ya en producción).
   `'botones'`/`'lista'`/`'plantilla'` quedan sin implementar, explícitamente, hasta la tarea 9. 6 pruebas contra
   Postgres real, con un proveedor falso (nunca Twilio real en pruebas automatizadas).
6. ~~Traza y `gasto_llm` por franquicia...~~ **Hecho (28-sep-2026, `staff_bot_v2/gasto.py`, documento 30):**
   `llamar_modelo_con_gasto` chequea presupuesto antes, registra en `trazas_llm` (tabla nueva) después. Tope
   diario/mensual leído de `tenants` (ya existía desde el documento 19). Errores de tope de Anthropic
   identificados por la jerarquía tipada del SDK (`ErrorTopeDelProveedor`) — ya no se reintentaban desde
   `modelo.py`, esto solo los distingue de un bug nuestro. 7 pruebas, ninguna gasta dinero real.
7. Doble de modelo con guion, grabación por llamada en `evals/crm/grabadora.py` y ejecutor del conjunto del enrutador con tope de gasto por corrida.
7b. ~~Envolver el cliente de cada proveedor con su envoltorio de LangSmith...~~ **Hecho (28-sep-2026,
    `staff_bot_v2/modelo.py`, documento 31):** los tres clientes van envueltos siempre; `LANGSMITH_TRACING`
    decide si mandan algo, sin tocar el código. Bug real encontrado y parchado: `wrap_anthropic` de langsmith
    0.14.1 truena contra `anthropic` 1.8.0 (ya no trae la API de Completions que ese envoltorio asume que
    existe). Verificado con las mismas 3 llamadas reales del documento 29: resultado idéntico, envuelto o no.
8. **Parcial (28-sep-2026, `staff_bot_v2/modelo.py`, documento 29):** interfaz mínima + adaptador por proveedor
   (Anthropic, OpenAI, Google), los tres verificados con llamadas reales. **Sigue pendiente y bloqueada:** la
   comparación de los tres proveedores sobre el enrutador, el clasificador de archivos, el motivo, el pago y la
   extracción de PDF — esos
   nodos no existen todavía (corte 1 en adelante), no hay con qué comparar sin inventar datos.
9. ~~Verificar en la documentación de Twilio los límites de botones y listas...~~ **Hecho (28-sep-2026,
   documento 28):** 3 botones en sesión (no 10, ese es el límite de plantilla), título≤20, id≤200; lista hasta
   10 filas, título≤24, descripción≤72, id≤200. Corrigió un error real en `contratos.py`
   (`BotonMensaje.id` permitía 256, el límite real es 200). El botón tocado llega al webhook en
   `ButtonPayload` (el id) y `ButtonText` (el texto, solo para mostrar).
10. ~~Contar mensajes y el cargo de Twilio por franquicia...~~ **Hecho (28-sep-2026,
    `staff_bot_v2/costo_mensajes.py`, documento 32):** cuenta filas de `bandeja_entrada`/`bandeja_salida`
    (solo lo enviado de verdad) en vez de guardar costo por fila — el cargo de Twilio es fijo por mensaje, no
    varía como el de un modelo. `resumen_gasto_hoy`/`_mes` juntan esto con `gasto_llm`.
**Terminado:** los escenarios sin modelo pasan (mensaje duplicado, envío reintentado, pausa reanudada tras reinicio con Postgres); Edgar creó el workspace de desarrollo con su tope.

## Corte 1: `entender`, `pedir_dato`, `responder` y documentos (solicitudes 7 y 8)
**Piezas:** documento 13 (`leer_contexto`, atajos, `clasificar_solicitud`, compuerta, `guardar_cola`, `fuera_de_alcance`, `falla_segura`), 15, 16 y el subgrafo del 09.
**Tablas:** `documentos`, `preguntas_pendientes`, `bandeja_entrada`, `bandeja_salida`, `historial`; operaciones de prueba sembradas, porque registrar aún no existe.
**Reglas por escribir primero (sin caso):** `DOC-02`, `DOC-08`, `DOC-09`, `DOC-11` a `DOC-15`, `PED-02`, `PED-04` y `PED-11`.
**Tareas:** casos de conversación para esas reglas; `validar_archivo` y `calcular_huella`; `clasificar_archivo` y `interpretar_pedido`; `transcribir_documento` (y la decisión del riesgo de privacidad del documento 20);
entrega con liga firmada; `clasificar_solicitud` con el conjunto de 89 casos; `pedir_dato` con botones y listas; `responder` con límites de canal.
**Terminado:** además de lo general, el enrutador supera al clasificador actual en el conjunto de evaluación (línea base por medir), y los casos de documentos de `evals/crm/casos_conversacion.json`, portados, pasan.

## Corte 2: registrar y convertir (solicitudes 1, 2 y 3)
**Piezas:** documento 06 y la pieza `confirmar_antes_de_escribir` (14).
**Tablas:** `borradores`, `operaciones`, `clientes`, `propuestas`, `pasajeros`, `vuelos`, `servicios`; **el directorio de proveedores como datos** (`proveedores`, `contactos_proveedor`) con la carga inicial hecha por Edgar y un alta mínima fuera del chat.
**Dependencia:** `REG-02` exige proveedor del directorio; el subgrafo de proveedores llega en el corte 7, así que aquí solo se lee el directorio y `REG-13` (ofrecer agregarlo) queda en el corte 7.
**Reglas por escribir primero:** `REG-05`, `REG-06`, `REG-10`, `REG-11`, `CNV-02` y `CNV-03`.
**Conflicto por resolver:** el caso `sint_insiste_sin_dinero` contradice `REG-02`; se cambia al portarlo.
**Tareas:** `leer_material` con verificación literal de la evidencia; `completar_borrador`; reglas de cada tipo y del duplicado; `proponer_fecha`; confirmación con antes y después, idempotencia y vencimiento; convertir como cambio del mismo registro.
**Terminado:** los casos de registro portados pasan con la especificación nueva y el conjunto de extracción de `evals/crm/run.py` no empeora.

## Corte 3: consultar y preguntas generales (solicitudes 4 y 12)
**Piezas:** documento 07. **Tablas:** todas de lectura, con rol de solo lectura y RLS por franquicia (documento 19, ajuste 4).
**Reglas por escribir primero:** `CST-04`, `CST-05`, `CST-06`, `CST-07`, `GEN-03` y `GEN-05`.
**Tareas:** las cuatro herramientas con permisos en código; `verificar_cifras`; empezar con **una sola llamada con herramientas** y añadir el bucle acotado solo si una evaluación lo exige (documento 18); `responder_general` acotado a ventas de viajes.
**Terminado:** las cifras de una respuesta salen todas de los resultados y ninguna franquicia ve datos de otra en un caso de prueba con dos franquicias.

## Corte 4: cambiar y cancelar (solicitudes 5 y 6)
**Piezas:** documento 08, con `explicar_no_se_borra` y `explicar_reactivar`. **Tablas:** `operaciones` (`version`), `historial`, `cambios_venta` sustituido por `historial`.
**Reglas por escribir primero:** `CMB-03` a `CMB-05`, `CMB-08` a `CMB-10`, `CAN-03`, `CAN-04`, `CAN-06` y `CAN-07`.
**Tareas:** `interpretar_cambio` e `interpretar_motivo`; clasificación de riesgo; comparación de versión al escribir; excepción del motivo de una cancelación; apagar avisos (sin efecto real hasta el corte 6).
**Terminado:** un cambio con la versión desactualizada no se escribe, y el historial guarda intención y resultado.

## Corte 5: pagos (solicitud 9)
**Piezas:** documento 10. **Tablas:** `pagos`, `pagos_vigentes`, `documentos` (comprobante).
**Reglas por escribir primero:** `PAG-02`, `PAG-03`, `PAG-05` a `PAG-07`.
**Tareas:** `interpretar_pago`; moneda distinta con equivalente; corrección con fila nueva; aviso de pago repetido con la huella del comprobante; **cambiar todo lector de `pagos` para que use `pagos_vigentes`, panel incluido**.
**Terminado:** dos pagos y una corrección dan el saldo correcto en el bot y en el panel.

## Corte 6: recordatorios y avisos (solicitud 10 y solicitud 14)
**Piezas:** documentos 11 y 17. **Tablas:** `avisos`, `historial_seguimiento` dentro de `historial`.
**Dependencia externa:** las seis plantillas aprobadas por Meta a través de Twilio y el remitente de WhatsApp registrado en Twilio (calendario, no programación; se inicia desde la fase 0). Edgar prefiere quedarse en Twilio (documento 22). Sin ellas, este corte se prueba con un doble del envío.
**Reglas por escribir primero:** 19 de las 22, casi todas.
**Tareas:** `interpretar_recordatorio` con el doble cálculo de la fecha; reloj cada 5 minutos con reclamo atómico; vigencia, ventana nocturna, juntar avisos y destinatarios; seguimiento de cotizaciones; borradores sin respuesta; hora local y zona.
**Terminado:** un aviso no se duplica ante un reinicio y tras una caída solo sale la etapa de hoy.

## Corte 7: proveedores (solicitud 11)
**Piezas:** documento 12. **Tablas:** `proveedores`, `contactos_proveedor`, `historial`.
**Reglas por escribir primero:** `PRV-02`, `PRV-03`, `PRV-06`, `PRV-07`, `PRV-08` y `REG-13`.
**Tareas:** `interpretar_proveedor`; parecidos con `pg_trgm` y su umbral ajustado con la carga inicial; teléfonos E.164; borrado lógico.

## Corte 8: audio (parte de la solicitud 1 y 2)
**Piezas:** documento 06. **Tareas:** probar de 5 a 10 audios reales en español de México con el proveedor de voz, elegir uno, integrar la transcripción con confianza y reintentos antes del grafo. **Terminado:** `REG-12` con caso completo. Es el corte más fácil de recortar.

## Cambio final
Cambio de webhook en un solo PR cuando el corte 5 esté terminado y se cumpla la compuerta del documento 18 (paridad con el bot actual en las solicitudes 1 a 8, una corrida real igual o mejor y cinco días de uso real sin pérdida de datos). Ese día: copia de respaldo y `reiniciar_base_v2.py` (revisar antes con la opción sin borrar), y se borra el código viejo. Los cortes 6 a 8 pueden llegar después.

**Antes de que exista el primer servicio de `staff_bot_v2` en Railway** (no solo antes del cambio de webhook):
`LANGGRAPH_STRICT_MSGPACK=true` como variable de entorno de ESE servicio, no fijada dentro del código de la app
(documento 26: se lee una sola vez, a nivel de módulo, así que fijarla desde Python después de que algo más ya
importó el módulo no sirve de nada — issue abierto `langchain-ai/langgraph#7847`). Mitiga una vulnerabilidad
real (CVE-2026-28277), no es una preferencia de configuración.

## Riesgos de este plan
1. Los cortes 6 y 7 dependen de terceros (Meta y Twilio para las plantillas, la carga de proveedores); el cargo de Twilio por mensaje puede pesar mucho en el margen (documento 22); si se atrasan, el cambio final espera solo hasta el corte 5.
2. El corte 2 es el más grande (registrar, confirmar, borradores, datos del directorio); se puede partir en dos PRs.
3. La capacidad de una persona con 1 o 2 horas al día (memoria del proyecto, dato de abril, por confirmar): por eso los cortes 6 a 8 son recortables.
4. Los casos por escribir son la mayor parte del trabajo de cada corte; conviene no dejarlos para el final.
