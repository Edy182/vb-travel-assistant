# -*- coding: utf-8 -*-
"""Pruebas de gasto.py. Como test_esquema.py, necesitan un Postgres real y se
saltan solas sin STAFF_BOT_DEV_DATABASE_URL. Ninguna llama a un modelo de
verdad -- ni siquiera las de tope de proveedor, que construyen la excepcion
real del SDK a mano en vez de gastar dinero para provocarla."""
import os

import pytest
from pydantic import BaseModel

from staff_bot_v2 import gasto, modelo

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL no configurada")


class _RespuestaDePrueba(BaseModel):
    numero: int


class _AdaptadorFalso:
    proveedor = "falso"
    modelo = "falso-1"

    def __init__(self, costo_usd=0.01, lanzar=None):
        self._costo_usd = costo_usd
        self._lanzar = lanzar

    def llamar(self, *, sistema, usuario, esquema, temperatura=0.0, max_tokens=1024):
        if self._lanzar is not None:
            raise self._lanzar
        return modelo.ResultadoLlamada(
            salida=_RespuestaDePrueba(numero=1), proveedor=self.proveedor, modelo=self.modelo,
            tokens_entrada=100, tokens_salida=50, costo_usd=self._costo_usd,
            latencia_seg=0.01, intentos=1,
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


def test_registrar_llamada_y_gasto_hoy_suman_lo_mismo(conn, tenant_id):
    adaptador = _AdaptadorFalso(costo_usd=0.05)
    resultado = modelo.llamar_modelo(adaptador, sistema="s", usuario="u", esquema=_RespuestaDePrueba)
    antes = gasto.gasto_hoy(conn, tenant_id)
    gasto.registrar_llamada(conn, tenant_id, "prueba_nodo", resultado)
    despues = gasto.gasto_hoy(conn, tenant_id)
    assert despues == pytest.approx(antes + 0.05)


def test_verificar_presupuesto_no_lanza_sin_tope_puesto(conn, tenant_id):
    with conn.cursor() as cur:
        cur.execute("UPDATE tenants SET presupuesto_diario_usd = NULL, presupuesto_mensual_usd = NULL WHERE id = %s", (tenant_id,))
    conn.commit()
    gasto.verificar_presupuesto(conn, tenant_id)  # no debe lanzar nada


def test_verificar_presupuesto_lanza_al_alcanzar_el_tope_diario(conn, tenant_id):
    with conn.cursor() as cur:
        cur.execute("UPDATE tenants SET presupuesto_diario_usd = 0.01, presupuesto_mensual_usd = NULL WHERE id = %s", (tenant_id,))
    conn.commit()
    # ya hay mas de $0.01 gastado hoy por la prueba anterior de este archivo
    with pytest.raises(gasto.PresupuestoExcedido):
        gasto.verificar_presupuesto(conn, tenant_id)
    with conn.cursor() as cur:
        cur.execute("UPDATE tenants SET presupuesto_diario_usd = NULL WHERE id = %s", (tenant_id,))  # limpia para las siguientes pruebas del archivo
    conn.commit()


def test_llamar_modelo_con_gasto_no_llama_si_el_presupuesto_ya_se_alcanzo(conn, tenant_id):
    with conn.cursor() as cur:
        cur.execute("UPDATE tenants SET presupuesto_diario_usd = 0.0000001 WHERE id = %s", (tenant_id,))
    conn.commit()
    adaptador = _AdaptadorFalso()
    with pytest.raises(gasto.PresupuestoExcedido):
        gasto.llamar_modelo_con_gasto(conn, tenant_id, "prueba_nodo", adaptador,
                                       sistema="s", usuario="u", esquema=_RespuestaDePrueba)
    with conn.cursor() as cur:
        cur.execute("UPDATE tenants SET presupuesto_diario_usd = NULL WHERE id = %s", (tenant_id,))
    conn.commit()


def test_llamar_modelo_con_gasto_registra_la_traza_si_pasa(conn, tenant_id):
    adaptador = _AdaptadorFalso(costo_usd=0.02)
    antes = gasto.gasto_hoy(conn, tenant_id)
    gasto.llamar_modelo_con_gasto(conn, tenant_id, "prueba_nodo", adaptador,
                                   sistema="s", usuario="u", esquema=_RespuestaDePrueba)
    despues = gasto.gasto_hoy(conn, tenant_id)
    assert despues == pytest.approx(antes + 0.02)


def test_es_tope_del_proveedor_distingue_rate_limit_de_anthropic_de_otro_error():
    # Se construye la excepcion REAL del SDK a mano (misma clase que lanzaria
    # una llamada de verdad), no un mock generico -- para probar la jerarquia
    # tipada real, sin gastar dinero para provocar un 429/400 de verdad.
    import httpx2
    import anthropic

    peticion = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    respuesta_429 = httpx2.Response(429, request=peticion)
    error_de_tope = anthropic.RateLimitError("limite alcanzado", response=respuesta_429, body=None)
    assert gasto._es_tope_del_proveedor("anthropic", error_de_tope) is True

    assert gasto._es_tope_del_proveedor("anthropic", ValueError("otra cosa")) is False
    assert gasto._es_tope_del_proveedor("openai", error_de_tope) is False  # sin verificar todavia, documento 30


def test_llamar_modelo_con_gasto_relanza_como_error_de_tope_del_proveedor(conn, tenant_id):
    import httpx2
    import anthropic

    peticion = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    respuesta_400 = httpx2.Response(400, request=peticion)
    error_real = anthropic.BadRequestError("You have reached your specified workspace API usage limits.",
                                            response=respuesta_400, body=None)

    class _AdaptadorQueRechazaPorTope(_AdaptadorFalso):
        proveedor = "anthropic"

        def llamar(self, **kwargs):
            raise error_real

    with pytest.raises(gasto.ErrorTopeDelProveedor) as exc_info:
        gasto.llamar_modelo_con_gasto(conn, tenant_id, "prueba_nodo", _AdaptadorQueRechazaPorTope(),
                                       sistema="s", usuario="u", esquema=_RespuestaDePrueba)
    assert exc_info.value.original is error_real
