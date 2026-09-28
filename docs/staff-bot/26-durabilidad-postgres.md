# Durabilidad con Postgres: checkpointer, seguridad y latencia (28-sep-2026)

Documento 21, corte 0, tarea 1. Primer archivo del repo que importa `langgraph` de verdad
(`staff_bot_v2/tests/test_durabilidad_postgres.py`). Las decisiones marcadas como propuesta
las resolvió Claude por delegación de Edgar; se pueden revertir.

## Qué se necesitaba decidir
La tarea 1 pedía cuatro cosas contra Postgres real: pausar dentro de un subgrafo y reanudar
tras reiniciar el proceso, medir la latencia por modo de durabilidad, probar un `search_path`
propio y probar `LANGGRAPH_STRICT_MSGPACK`. Las cuatro se probaron contra el Postgres de
Docker, no solo se leyó la documentación.

## Hallazgo de seguridad (no es una decisión de diseño nuestra)
`LANGGRAPH_STRICT_MSGPACK` no es una opción de afinación: es la mitigación de una
vulnerabilidad real, [CVE-2026-28277 / GHSA-g48c-2wqr-h844](https://github.com/langchain-ai/langgraph/security/advisories/GHSA-g48c-2wqr-h844).
Por default, el deserializador de checkpoints de LangGraph reconstruye **cualquier** tipo
Python que encuentre en los bytes guardados: `importlib.import_module(modulo)` seguido de
`Clase(**kwargs)`, con el módulo y la clase que digan los datos, no una lista fija de tipos
esperados (confirmado leyendo `jsonplus.py` de la versión instalada, línea 489 en adelante).
Quien tenga permiso de escritura en la tabla `checkpoints` puede hacer que el proceso importe
y construya lo que quiera.

- **Corregido en LangGraph 1.0.10.** La protección **no queda prendida sola** ni en la versión
  corregida: hay que fijar `LANGGRAPH_STRICT_MSGPACK=true` (o pasar `allowed_msgpack_modules`
  explícito). Probado en este repo (`test_strict_msgpack_bloquea_reconstruccion_de_tipo_no_registrado`):
  con la bandera apagada, una clase de prueba se reconstruye de verdad; con la bandera prendida,
  el deserializador devuelve el dict crudo y nunca importa el módulo.
- **Gotcha real, todavía sin corregir** ([issue #7847](https://github.com/langchain-ai/langgraph/issues/7847),
  abierto al 28-sep-2026): la bandera se lee **una sola vez, a nivel de módulo**, en
  `langgraph/checkpoint/serde/_msgpack.py` (`STRICT_MSGPACK_ENABLED = os.getenv(...)`, verificado
  leyendo el archivo instalado). Si algo en el proceso importa ese módulo — directa o
  transitivamente, por ejemplo al importar `langgraph.checkpoint.postgres` — antes de que la app
  fije la variable, la protección queda apagada para el resto del proceso aunque la variable se
  fije después. Probado con dos subprocesos limpios
  (`test_strict_msgpack_se_debe_fijar_antes_de_cualquier_import`): import-antes-que-variable da
  `False`; variable-antes-que-import da `True`.
  **Consecuencia práctica:** `LANGGRAPH_STRICT_MSGPACK=true` va como variable de entorno del
  **servicio en Railway**, no fijada dentro del código de `staff_bot_v2` — para cuando el código
  de la app se importa, otra dependencia ya pudo haber tocado ese módulo primero.

## Pausa dentro de un subgrafo, reanudar tras "reiniciar" el proceso
Probado (`test_pausa_dentro_de_subgrafo_se_reanuda_tras_reinicio_del_proceso`): un subgrafo
compilado como nodo del grafo padre, con un `interrupt()` adentro (el patrón de
`confirmar_antes_de_escribir`, documento 14). Se invoca, se pausa, se cierra la conexión y se
tira el objeto del grafo. Con una conexión y un grafo compilados **de cero** (lo más parecido a
un proceso distinto sin matar uno de verdad) y el mismo `thread_id`, `Command(resume=...)`
retoma exactamente donde se quedó, dentro del subgrafo. Funciona porque el estado vive en
Postgres por `thread_id`, no en memoria del proceso — es la garantía que hacía falta confirmar,
no solo asumir.

## Modo de durabilidad
Tres modos, oficiales: `exit` (solo escribe al salir del grafo — por error, por completar, o
por un `interrupt`), `async` (escribe en paralelo al siguiente paso), `sync` (escribe antes de
seguir). Medido con Postgres real, 15 turnos por modo, dos nodos por turno:

| Modo | Nodos instantáneos | Nodos con 80ms simulados (orden real de una llamada a Haiku) |
|---|---|---|
| `exit` | 49.6 ms/turno | 211.3 ms/turno |
| `async` | 326.7 ms/turno | 323.8 ms/turno |
| `sync` | 327.8 ms/turno | 486.9 ms/turno |

La primera corrida (nodos instantáneos) daba `async` y `sync` prácticamente iguales — **engañoso**:
`async` solo gana cuando el paso siguiente tarda algo con qué solapar la escritura del checkpoint,
y sin ese trabajo no hay nada que solapar. Con 80ms simulados por nodo (una llamada a modelo real,
no una resta en memoria) se ve la diferencia real: `async` le ahorra ~163ms/turno a `sync`.

**Decisión (propuesta):** `durability="async"` por default en todos los nodos — es el default de
producción documentado oficialmente y aquí se mide barato frente a `sync`. `exit` queda reservado
para nodos de solo lectura sin riesgo si se pierden (p.ej. `consultar`, documento 07): no hay nada
que perder si el proceso muere a medio camino de una consulta. `sync` no se usa en corte 0: no hay
todavía un nodo cuyo costo de perder un paso intermedio (no el turno completo, un paso) justifique
pagar el doble de latencia sobre `async` — se revisita si algún nodo de dinero (confirmar un pago,
por ejemplo) lo pide con datos, no por precaución genérica.

## `search_path` propio: funciona, pero no se usa todavía
El paquete de **Python** no expone un parámetro `schema=` como el de JS (issue abierto,
[langchain-ai/langgraph#7345](https://github.com/langchain-ai/langgraph/issues/7345)). La única
vía es `options=-c search_path=...` en el DSN. Probado
(`test_schema_dedicado_via_search_path_en_el_dsn`): funciona limpio — las tablas de checkpoint
quedan solo en el schema dedicado, nada se cuela a `public`.

Funciona **porque `PostgresSaver.from_conn_string` abre su propia conexión dedicada, sin pool**.
**Confirmado el 28-sep-2026** (mismo punto del documento 25, ya cerrado): no hay PgBouncer en el
Postgres de Railway de este proyecto (`DATABASE_URL` apunta directo a `postgres.railway.internal:5432`,
sin `DATABASE_UNPOOLED_URL`), así que el riesgo que motivaba esperar no existe. Aun así, **la decisión
no cambia**: los checkpoints se quedan en `public`, junto con todo lo demás. No hay necesidad
demostrada de aislarlos (constitución, principio 1) — antes era "no lo hacemos porque no sabemos si es
seguro", ahora es "no lo hacemos porque no hace falta". La prueba (`test_schema_dedicado_via_search_path_en_el_dsn`)
queda para el día que sí haga falta, y con Railway sin PgBouncer confirmado, en ese día `options=` en el
DSN basta — no habría que resolver nada más antes.

## Método de poda
`delete_thread(thread_id)` / `adelete_thread(thread_id)` (oficial, `BaseCheckpointSaver`): borra
TODOS los checkpoints de un hilo de un golpe. Probado
(`test_delete_thread_borra_solo_ese_hilo_no_los_demas`): borra el hilo pedido y no toca otros.
No existe poda parcial por antigüedad en la librería — la documentación oficial sugiere un cron
propio si algún día hace falta. Queda fuera de corte 0: sin necesidad demostrada todavía
(constitución, principio 1); se retoma si el tamaño de la tabla de checkpoints se vuelve un
problema medido, no antes.

## Versiones
`langgraph>=1.0.10` (piso de la corrección del CVE, probado con 1.2.12),
`langgraph-checkpoint-postgres>=3.0.0` (probado con 3.1.2).

## De dónde sale
Oficial: el advisory de seguridad de GitHub (CVE-2026-28277), el código fuente instalado de
`langgraph-checkpoint` (`jsonplus.py`, `_msgpack.py` — leído directo, no solo la documentación),
la documentación de LangGraph sobre modos de durabilidad y checkpointers, y el README de
`langgraph-checkpoint`. Terceros: el issue abierto #7847 (el gotcha de orden de import) y el
issue abierto #7345 (falta de `schema=` en el paquete de Python), ambos de
`langchain-ai/langgraph`. Criterio propio: qué modo de durabilidad usar por default, los 80ms
simulados por nodo en el benchmark, y la decisión de no aislar el schema todavía.

**Verificado el 28-sep-2026** (ya no queda como pendiente): no hay PgBouncer en Railway (mismo punto
que documento 25, ya cerrado ahí).
