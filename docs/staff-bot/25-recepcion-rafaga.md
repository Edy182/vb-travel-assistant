# Recepción: idempotencia, ráfaga y cola de fallidos (28-sep-2026)

Documento 21, corte 0, tarea 4. Es tubería: pasa antes de que exista ningún `Estado` de LangGraph (documento 05,
sección 14, punto 1). Código en `staff_bot_v2/recepcion.py`. Las decisiones marcadas como propuesta las resolvió
Claude por delegación de Edgar; se pueden revertir.

## Qué hace, en una frase
Cada mensaje nuevo de un vendedor se guarda en `bandeja_entrada` (idempotente por `sid`) y empuja `vence_at` en
`rafagas_pendientes` hacia adelante. Cuando pasa un tiempo sin mensajes nuevos de ese vendedor, se reclama todo
lo acumulado de un golpe, en orden.

## Por qué no es la ventana fija del bot viejo
`db.py::encolar_mensaje` + el webhook (`app.py`) guardan el mensaje y duermen un tiempo fijo (4s texto, 12s
archivo) **desde que llegó ese mensaje**, no desde el último de la ráfaga. Una guía de terceros sobre este
problema (discusiones de proyectos reales de bots de WhatsApp) señala justo esa falla: una ventana fija puede
partir una ráfaga larga en dos entregas, porque el reloj no se reinicia con cada mensaje nuevo. La práctica
recomendada es una ventana de cola (*trailing debounce*): cada mensaje nuevo reinicia la espera.

