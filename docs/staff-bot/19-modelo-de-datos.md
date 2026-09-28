# Modelo de datos del staff bot v2 (borrador desde cero, 26-sep-2026)

Este documento sustituye a un primer borrador que partía de las tablas actuales y pedía "solo cambios aditivos". Ese punto de partida
sesgaba el diseño: cada decisión se justificaba con lo que `db.py` ya tenía. Aquí se hace al revés. Primero salen los requisitos de los documentos
02 a 18 (la especificación del rediseño), de ahí un esquema ideal, y solo al final se mira `db.py` como material: qué se aprovecha y qué no.
Las decisiones marcadas como propuesta las resolvió Claude por delegación de Edgar; se pueden revertir. Lo que no se pudo resolver leyendo
lleva `[NEEDS CLARIFICATION]`.

## Alcance
Entra la información que el bot v2 crea, lee o cambia: operaciones (cotizaciones y ventas), sus detalles, pagos, documentos, proveedores y contactos,
avisos, borradores y las bandejas de mensajes. **Queda fuera** la identidad y la facturación de las franquicias (`tenants`, el acceso de `vendedores`),
y el código de scraping anterior (`conversations`, `price_history`, `error_log`), que el pivote del 22-sep dejó en el backlog. De `tenants` y
`vendedores` solo se añaden columnas.

## Requisitos que mandan
1. Una operación es una **cotización o una venta** y son el mismo registro: al convertir, cambia el tipo y se conserva el precio cotizado (doc 02).
2. **Los datos obligatorios dependen del tipo:** una cotización pide titular con apellido, destino, fechas y precio; una venta pide además comisión,
   proveedor y fecha límite de pago (docs 02 y 06).
3. **Pueden existir varios borradores a la vez y durar días**, con datos que aún faltan (docs 05, 06, 15).
4. **Nada se escribe a medias y todo se puede repetir sin duplicar** (idempotencia): una transacción por escritura, clave única por mensaje (doc 05).
5. **Los pagos no se editan ni se borran**, se corrigen; el saldo se calcula (doc 10).
6. **Cambios con control de versión**, historial de antes y después, y historial de la intención antes de ejecutar (docs 08, 14).
7. **Archivos que esperan dueño**, sin duplicados, con documentos sensibles que no se transcriben ni se leen (doc 09).
8. **Proveedores y contactos con borrado lógico;** las operaciones conservan el nombre del proveedor y del contacto de cuando se registraron (doc 12).
9. **Avisos**: recordatorios pedidos y automáticos, con hora y zona, reclamados de forma atómica, sin duplicar (docs 11, 17).
10. **Una franquicia nunca ve datos de otra** (docs 07, 13); las cuatro fechas de una venta (reserva, salida, límite de pago) y los reportes por reserva
    son requisitos de negocio, no de implementación.
11. **Bandejas de entrada y de salida** con reclamo atómico, reintentos y cola de fallidos (docs 05, 16).
12. **El gasto de modelo se mide por franquicia y por llamada** para poder poner topes (doc 18).

## Esquema propuesto
Todas las tablas llevan `id`, `tenant_id INTEGER NOT NULL REFERENCES tenants(id)`, `created_at` y, si cambian, `updated_at`.

### Núcleo
**`clientes`**: `nombre`, `telefono_e164`, `correo`; único `(tenant_id, telefono_e164)` cuando hay teléfono.

**`operaciones`** (cotizaciones y ventas)
| Columna | Detalle |
|---|---|
| `folio` | Consecutivo por franquicia; único `(tenant_id, folio)` |
| `tipo` | `'cotizacion'` o `'venta'` |
| `estado` | `'vigente'`, `'cancelada'` o `'perdida'`; `perdida` solo para cotizaciones y `cancelada` solo para ventas (restricción) |
| `cliente_id`, `vendedor_id` | Titular y dueño de la operación |
| `destino`, `ciudad_salida`, `hotel`, `categoria_hotel` | Texto |
| `fecha_cotizacion`, `fecha_venta`, `fecha_salida`, `fecha_regreso`, `fecha_limite_pago` | `DATE`; `fecha_venta` es la de reserva y manda en los reportes |
| `adultos`, `ninos`, `edades_ninos` | Conteos; el detalle va en `pasajeros` |
| `precio_cotizado`, `precio_venta`, `costo`, `comision`, `moneda` | `NUMERIC(12,2)` y moneda de la operación |
| `proveedor_id`, `contacto_id` | Referencias al directorio, más `proveedor_nombre` y `contacto_nombre` como copia del momento del registro |
| `numero_reserva`, `notas` | Texto |
| `motivo_cierre`, `detalle_cierre` | Por qué se cayó o se canceló, de una lista fija; "error de captura" no cuenta en reportes |
| `version` | `INTEGER NOT NULL DEFAULT 1`; sube en cada cambio |
Restricciones de integridad, posibles porque solo entran registros confirmados: `CHECK (tipo = 'cotizacion' OR (comision IS NOT NULL AND proveedor_id IS NOT NULL AND fecha_limite_pago IS NOT NULL))`
y `CHECK (fecha_regreso IS NULL OR fecha_regreso >= fecha_salida)`. Reportes por `fecha_venta`, nunca por `created_at` solo.

