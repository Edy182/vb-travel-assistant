# -*- coding: utf-8 -*-
"""Pruebas de recepcion.py. Como test_esquema.py, necesitan un Postgres real y
se saltan solas sin STAFF_BOT_DEV_DATABASE_URL. Las dos ultimas usan tiempos de
verdad (ventanas de 1 a 2 segundos): son las mas lentas de la suite, pero es lo
unico que prueba de verdad que el reloj se reinicia con cada mensaje."""
import os
import threading
import time

import psycopg2
import pytest

from staff_bot_v2 import recepcion

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL no configurada")


@pytest.fixture(scope="module")
def conn():
    from staff_bot_v2.dev import preparar_base_de_pruebas
    c = preparar_base_de_pruebas(DSN)
    yield c


@pytest.fixture(scope="module")
def tenant_id(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM tenants ORDER BY id LIMIT 1")
        return cur.fetchone()[0]


def _nuevo_vendedor(conn, tenant_id, whatsapp) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO vendedores (tenant_id, nombre, whatsapp) VALUES (%s, 'Vendedor de prueba', %s) RETURNING id",
            (tenant_id, whatsapp),
        )
        vendedor_id = cur.fetchone()[0]
    conn.commit()
    return vendedor_id


def test_recibir_mensaje_es_idempotente_por_sid(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5211000001")
    r1 = recepcion.recibir_mensaje(conn, tenant_id, vendedor_id, sid="X1", texto="hola")
    r2 = recepcion.recibir_mensaje(conn, tenant_id, vendedor_id, sid="X1", texto="hola")  # reintento del proveedor
    assert r1["ya_recibido"] is False and r1["id"] is not None
    assert r2["ya_recibido"] is True and r2["id"] is None
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM bandeja_entrada WHERE tenant_id=%s AND vendedor_id=%s", (tenant_id, vendedor_id))
        assert cur.fetchone()[0] == 1  # no se duplico


def test_una_rafaga_recien_llegada_no_se_reclama(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5211000002")
    recepcion.recibir_mensaje(conn, tenant_id, vendedor_id, sid="Y1", texto="hola", ventana_segundos=30)
    vencidas = recepcion.reclamar_rafagas_vencidas(conn)
    assert (tenant_id, vendedor_id) not in vencidas


def test_reclamar_lote_se_lleva_todo_en_orden_y_no_lo_repite(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5211000003")
    recepcion.recibir_mensaje(conn, tenant_id, vendedor_id, sid="Z1", texto="primero", ventana_segundos=-1)
    recepcion.recibir_mensaje(conn, tenant_id, vendedor_id, sid="Z2", texto="segundo", ventana_segundos=-1)
    lote = recepcion.reclamar_lote(conn, tenant_id, vendedor_id)
    assert [m["texto"] for m in lote] == ["primero", "segundo"]
    assert recepcion.reclamar_lote(conn, tenant_id, vendedor_id) == []  # ya no queda nada


def test_marcar_fallido_incrementa_intentos_y_marca_fallido_tras_el_tope(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5211000004")
    r = recepcion.recibir_mensaje(conn, tenant_id, vendedor_id, sid="W1", texto="x", ventana_segundos=-1)
    mensaje_id = r["id"]
    for _ in range(recepcion.MAX_INTENTOS - 1):
        recepcion.marcar_fallido(conn, mensaje_id, "fallo de prueba")
    with conn.cursor() as cur:
        cur.execute("SELECT intentos, fallido_at FROM bandeja_entrada WHERE id=%s", (mensaje_id,))
        intentos, fallido_at = cur.fetchone()
    assert intentos == recepcion.MAX_INTENTOS - 1 and fallido_at is None  # todavia no llega al tope

    recepcion.marcar_fallido(conn, mensaje_id, "fallo de prueba")
    with conn.cursor() as cur:
        cur.execute("SELECT intentos, fallido_at FROM bandeja_entrada WHERE id=%s", (mensaje_id,))
        intentos, fallido_at = cur.fetchone()
    assert intentos == recepcion.MAX_INTENTOS and fallido_at is not None
    recepcion.reclamar_rafagas_vencidas(conn)  # no dejar una rafaga vencida sin reclamar para la siguiente prueba


def test_escuchar_y_reclamar_procesa_por_notify_no_por_el_respaldo(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5211000005")
    recibidos = []
    senal = threading.Event()
    detener = threading.Event()
    hilo = threading.Thread(
        target=recepcion.escuchar_y_reclamar,
        # `l: recibidos.append(...)` guarda tambien `v` (vendedor_id): el proceso
        # real atiende a CUALQUIER vendedor, asi que la prueba busca lo suyo por
        # id en vez de asumir que lo primero en llegar es siempre lo propio (una
        # rafaga vieja y sin reclamar de otra prueba puede colarse primero).
        args=(DSN, lambda t, v, l: recibidos.append((time.perf_counter(), v, [m["texto"] for m in l]))),
        kwargs={"poll_fallback_seg": 30, "una_vez": False, "senal_listo": senal, "detener": detener},
        daemon=True,
    )
    hilo.start()
    try:
        assert senal.wait(timeout=10), "el LISTEN no se armo a tiempo"

        conn_msg = psycopg2.connect(DSN)
        t_envio = time.perf_counter()
        recepcion.recibir_mensaje(conn_msg, tenant_id, vendedor_id, sid="N1", texto="ping", ventana_segundos=1)

        mio = None
        for _ in range(100):
            mio = next((r for r in recibidos if r[1] == vendedor_id), None)
            if mio:
                break
            time.sleep(0.05)

        assert mio, "no proceso el mensaje de este vendedor en 5s"
        tardo = mio[0] - t_envio
        assert mio[2] == ["ping"]
        assert tardo < 3, f"tardo {tardo:.2f}s -- sospechosamente cerca del respaldo de 30s, quiza cayo al respaldo"
    finally:
        detener.set()
        hilo.join(timeout=2)


def test_escuchar_y_reclamar_junta_dos_mensajes_dentro_de_la_ventana(conn, tenant_id):
    # La ventana de COLA: el segundo mensaje reinicia el reloj y ambos llegan
    # juntos, no partidos en dos entregas (a diferencia de una ventana fija).
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5211000006")
    recibidos = []
    senal = threading.Event()
    detener = threading.Event()
    hilo = threading.Thread(
        target=recepcion.escuchar_y_reclamar,
        args=(DSN, lambda t, v, l: recibidos.append((time.perf_counter(), v, [m["texto"] for m in l]))),
        kwargs={"poll_fallback_seg": 30, "una_vez": False, "senal_listo": senal, "detener": detener},
        daemon=True,
    )
    hilo.start()
    try:
        assert senal.wait(timeout=10)

        conn_msg = psycopg2.connect(DSN)
        t0 = time.perf_counter()
        recepcion.recibir_mensaje(conn_msg, tenant_id, vendedor_id, sid="D1", texto="primero", ventana_segundos=2)
        time.sleep(1.0)
        recepcion.recibir_mensaje(conn_msg, tenant_id, vendedor_id, sid="D2", texto="segundo", ventana_segundos=2)

        mio = None
        for _ in range(100):
            mio = next((r for r in recibidos if r[1] == vendedor_id), None)
            if mio:
                break
            time.sleep(0.05)

        assert mio and mio[2] == ["primero", "segundo"]
        assert (mio[0] - t0) > 2.5  # si llega antes, no espero al segundo mensaje
    finally:
        detener.set()
        hilo.join(timeout=2)


def test_escuchar_y_reclamar_se_reconecta_si_la_conexion_se_cae(conn, tenant_id):
    # No basta con que el codigo "se vea" resiliente: se tumba la conexion de
    # verdad desde fuera (pg_terminate_backend, simulando un corte de red) y
    # se confirma que el proceso vuelve a escuchar solo, sin reiniciarlo a mano.
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5211000007")
    recibidos = []
    senal = threading.Event()
    detener = threading.Event()
    hilo = threading.Thread(
        target=recepcion.escuchar_y_reclamar,
        args=(DSN, lambda t, v, l: recibidos.append((time.perf_counter(), v, [m["texto"] for m in l]))),
        kwargs={"poll_fallback_seg": 3, "una_vez": False, "senal_listo": senal, "detener": detener},
        daemon=True,
    )
    hilo.start()
    try:
        assert senal.wait(timeout=10)
        time.sleep(0.3)

        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE state = 'idle' AND query ILIKE %s AND pid <> pg_backend_pid()",
                (f"LISTEN {recepcion.CANAL_NOTIFY}",),
            )
            tumbadas = cur.rowcount
        conn.commit()
        assert tumbadas >= 1, "no se encontro la conexion de escucha para tumbarla"

        time.sleep(2.0)  # el backoff de reconexion arranca en 1s

        conn_msg = psycopg2.connect(DSN)
        recepcion.recibir_mensaje(conn_msg, tenant_id, vendedor_id, sid="R1", texto="tras la caida", ventana_segundos=1)

        mio = None
        for _ in range(100):
            mio = next((r for r in recibidos if r[1] == vendedor_id), None)
            if mio:
                break
            time.sleep(0.1)
        assert mio, "no se reconecto ni proceso el mensaje despues de la caida"
        assert mio[2] == ["tras la caida"]
    finally:
        detener.set()
        hilo.join(timeout=3)
