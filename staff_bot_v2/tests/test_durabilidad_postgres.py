# -*- coding: utf-8 -*-
"""Corte 0, tarea 1 (documento 21): primer archivo del repo que importa `langgraph`
de verdad. Decisiones y fuentes en `docs/staff-bot/26-durabilidad-postgres.md`.

Dos grupos de pruebas:
- `STRICT_MSGPACK` (las dos primeras): no necesitan Postgres, corren siempre.
  Prueban un hallazgo de seguridad real (CVE-2026-28277), no una decision de
  diseno nuestra.
- El resto: necesitan `STAFF_BOT_DEV_DATABASE_URL`, igual que test_esquema.py y
  test_recepcion.py. Prueban pausa/reanudacion, `delete_thread`, el intento de
  schema dedicado y la latencia por modo de durabilidad -- con Postgres real,
  no con supuestos sobre como se comporta el checkpointer.
"""
import os
import subprocess
import sys
import time
from typing import TypedDict

import pytest

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark_db = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL no configurada")


# ---------------------------------------------------------------------------
# STRICT_MSGPACK: sin Postgres, siempre corren.
# ---------------------------------------------------------------------------

def test_strict_msgpack_bloquea_reconstruccion_de_tipo_no_registrado():
    """CVE-2026-28277 (GHSA-g48c-2wqr-h844): por default, el deserializador de
    LangGraph reconstruye CUALQUIER tipo Python que encuentre en un checkpoint
    -- `importlib.import_module(modulo)` + `Clase(**kwargs)` con el modulo y la
    clase que digan los BYTES guardados, no una lista fija. Si alguien con
    permiso de escritura en la tabla de checkpoints mete un modulo/clase que
    haga algo al construirse, se ejecuta solo. `LANGGRAPH_STRICT_MSGPACK=true`
    lo bloquea: en vez de reconstruir, devuelve el dict crudo.

    Prueba real, no supuesta: se serializa una instancia de
    `_objeto_no_seguro.ObjetoNoSeguro` (dataclass, para que
    `_msgpack_default` la trate como reconstruible -- jsonplus.py linea 489)
    y se deserializa dos veces con los mismos bytes: permisivo (default de la
    libreria) SI la reconstruye; estricto NO.
    """
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    from staff_bot_v2.tests._objeto_no_seguro import ObjetoNoSeguro

    permisivo = JsonPlusSerializer(allowed_msgpack_modules=True)  # default de la libreria si STRICT no esta prendido
    tipo, datos = permisivo.dumps_typed(ObjetoNoSeguro("original"))

    reconstruido = permisivo.loads_typed((tipo, datos))
    assert isinstance(reconstruido, ObjetoNoSeguro)  # el hueco: se importo y construyo la clase

    estricto = JsonPlusSerializer(allowed_msgpack_modules=None)  # lo que activa LANGGRAPH_STRICT_MSGPACK=true
    bloqueado = estricto.loads_typed((tipo, datos))
    assert not isinstance(bloqueado, ObjetoNoSeguro)  # nunca se importo el modulo ni se llamo al constructor
    assert bloqueado == {"marca": "original"}  # se quedo como dict crudo


def test_strict_msgpack_se_debe_fijar_antes_de_cualquier_import():
    """Gotcha real, no de este proyecto (issue abierto, langchain-ai/langgraph#7847,
    28-sep-2026): `STRICT_MSGPACK_ENABLED` se lee UNA vez, a nivel de modulo, en
    `langgraph/checkpoint/serde/_msgpack.py`:
        STRICT_MSGPACK_ENABLED = os.getenv("LANGGRAPH_STRICT_MSGPACK", "false")...
    Si algo en el proceso importa ese modulo (directa o transitivamente, p.ej. al
    importar `langgraph.checkpoint.postgres`) ANTES de que la app fije la
    variable de entorno, la proteccion queda apagada para el resto del proceso
    aunque la variable se fije despues. Por eso Railway debe traer
    `LANGGRAPH_STRICT_MSGPACK=true` como variable de entorno del SERVICIO, no
    fijarse dentro del codigo de staff_bot_v2 (que se importa despues de que
    otras dependencias ya pudieron haber tocado ese modulo).

    Se prueba con DOS subprocesos limpios (no se puede probar en este mismo
    proceso pytest: langgraph ya pudo haber sido importado por otro archivo de
    prueba antes que este, lo que envenenaria el resultado).
    """
    codigo_tarde = (
        "import langgraph.checkpoint.serde._msgpack as m\n"  # import PRIMERO
        "import os; os.environ['LANGGRAPH_STRICT_MSGPACK'] = 'true'\n"  # variable DESPUES: tarde
        "print(m.STRICT_MSGPACK_ENABLED)\n"
    )
    codigo_a_tiempo = (
        "import os; os.environ['LANGGRAPH_STRICT_MSGPACK'] = 'true'\n"  # variable PRIMERO
        "import langgraph.checkpoint.serde._msgpack as m\n"  # import DESPUES: a tiempo
        "print(m.STRICT_MSGPACK_ENABLED)\n"
    )
    r_tarde = subprocess.run([sys.executable, "-c", codigo_tarde], capture_output=True, text=True, timeout=30)
    r_a_tiempo = subprocess.run([sys.executable, "-c", codigo_a_tiempo], capture_output=True, text=True, timeout=30)

    assert r_tarde.stdout.strip() == "False", "si esto ya no es False, el bug de langgraph#7847 se corrigio -- revisar el doc 26"
    assert r_a_tiempo.stdout.strip() == "True"


