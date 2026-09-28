# gasto_llm: traza y topes por franquicia (28-sep-2026)

Documento 21, corte 0, tarea 6. Depende de `staff_bot_v2/modelo.py` (tarea 8, ya construida). Código en
`staff_bot_v2/gasto.py`.

## Qué hace, en una frase
Antes de cada llamada al modelo, revisa si esa franquicia ya alcanzó su tope de gasto diario o mensual; después
de cada llamada, registra cuánto costó. Un nodo llama `llamar_modelo_con_gasto(conn, tenant_id, nodo, adaptador,
...)` en vez de `modelo.llamar_modelo(...)` directo, y no tiene que hacer nada más.

## Los topes ya existían, no se inventaron aquí
`tenants.presupuesto_diario_usd` y `presupuesto_mensual_usd` se agregaron en `esquema.py` desde el corte 0,
tarea 2 (documento 19) — antes de que existiera nada que los llenara. `gasto.py` es lo primero que los lee.
`NULL` en cualquiera de las dos columnas significa "sin tope": no se compara, nunca bloquea.

## `trazas_llm`: tabla nueva, no estaba en el documento 19 original
Mismo patrón que `rafagas_pendientes` (documento 25) y `disponible_en` (documento 27): se agregó al construir
esta tarea, cuando `modelo.py` (tarea 8) ya devolvía costo/tokens/latencia y hacía falta dónde guardarlos. Una
fila por llamada, con `nodo` (qué parte del bot la hizo), proveedor, modelo, tokens de cada lado, costo, latencia
e intentos.

## El día y el mes son los de la franquicia, no los de UTC
`gasto_hoy`/`gasto_mes` comparan usando `tenants.zona_horaria` (la misma columna que ya existía para
`avisos.vence_local`, documento 19: "un día natural no es el mismo instante en todas las zonas horarias"). Una
franquicia en México y otra en otro huso no comparten el mismo corte de medianoche.

## Los errores de tope de Anthropic, verificados contra la documentación oficial
La tarea dice "manejo de los errores de tope de Anthropic (no se reintentan)". Verificado el 28-sep-2026 contra
`platform.claude.com/docs/en/api/errors`, no de memoria:
- **400 `invalid_request_error`** (`anthropic.BadRequestError`): tope de organización o *workspace* puesto a
  mano en la consola.
- **429 `rate_limit_error`** (`anthropic.RateLimitError`): puede ser un límite de velocidad pasajero, o el tope
  mensual del nivel de uso — "a tier spend-cap 429 has no `retry-after` header and keeps failing until access
  resumes". El SDK de Anthropic ya reintenta un 429 dos veces solo, con backoff, antes de que esto llegue a nuestro
  código — si de todos modos llega, un tercer intento nuestro no serviría de nada.

**Ya no se reintentaba, sin escribir nada nuevo para lograrlo**: `llamar_modelo` (documento 29) solo atrapa
`ValidationError`/`ErrorSalidaInvalida` en su ciclo de reintento; cualquier excepción del SDK del proveedor ya
se propagaba de inmediato. Lo que sí agrega `gasto.py` es **identificar** esa excepción
(`_es_tope_del_proveedor`, por la jerarquía tipada del SDK, no por texto del mensaje — la documentación oficial
lo pide así explícitamente) y relanzarla como `ErrorTopeDelProveedor`, para que quien lo lea sepa que fue el
proveedor quien dijo que no, y no un bug nuestro.

**Solo Anthropic está verificado.** OpenAI y Google quedan con la misma idea (`_es_tope_del_proveedor` ya las
contempla en la firma) pero sin confirmar contra un caso real — Anthropic es el proveedor de producción
(documento 22), los otros dos son de comparación. Se completa cuando haga falta, no antes.

## Probado sin gastar dinero para provocar el error
`test_es_tope_del_proveedor_distingue_rate_limit_de_anthropic_de_otro_error` construye un
`anthropic.RateLimitError` de verdad (la misma clase que lanzaría una llamada real) con una respuesta HTTP 429
armada a mano, en vez de agotar un presupuesto real para forzarlo. Es la excepción real del SDK, con su
jerarquía real — no un doble genérico que solo se parece.

## Hueco conocido, no arreglado aquí
Si una llamada falla la validación del esquema tras agotar los reintentos (`ErrorSalidaInvalida`), ese consumo
de tokens NO se registra en `trazas_llm` — `modelo.py` no expone tokens en un fallo de validación. El caso común
es que el reintento sí funcione; si `gasto_llm` empieza a no cuadrar con la factura real de algún proveedor, ese
es el momento de resolverlo (constitución, principio 1), no antes.

## De dónde sale
Oficial: `platform.claude.com/docs/en/api/errors` (tipos de error, jerarquía de excepciones tipadas), y el
código fuente instalado de `anthropic` (`RateLimitError`, `BadRequestError`, confirmado con `inspect`). Criterio
propio: agrupar por franquicia con el día/mes en su zona horaria, y el hueco conocido de arriba.