**`borradores`** (lo que el bot arma antes de confirmar)
`vendedor_id`, `objetivo` (cotizacion, venta o conversion), `operacion_id` (si es conversión), `payload JSONB` (lo entendido hasta ahora), `dudas JSONB`
(cada dato dudoso con su fragmento de evidencia, doc 06), `material JSONB` (archivos, texto original, origen), `estado` (abierto, confirmado, descartado,
vencido), `operacion_resultante_id`, `payload_confirmado JSONB` (lo que la persona dejó tras corregir), `modelo`, `prompt_hash`, `vence_at`, `confirmado_at`.

**`pagos`**
`operacion_id`, `monto` y `moneda` (los de la operación), `monto_original` y `moneda_original` (si vino en otra), `fecha DATE`, `estado` (vigente o corregido),
`corrige_a` (el pago que reemplaza), `nota`, `registrado_por`, `clave` (idempotencia; único `(tenant_id, clave)`). Vista `pagos_vigentes`. **El saldo no se guarda.**

**`documentos`**
`operacion_id` (nulo mientras espera dueño), `borrador_id`, `pago_id` (comprobante de un abono), `estado` (pendiente o adjunto), `tipo` (itinerario, cotizacion, voucher,
comprobante_pago, identificacion, pasaporte, otro), `nombre_archivo`, `url`, `mime`, `tamano_bytes`, `huella` (SHA-256), `texto`, `sensible` (columna generada:
identificación o pasaporte), `subido_por`. `CHECK (operacion_id IS NOT NULL OR estado = 'pendiente')` y único `(operacion_id, huella)` cuando hay huella.

**`pasajeros`** (`operacion_id`, `nombre`, `tipo`, `edad`, `es_titular`; sin números de identificación), **`vuelos`** (`operacion_id`, `tramo`, `aerolinea`, `numero`,
`origen`, `destino`, `sale_at`, `llega_at`), **`servicios`** (`operacion_id`, `tipo`, `nombre`, `desde`, `hasta`, `proveedor_id`, `notas`).

### Directorio
**`proveedores`**: `nombre`, `nombre_normalizado`, `borrado_at`, `version`; único parcial `(tenant_id, nombre_normalizado) WHERE borrado_at IS NULL`; índice de trigramas para los parecidos.
**`contactos_proveedor`**: `proveedor_id`, `nombre`, `telefono_e164`, `correo`, `borrado_at`; `CHECK (telefono_e164 IS NOT NULL OR correo IS NOT NULL)`; único parcial por `(proveedor_id, telefono_e164)`.

### Conversación y control
**`rafagas_pendientes`** (agregada el 28-sep-2026 al construir recepción, documento 21 corte 0; no estaba en la versión original de este documento):
una fila por `(tenant_id, vendedor_id)` con un solo `vence_at`, que cada mensaje nuevo empuja hacia adelante (`ON CONFLICT ... DO UPDATE`). Reemplaza la
ventana fija que usaba `db.py::encolar_mensaje` (dormir un tiempo fijo desde el primer mensaje) por una ventana de cola: el reloj se reinicia con cada
mensaje, así que una ráfaga larga no se parte en dos entregas. Se reclama con `DELETE ... WHERE vence_at <= now() ... FOR UPDATE SKIP LOCKED`, el mismo
patrón de reclamo atómico que ya usan `avisos` y `bandeja_salida`. Índice `(vence_at)`. Ver `staff_bot_v2/recepcion.py` y el documento 25 (de dónde sale
el patrón y las fuentes).
**`avisos`**: `vendedor_id`, `tipo` (recordatorio_pedido, pago_por_vencer, pago_vencido, viaje_proximo, seguimiento_cotizacion, borrador_sin_respuesta), `texto`, `operacion_id`,
`borrador_id`, `vence_at` (UTC), `vence_local` (hora de pared, ver más abajo), `zona`, `etapa`, `estado` (pendiente, reclamado, enviado, hecho, apagado, pospuesto), `reclamado_at`,
`enviado_at`, `intentos`, `clave` (única por franquicia). Índice `(vence_at) WHERE estado = 'pendiente'`.
**`propuestas`** (la pieza de confirmar): `vendedor_id`, `accion`, `datos`, `antes`, `version_leida`, `huella`, `estado` (pendiente, ejecutada, descartada, vencida), `vence_at`, `resultado`, `ejecutada_at`.
**`preguntas_pendientes`**: `vendedor_id`, `borrador_id` u `operacion_id`, `datos`, `opciones`, `intentos`, `vence_at`, `estado` (abierta, en_espera, resuelta, descartada).
**`bandeja_entrada`**: `vendedor_id`, `sid` (único por franquicia), `origen` (texto o audio), `texto`, `stt_confianza`, `archivo`, `estado`, `intentos`, `error`, `procesado_at`, `fallido_at`.
**`bandeja_salida`**: `vendedor_id`, `destino`, `tipo` (texto, botones, lista, adjunto, plantilla), `cuerpo`, `plantilla`, `variables`, `orden`, `clave` (única: entrada más orden), `estado`
(pendiente, enviando, enviado, fallido), `intentos`, `reclamado_at`, `enviado_at`, `sid_proveedor`, `error`.
**`historial`**: `vendedor_id`, `entidad` (operacion, pago, proveedor, contacto, aviso, ...), `entidad_id`, `accion` (incluye `seguimiento` para las respuestas a los avisos de cotización),
`campo`, `antes`, `despues`, `propuesta_id`, `estado` (intencion, ok, fallo).
**`gasto_llm`** y **`traza`** como están, más en `tenants`: `zona_horaria`, `presupuesto_diario_usd`, `presupuesto_mensual_usd` y `dias_seguimiento_cotizacion` (por defecto 3).