# ---------------------------------------------------------------------------
# Con Postgres real.
# ---------------------------------------------------------------------------

class _Estado(TypedDict):
    texto: str
    confirmado: bool


def _grafo_con_subgrafo_y_pausa():
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    def pedir_confirmacion(estado: _Estado) -> dict:
        respuesta = interrupt({"pregunta": "confirmas", "texto": estado["texto"]})
        return {"confirmado": respuesta == "si"}

    sub = StateGraph(_Estado)
    sub.add_node("pedir_confirmacion", pedir_confirmacion)
    sub.add_edge(START, "pedir_confirmacion")
    sub.add_edge("pedir_confirmacion", END)
    subgrafo = sub.compile()

    padre = StateGraph(_Estado)
    padre.add_node("confirmar", subgrafo)  # subgrafo como nodo (documento 05)
    padre.add_edge(START, "confirmar")
    padre.add_edge("confirmar", END)
    return padre


@pytestmark_db
def test_pausa_dentro_de_subgrafo_se_reanuda_tras_reinicio_del_proceso():
    """El escenario exacto de la tarea 1 del documento 21: un mensaje deja al
    bot pausado DENTRO de un subgrafo (p.ej. `confirmar_antes_de_escribir`,
    documento 14), el proceso se reinicia (deploy, crash, lo que sea), y el
    siguiente mensaje del vendedor tiene que reanudar donde se quedo -- no
    perder el `interrupt` ni repetir el nodo ya hecho.

    "Reinicio del proceso" se simula con una conexion y un grafo compilado
    NUEVOS (nada de Python sobrevive), mismo `thread_id`: es lo mas cercano a
    un proceso distinto sin de verdad matar y levantar uno.
    """
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.types import Command

    config = {"configurable": {"thread_id": "prueba-pausa-reinicio"}}
    padre = _grafo_con_subgrafo_y_pausa()

    with PostgresSaver.from_conn_string(DSN) as saver:
        saver.setup()
        grafo = padre.compile(checkpointer=saver)
        pausado = grafo.invoke({"texto": "vuelo a cancun", "confirmado": False}, config)
    assert "__interrupt__" in pausado, "no se detuvo en el interrupt del subgrafo"

    # Conexion y grafo NUEVOS: nada del bloque de arriba sobrevive.
    with PostgresSaver.from_conn_string(DSN) as saver2:
        grafo2 = padre.compile(checkpointer=saver2)
        reanudado = grafo2.invoke(Command(resume="si"), config)
    assert reanudado["confirmado"] is True
    assert "__interrupt__" not in reanudado


@pytestmark_db
def test_delete_thread_borra_solo_ese_hilo_no_los_demas():
    """`delete_thread` (metodo oficial, `BaseCheckpointSaver`) es el "metodo de
    poda" de la tarea 1: borra TODOS los checkpoints de un hilo, de un golpe.
    No hay poda parcial por antiguedad en la libreria (confirmado en la
    documentacion oficial: sugiere un cron propio si algun dia hace falta) --
    eso queda fuera de corte 0, sin necesidad demostrada todavia
    (constitucion, principio 1)."""
    from langgraph.checkpoint.postgres import PostgresSaver

    from staff_bot_v2 import esquema

    with PostgresSaver.from_conn_string(DSN) as saver:
        saver.setup()

        def _contar(thread_id):
            with saver.conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM checkpoints WHERE thread_id = %s", (thread_id,))
                return cur.fetchone()["count"]

        grafo = _grafo_con_subgrafo_y_pausa().compile(checkpointer=saver)
        grafo.invoke({"texto": "a", "confirmado": False}, {"configurable": {"thread_id": "borrar-este"}})
        grafo.invoke({"texto": "b", "confirmado": False}, {"configurable": {"thread_id": "conservar-este"}})
        assert _contar("borrar-este") > 0
        assert _contar("conservar-este") > 0

        saver.delete_thread("borrar-este")

        assert _contar("borrar-este") == 0
        assert _contar("conservar-este") > 0  # no se llevo de encuentro al otro hilo