## El mecanismo, con sus fuentes
1. **Sin Redis.** Un artículo específico de terceros ("Debounce messages in queueing systems: how to do it with
   Postgres", Inngest) describe este mismo problema resuelto solo con Postgres, y otra fuente confirma que a
   nuestra escala (muy por debajo de mil trabajos por minuto) `FOR UPDATE SKIP LOCKED` rinde casi igual que
   Redis. No hay Redis en el proyecto hoy; agregarlo aquí habría sido infraestructura nueva sin necesidad
   demostrada (constitución, principio 1).
2. **`vence_at` empujado, no recalculado.** El mismo artículo de Inngest describe el patrón exacto: una fila con
   `scheduled_at`, y cada evento nuevo hace `UPDATE ... SET scheduled_at = now() + intervalo` en vez de crear una
   fila nueva, con un índice único que garantiza una sola ventana pendiente por clave. `rafagas_pendientes` es
   ese patrón, con `(tenant_id, vendedor_id)` como llave.
3. **Aviso instantáneo con respaldo, no solo sondeo.** `NOTIFY`/`LISTEN` de PostgreSQL despierta al proceso al
   momento; la documentación oficial de PostgreSQL dice explícitamente que **no es un mecanismo confiable**: si
   nadie escucha en el instante exacto, el aviso se pierde para siempre. Por eso `escuchar_y_reclamar` también
   recalcula, en cada vuelta, cuánto falta para la ventana pendiente más próxima y usa eso como tiempo de espera
   de `select()` (tope: `poll_fallback_seg`, 5 s por defecto) — el respaldo real que garantiza que nada se quede
   sin procesar, no un adorno.
4. **Conexión dedicada para escuchar.** La documentación de `psycopg2` advierte que PgBouncer en modo
   transacción rompe `LISTEN`; por eso `escuchar_y_reclamar` abre su propia conexión para eso, aparte del pool
   compartido. **Confirmado el 28-sep-2026** (variables reales del servicio Postgres en Railway, no
   documentación general): no hay PgBouncer. `DATABASE_URL` apunta directo a `postgres.railway.internal:5432`
   (puerto estándar, sin pooler) y no existe una `DATABASE_UNPOOLED_URL` — la que Railway agrega cuando sí hay
   pooling. Ya no aplicaba de todos modos: esta conexión es propia y dedicada, nunca del pool compartido.
5. **Reconexión con espera creciente, hasta 15 s.** Una fuente de terceros sobre este mismo problema en
   producción lo nombra así: "el error más común de LISTEN/NOTIFY en producción es no reconectar", porque la
   suscripción vive en la sesión y una conexión caída la olvida; hay que volver a pedir `LISTEN` desde cero, no
   solo reabrir la conexión. Un error que no sea de conexión (un bug real) se deja propagar, para no esconder la
   causa real detrás de un reintento infinito.
6. **`psycopg` v3 en todo `staff_bot_v2`, no solo en `escuchar_y_reclamar`** (verificado el 28-sep-2026, quote de
   la documentación oficial: "polling with SELECT 1 is out of fashion"). v3 trae `Connection.notifies(timeout=...)`,
   un generador nativo, en vez de armar el `select()` y vaciar `conn.notifies` a mano. Fijado a `>=3.2.10`: la
   3.2.4 corrigió que se perdieran avisos llegados entre el `LISTEN` y el primer `notifies()`, pero esa corrección
   trajo una fuga de memoria, arreglada hasta la 3.2.10 (ambas cosas confirmadas en el propio repositorio de
   `psycopg`). Decisión revisada el 28-sep-2026: la primera versión dejaba `esquema.py`/`dev.py`/el resto de este
   archivo en `psycopg2` "porque comparte el pool de conexiones de `db.py`, mientras el bot viejo siga vivo" — esa
   razón dejó de aplicar (Edgar: "no me importa el bot viejo, haz de cuenta que no existe"). `staff_bot_v2` ya no
   pide prestadas conexiones del `pool` de `db.py` en ninguna parte: `staff_bot_v2/dev.py` abre su propia conexión
   psycopg3 para todo excepto una sola llamada a `db.init_db()`, que sigue ahí no por compatibilidad con el bot
   viejo, sino porque esa función crea `tenants`/`vendedores` — identidad y facturación de la franquicia
   (documento 19, alcance), una tabla que el bot nuevo también necesita y que ya existe. Ese pool de `db.py` se
   cierra apenas se usa; no se conserva.

## Cola de fallidos
`marcar_fallido` suma un intento por mensaje y, al llegar a `MAX_INTENTOS` (3, mismo criterio que el resto del
diseño), marca `fallido_at` para revisión manual. No se reintenta solo ni desaparece (documento 05, estrategia
de errores).

## Lo que la prueba con Postgres dejó como lección, aplicada aquí
Al construir esto se encontraron dos bugs reales, ninguno del diseño:
1. **`db.py::init_db()` no era seguro de correr dos veces** contra una base ya migrada al esquema nuevo (un
   `ALTER` de una migración vieja truena si la tabla que toca ya cambió de forma). Se corrigió en `db.py` (PR
   #217) y `staff_bot_v2/dev.py::preparar_base_de_pruebas` ahora reinicia el esquema completo cada vez que se
   llama, para que las pruebas locales sean repetibles sin pasos manuales.
2. **Un hilo de escucha de una prueba anterior seguía vivo y competía por los mensajes de la prueba siguiente**,
   porque `escuchar_y_reclamar` no tenía forma de detenerse. Se agregó el parámetro `detener`.
3. **La primera versión no se reconectaba si la conexión se caía**, y despertaba con el aviso pero podía volver a
   dormirse el respaldo completo en vez de la ventana pendiente (medido con tiempos reales, no supuesto). Las
   pruebas de `escuchar_y_reclamar` tumban una conexión de verdad con `pg_terminate_backend` desde otra sesión, no
   solo revisan que el código "se vea" resiliente.

## De dónde sale
Oficial: `NOTIFY`/`LISTEN` de PostgreSQL (documentación oficial), documentación oficial de `psycopg` v3
(`Connection.notifies()`) y de `psycopg2` (gotchas del `select()` manual). Terceros: el patrón de ventana de cola,
el artículo de Inngest sobre debounce con Postgres, y la guía sobre reconexión de LISTEN/NOTIFY en producción.
Criterio propio: los valores de ventana (4s/12s, heredados del bot actual, ya probados en producción),
`MAX_INTENTOS=3`, el respaldo de sondeo en 5s, y el tope de reconexión en 15s.

**Verificado el 28-sep-2026** (ya no queda como pendiente): el punto 4, no hay PgBouncer en el Postgres de
Railway de este proyecto.
