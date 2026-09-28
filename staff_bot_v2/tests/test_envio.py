# -*- coding: utf-8 -*-
"""Pruebas de envio.py. Como test_recepcion.py, necesitan un Postgres real y se
saltan solas sin STAFF_BOT_DEV_DATABASE_URL. Usan un proveedor FALSO, nunca
Twilio real: automatizadas, no deben costar dinero ni depender de credenciales
de una franquicia de prueba que no existe."""
import os
import threading
import time

import psycopg
import pytest

from staff_bot_v2 import envio

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL no configurada")


class ProveedorFalso:
    """Cumple `envio.ProveedorEnvio`. `fallar_en` son textos que, si aparecen
    en el cuerpo del mensaje, hacen que `enviar` lance una excepcion -- para
    probar la cola de fallidos sin tocar Twilio."""

    def __init__(self, fallar_en=()):
        self.enviados = []
        self.fallar_en = set(fallar_en)

    def enviar(self, mensaje: dict) -> str:
        texto = (mensaje["cuerpo"] or {}).get("texto", "")
        if texto in self.fallar_en:
            raise RuntimeError(f"fallo simulado para: {texto}")
        self.enviados.append(texto)
        return f"FAKE-{mensaje['id']}"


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


def test_encolar_mensaje_es_idempotente_por_clave(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5212000001")
    r1 = envio.encolar_mensaje(conn, tenant_id, vendedor_id, "+5215500000000", "texto",
                                {"texto": "hola"}, clave="E1")
    r2 = envio.encolar_mensaje(conn, tenant_id, vendedor_id, "+5215500000000", "texto",
                                {"texto": "hola"}, clave="E1")  # reintento del que lo escribio
    assert r1["ya_encolado"] is False and r1["id"] is not None
    assert r2["ya_encolado"] is True and r2["id"] is None
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM bandeja_salida WHERE tenant_id=%s AND vendedor_id=%s", (tenant_id, vendedor_id))
        assert cur.fetchone()[0] == 1


def test_reclamar_lote_salida_se_lleva_todo_en_orden_y_no_lo_repite(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5212000002")
    envio.encolar_mensaje(conn, tenant_id, vendedor_id, "+5215500000000", "texto", {"texto": "segundo"}, orden=2, clave="O2")
    envio.encolar_mensaje(conn, tenant_id, vendedor_id, "+5215500000000", "texto", {"texto": "primero"}, orden=1, clave="O1")
    lote = envio.reclamar_lote_salida(conn, tenant_id, vendedor_id)
    assert [m["cuerpo"]["texto"] for m in lote] == ["primero", "segundo"]  # por `orden`, no por llegada
    assert envio.reclamar_lote_salida(conn, tenant_id, vendedor_id) == []  # ya se fueron a 'enviando'


def test_marcar_fallido_envio_da_retroceso_y_marca_fallido_tras_el_tope(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5212000003")
    r = envio.encolar_mensaje(conn, tenant_id, vendedor_id, "+5215500000000", "texto", {"texto": "x"}, clave="F1")
    mensaje_id = r["id"]
    envio.reclamar_lote_salida(conn, tenant_id, vendedor_id)  # pasa a 'enviando', como lo haria escuchar_y_enviar

    envio.marcar_fallido_envio(conn, mensaje_id, "fallo de prueba")
    with conn.cursor() as cur:
        cur.execute("SELECT estado, intentos, disponible_en > now() AS en_el_futuro FROM bandeja_salida WHERE id=%s", (mensaje_id,))
        estado, intentos, en_el_futuro = cur.fetchone()
    assert (estado, intentos, en_el_futuro) == ("pendiente", 1, True)  # vuelve a intentarse, pero no ya mismo

    # Global, no solo de este vendedor -- otras pruebas del archivo dejan sus
    # propios mensajes pendientes a proposito. Lo que se prueba es que ESTE
    # par no aparezca como listo mientras el retroceso no venza.
    assert (tenant_id, vendedor_id) not in envio.destinos_con_pendientes(conn)

    for _ in range(envio.MAX_INTENTOS - 1):
        envio.marcar_fallido_envio(conn, mensaje_id, "fallo de prueba")
    with conn.cursor() as cur:
        cur.execute("SELECT estado, intentos FROM bandeja_salida WHERE id=%s", (mensaje_id,))
        estado, intentos = cur.fetchone()
    assert estado == "fallido" and intentos == envio.MAX_INTENTOS


def test_procesar_lote_salida_no_manda_fuera_de_orden_si_uno_falla(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5212000004")
    envio.encolar_mensaje(conn, tenant_id, vendedor_id, "+5215500000000", "texto", {"texto": "uno"}, orden=1, clave="P1")
    envio.encolar_mensaje(conn, tenant_id, vendedor_id, "+5215500000000", "texto", {"texto": "dos"}, orden=2, clave="P2")
    envio.encolar_mensaje(conn, tenant_id, vendedor_id, "+5215500000000", "texto", {"texto": "tres"}, orden=3, clave="P3")
    lote = envio.reclamar_lote_salida(conn, tenant_id, vendedor_id)

    proveedor = ProveedorFalso(fallar_en={"dos"})
    envio.procesar_lote_salida(tenant_id, vendedor_id, lote, proveedor, conn)

    assert proveedor.enviados == ["uno"]  # "tres" NUNCA se manda antes de resolver "dos"
    with conn.cursor() as cur:
        cur.execute(
            "SELECT cuerpo->>'texto', estado FROM bandeja_salida WHERE tenant_id=%s AND vendedor_id=%s ORDER BY orden",
            (tenant_id, vendedor_id),
        )
        filas = dict(cur.fetchall())
    assert filas["uno"] == "enviado"
    assert filas["dos"] == "pendiente"  # con retroceso, se reintenta
    assert filas["tres"] == "pendiente"  # NO se quedo atorado en 'enviando'


def test_escuchar_y_enviar_procesa_por_notify_no_por_el_respaldo(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5212000005")
    proveedor = ProveedorFalso()
    senal = threading.Event()
    detener = threading.Event()
    hilo = threading.Thread(
        target=envio.escuchar_y_enviar,
        args=(DSN, proveedor),
        kwargs={"poll_fallback_seg": 30, "una_vez": False, "senal_listo": senal, "detener": detener},
        daemon=True,
    )
    hilo.start()
    try:
        assert senal.wait(timeout=10), "el LISTEN no se armo a tiempo"

        conn_msg = psycopg.connect(DSN)
        t0 = time.perf_counter()
        envio.encolar_mensaje(conn_msg, tenant_id, vendedor_id, "+5215500000000", "texto",
                               {"texto": "ping-salida"}, clave="N1")

        for _ in range(100):
            if "ping-salida" in proveedor.enviados:
                break
            time.sleep(0.05)

        assert "ping-salida" in proveedor.enviados, "no se proceso en 5s"
        tardo = time.perf_counter() - t0
        assert tardo < 3, f"tardo {tardo:.2f}s -- sospechosamente cerca del respaldo de 30s, quiza cayo al respaldo"
    finally:
        detener.set()
        hilo.join(timeout=2)


def test_escuchar_y_enviar_se_reconecta_si_la_conexion_se_cae(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5212000006")
    proveedor = ProveedorFalso()
    senal = threading.Event()
    detener = threading.Event()
    hilo = threading.Thread(
        target=envio.escuchar_y_enviar,
        args=(DSN, proveedor),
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
                (f"LISTEN {envio.CANAL_NOTIFY}",),
            )
            tumbadas = cur.rowcount
        conn.commit()
        assert tumbadas >= 1, "no se encontro la conexion de escucha para tumbarla"

        time.sleep(2.0)

        conn_msg = psycopg.connect(DSN)
        envio.encolar_mensaje(conn_msg, tenant_id, vendedor_id, "+5215500000000", "texto",
                               {"texto": "tras-la-caida"}, clave="R1")

        for _ in range(100):
            if "tras-la-caida" in proveedor.enviados:
                break
            time.sleep(0.1)
        assert "tras-la-caida" in proveedor.enviados, "no se reconecto ni proceso tras la caida"
    finally:
        detener.set()
        hilo.join(timeout=3)
