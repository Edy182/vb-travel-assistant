# -*- coding: utf-8 -*-
"""Pruebas de costo_mensajes.py. Como test_gasto.py, necesitan un Postgres
real y se saltan solas sin STAFF_BOT_DEV_DATABASE_URL. $0: no llaman a
Twilio ni a ningun modelo, solo insertan filas como lo haria recepcion.py y
envio.py de verdad."""
import os

import pytest
from pydantic import BaseModel

from staff_bot_v2 import costo_mensajes, envio, gasto, modelo, recepcion

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL no configurada")


class _RespuestaDePrueba(BaseModel):
    numero: int


class _AdaptadorFalso:
    proveedor = "falso"
    modelo = "falso-1"

    def llamar(self, *, sistema, usuario, esquema, temperatura=0.0, max_tokens=1024):
        return modelo.ResultadoLlamada(
            salida=_RespuestaDePrueba(numero=1), proveedor=self.proveedor, modelo=self.modelo,
            tokens_entrada=10, tokens_salida=5, costo_usd=0.03, latencia_seg=0.01, intentos=1,
        )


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


def test_mensajes_hoy_cuenta_entrantes_y_solo_lo_que_de_verdad_se_mando(conn, tenant_id):
    vendedor_id = _nuevo_vendedor(conn, tenant_id, "5213000001")

    antes = costo_mensajes.mensajes_hoy(conn, tenant_id)

    recepcion.recibir_mensaje(conn, tenant_id, vendedor_id, sid="CM1", texto="hola")
    recepcion.recibir_mensaje(conn, tenant_id, vendedor_id, sid="CM2", texto="hola otra vez")

    r1 = envio.encolar_mensaje(conn, tenant_id, vendedor_id, "+5215500000000", "texto", {"texto": "a"}, clave="CS1")
    envio.marcar_enviado(conn, r1["id"], "SID-A")  # SI se mando: cuenta
    r2 = envio.encolar_mensaje(conn, tenant_id, vendedor_id, "+5215500000000", "texto", {"texto": "b"}, clave="CS2")
    # r2 se queda en 'pendiente' a proposito: nunca se le llama marcar_enviado

    despues = costo_mensajes.mensajes_hoy(conn, tenant_id)
    assert despues[0] == antes[0] + 2  # las 2 entrantes
    assert despues[1] == antes[1] + 1  # solo la que SI se marco enviada


def test_costo_twilio_hoy_es_el_conteo_por_el_precio_fijo(conn, tenant_id):
    entrantes, salientes = costo_mensajes.mensajes_hoy(conn, tenant_id)
    costo = costo_mensajes.costo_twilio_hoy(conn, tenant_id)
    assert costo == pytest.approx((entrantes + salientes) * 0.005)


def test_resumen_gasto_hoy_junta_llm_y_twilio(conn, tenant_id):
    gasto.registrar_llamada(conn, tenant_id, "prueba_nodo",
                             modelo.llamar_modelo(_AdaptadorFalso(), sistema="s", usuario="u", esquema=_RespuestaDePrueba))
    resumen = costo_mensajes.resumen_gasto_hoy(conn, tenant_id)
    assert resumen["costo_total_usd"] == pytest.approx(resumen["costo_twilio_usd"] + resumen["costo_llm_usd"])
    assert resumen["costo_llm_usd"] >= 0.03  # al menos la que se acaba de registrar aqui