## Decisiones re-tomadas por mérito
1. **Borradores en su propia tabla, no como operaciones en etapa borrador.** Un borrador tiene datos que faltan; una operación real no. Si los borradores vivieran en `operaciones`, casi todas
   las columnas tendrían que admitir nulo y la base ya no podría exigir los obligatorios de cada tipo, que es justo lo que arriba hacen las restricciones. Además así los conteos y los reportes
   nunca ven borradores sin tener que filtrarlos en cada consulta. El costo es que confirmar copia el borrador a `operaciones` en una transacción. Corrige el documento 05, sección 1.
2. **Cotización y venta son un solo registro con `tipo` y `estado` separados.** Hoy una columna, `estatus`, mezcla las dos cosas (cotizada, vendida, cancelada) y no puede expresar "cotización perdida",
   que el diseño exige. Con dos columnas y una restricción, los estados imposibles no se pueden guardar.
3. **Precio cotizado y precio de venta por separado**, para que convertir no pierda lo que se cotizó (pregunta abierta del documento 03).
4. **Historial único** para todas las entidades, con estados de intención y resultado. Sustituye al historial de campos de una sola tabla y a las notas que se pisaban.
5. **Bandeja de entrada y bandeja de salida separadas** con la misma forma: cada una es una cola con reclamo atómico, reintentos y fallidos. Son dos colas con dueños distintos; unirlas mezclaría
   estados que no se parecen.
6. **Pagos con fila de corrección y saldo calculado**, en vez de editar el monto.
7. **No se impone "solo aditivo".** No hay clientes reales, así que el costo de renombrar y reordenar ahora es bajo y solo toca datos de prueba, el panel y las grabaciones de evaluación. Un
   esquema torcido se paga en cada corte posterior.

## Lo que se aprovecha de lo anterior y lo que no
| Aprovechado como material | Descartado |
|---|---|
| `tenant_id` en todo y el folio por franquicia | `estatus` de texto libre que mezcla tipo y estado |
| `gasto_llm` y `traza` (ya miden lo que el plan pide) | El nombre y el propósito de `extracciones`: pasa a `borradores` |
| Guardar lo que dijo el modelo junto a lo que la persona dejó tras corregir (es el conjunto de evaluación) | `documentos.venta_id` obligatorio |
| Las cuatro fechas y reportes por reserva (regla de negocio) | Proveedor como texto libre |
| El saldo calculado y no guardado | El historial por campo solo de ventas y `vendedores.ultima_conversacion` (se lee de la bandeja de salida) |
| Ligar el archivo a un borrador antes de que exista la venta | Las notas como lugar del motivo de cancelación |

## Qué cuesta cambiar y cómo se hace
Archivos de Python y TypeScript que hoy nombran cada tabla (contados el 26-sep-2026, sin `venv`, `node_modules`, `.next` ni el spike): `ventas` 17, `documentos` 10,
`extracciones` 7, `pagos` 5, `vendedores` 4, `cambios_venta` 1 y `mensajes_entrantes` 1. Es un número pequeño: **cambiar el código y el panel a la vez cuesta poco.** Es un conteo de archivos, no de líneas, y no distingue lectura de escritura; se afina en el primer corte de datos.
Valores de `estatus` que hoy usa el código: `cotizada`, `vendida` y `cancelada` en ventas y
`pendiente`, `confirmada` y `descartada` en extracciones (leído en `db.py`, `crm/extraction.py` y `crm/vocabulario.py`).
**Decisión de Edgar (26-sep-2026): los datos actuales y las tablas del bot se pueden borrar y crear de nuevo.** Eso elimina el script que convierte datos de prueba y las vistas de compatibilidad.
Queda un **script de reinicio**: borra las tablas del bot y crea el esquema nuevo. Reglas que propongo para hacerlo sin sorpresas (criterio mío):
1. **Se desarrolla contra otra base, no contra la de producción.** Una base local desechable (Postgres en Docker, la misma que pide la prueba con LangGraph) para las pruebas, y si hace falta un segundo Postgres en Railway
   para probar con el servicio real. El bot actual y el panel siguen usando las tablas de producción hasta el cambio de webhook, así que borrarlas antes los rompe.