@pytestmark_db
def test_schema_dedicado_via_search_path_en_el_dsn():
    """El paquete de Python NO expone un parametro `schema=` (a diferencia del
    de JS -- issue abierto langchain-ai/langgraph#7345). La unica via es
    `options=-c search_path=...` en el DSN. Aqui SI funciona porque
    `PostgresSaver.from_conn_string` abre una conexion propia y dedicada, sin
    pool de por medio. `[NEEDS CLARIFICATION]`, igual que documento 25 punto 4:
    si Railway pone PgBouncer en modo transaccion delante de esta conexion, un
    parametro de arranque como `options` puede no llegar o no sobrevivir un
    cambio de conexion fisica -- no verificado en Railway. Por eso, hasta
    confirmarlo, la decision (documento 26) es dejar los checkpoints en
    `public`, junto con todo lo demas: no hay necesidad demostrada de aislarlos
    todavia (constitucion, principio 1). Esta prueba deja registrado que el
    mecanismo SI existe y SI funciona sin pool, para el dia que haga falta."""
    from langgraph.checkpoint.postgres import PostgresSaver

    dsn_con_schema = DSN + ("&" if "?" in DSN else "?") + "options=-c%20search_path%3Dlg_checkpoints_prueba%2Cpublic"

    with PostgresSaver.from_conn_string(DSN) as limpieza:
        limpieza.conn.execute("DROP SCHEMA IF EXISTS lg_checkpoints_prueba CASCADE")
        limpieza.conn.commit()

    with PostgresSaver.from_conn_string(dsn_con_schema) as saver:
        saver.conn.execute("CREATE SCHEMA IF NOT EXISTS lg_checkpoints_prueba")
        saver.conn.commit()
        saver.setup()
        grafo = _grafo_con_subgrafo_y_pausa().compile(checkpointer=saver)
        grafo.invoke({"texto": "x", "confirmado": False}, {"configurable": {"thread_id": "t-schema-dedicado"}})

        with saver.conn.cursor() as cur:
            # No basta con ver si la tabla 'checkpoints' existe en public -- ya
            # existe, la dejaron otras pruebas de este archivo con sus propios
            # hilos. Lo que prueba el aislamiento es si ESTE thread_id cayo ahi.
            cur.execute("SELECT count(*) FROM public.checkpoints WHERE thread_id = 't-schema-dedicado'")
            en_public = cur.fetchone()["count"]
            cur.execute("SELECT count(*) FROM lg_checkpoints_prueba.checkpoints WHERE thread_id = 't-schema-dedicado'")
            en_dedicado = cur.fetchone()["count"]

    assert en_public == 0, "el search_path del DSN no aislo las tablas de checkpoint de 'public'"
    assert en_dedicado > 0


@pytestmark_db
def test_latencia_por_modo_de_durabilidad():
    """Mide, no supone. La primera corrida (sin trabajo simulado en los nodos)
    dio 'async' y 'sync' practicamente iguales -- engañoso: 'async' solo gana
    cuando el SIGUIENTE paso tarda algo con que solapar la escritura del
    checkpoint, y en produccion ese paso casi siempre es una llamada a un
    modelo (decenas a cientos de ms), no una resta en memoria. Por eso cada
    nodo aqui duerme 80ms -- orden de magnitud real de un turno con Haiku,
    no un numero inventado para que salga bonito.

    Unica asercion dura: 'exit' es el mas rapido (escribe menos). El orden
    'async' <= 'sync' se imprime para que quede medido, pero no se exige con
    assert: con solo 15 turnos por modo el ruido de Docker en Windows puede
    voltearlo alguna corrida, y esta prueba no vale la pena hacerla flaky por
    eso -- el numero es para decidir con Edgar, no para bloquear CI.
    """
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.graph import END, START, StateGraph

    class _E(TypedDict):
        x: int

    def _nodo_lento(e):
        time.sleep(0.08)
        return {"x": e["x"] + 1}

    g = StateGraph(_E)
    g.add_node("a", _nodo_lento)
    g.add_node("b", _nodo_lento)
    g.add_edge(START, "a")
    g.add_edge("a", "b")
    g.add_edge("b", END)

    N = 15
    tiempos = {}
    with PostgresSaver.from_conn_string(DSN) as saver:
        saver.setup()
        grafo = g.compile(checkpointer=saver)
        for modo in ("exit", "async", "sync"):
            t0 = time.perf_counter()
            for i in range(N):
                grafo.invoke({"x": 0}, {"configurable": {"thread_id": f"t-lat-{modo}-{i}"}}, durability=modo)
            tiempos[modo] = (time.perf_counter() - t0) / N

    print("\nlatencia por turno (2 nodos de 80ms simulados cada uno):")
    for modo, seg in tiempos.items():
        print(f"  {modo}: {seg * 1000:.1f} ms")

    assert tiempos["exit"] < tiempos["sync"], "exit deberia ser el modo mas barato; revisar si algo cambio en la libreria"