2. **El reinicio de producción se hace en el cambio de webhook**, con el esquema ya probado, en un solo paso: copia de respaldo, borrado, creación y verificación.
3. **Se borran solo las tablas del bot:** `ventas`, `clientes`, `pagos`, `documentos`, `extracciones`, `cambios_venta`, `mensajes_entrantes`, `cache_extraccion` y las viejas del bot. **No se tocan `tenants` ni `vendedores`:** guardan
   las cuentas de las franquicias, sus contraseñas del panel, la suscripción y las credenciales de Twilio, que no son parte del bot y darlas de alta otra vez es trabajo aparte. `gasto_llm` y `traza` se pueden conservar como historial.
4. **Copia de respaldo antes de borrar, aunque sean datos de prueba.** Cuesta poco y no hay vuelta atrás sin ella. Hoy no tienes `pg_dump` instalado; se define cómo en ese momento (la de Railway o una descarga).
5. **Los archivos guardados** (carpeta `uploads/` y las ligas de `documentos`) no se borran con las tablas; se decide aparte qué se hace con ellos.
6. **Lo hace Edgar o un script que Edgar corre**, porque el entorno no me deja tocar producción. Sobre la base local desechable sí puedo trabajar yo.
Todo lo que sume `pagos` debe pasar a `pagos_vigentes` en el código nuevo. Las prácticas de migración de terceros (*expand, migrate, contract*: PlanetScale, Prisma) se aplican cuando hay datos y clientes que proteger;
aquí no, por decisión de Edgar, y se retoman el día que haya clientes reales.

## Verificado en la web (26-sep-2026)
1. **LangGraph** (código y página de `langgraph-checkpoint-postgres`): `.setup()` crea cuatro tablas con nombre fijo (`checkpoint_migrations`, `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`); no hay
   esquema ni prefijo configurable ni poda de puntos de guardado. Hace falta un trabajo nocturno propio que borre los de más de 30 días (seguro, porque los borradores, avisos, propuestas y bandejas viven en nuestras
   tablas). Las conexiones manuales exigen `autocommit=True` y `row_factory=dict_row`; y se recomienda `LANGGRAPH_STRICT_MSGPACK=true` para que la lectura de un punto de guardado no ejecute código si la base se compromete.
   Aislarlas en un esquema propio con `search_path` es criterio mío, por comprobar en la prueba con Postgres, igual que el método para podar.
2. **Dinero y tiempo:** la wiki de PostgreSQL ("Don't Do This") recomienda `NUMERIC` en vez de `money` y `timestamptz` en vez de `timestamp` para instantes.
3. **Hora futura local:** un hilo de la lista de correo de PostgreSQL enlazado desde esa wiki advierte que un instante futuro en UTC se desplaza si cambian las reglas de zona horaria. `avisos` guarda `vence_local`
   (hora de pared, sin zona a propósito) junto con `zona`, y el reloj recalcula el instante al acercarse la hora. Cambia lo que decía el documento 11. No leí el hilo completo.
4. **Seguridad por fila (RLS):** documentación oficial de PostgreSQL y guía de AWS: la política compara `tenant_id` con una variable que fija la aplicación en cada transacción. Propuesta: solo para el rol de solo lectura
   del subgrafo de consultar, como segunda reja además del filtro en código; con el pool de conexiones se fija con `SET LOCAL`.
5. **Extensiones en Railway (`pg_trgm`, `unaccent`): confirmado en la base de producción el 26-sep-2026.** Edgar corrió `pg_available_extensions` y devolvió `['pg_trgm', 'unaccent']`: las dos están disponibles
   en su Postgres. "Disponible" no es "instalada": falta `CREATE EXTENSION IF NOT EXISTS` en la migración, y no verifiqué que el usuario de la base tenga permiso para crearlas (no se probó el `CREATE`); se comprueba al
   correr la migración contra una copia.

## Pendientes
Que el usuario de la base pueda crear las extensiones; método y columna para podar los puntos de guardado de LangGraph; si `.setup()` funciona con un `search_path` propio; separar lectura de escritura en el
conteo de archivos que tocan las tablas actuales.
