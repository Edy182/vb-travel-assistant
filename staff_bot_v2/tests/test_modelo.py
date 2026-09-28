# -*- coding: utf-8 -*-
"""Pruebas de modelo.py. Dos grupos:

- Con un adaptador FALSO (siempre, $0, prueban `llamar_modelo` en si: el
  reintento y el error final).
- Con los proveedores REALES (Anthropic, OpenAI, Google) -- estas SI cuestan
  centavos de verdad, y se saltan solas salvo que se pida explicitamente con
  STAFF_BOT_PROBAR_MODELOS=1 (disciplina de gasto: no se corren en cada
  `pytest` de rutina, igual que `--real` en evals/crm). Cada una se salta
  aparte si a esa clave especifica le falta la variable de entorno.
"""
import os

import pytest
from pydantic import BaseModel

from staff_bot_v2 import modelo

PROBAR_MODELOS_DE_VERDAD = os.environ.get("STAFF_BOT_PROBAR_MODELOS") == "1"


class _RespuestaDePrueba(BaseModel):
    numero: int
    texto: str


class _AdaptadorFalso:
    """Cumple `modelo.AdaptadorProveedor`. `respuestas` es una lista, en
    orden, de instancias de BaseModel (exito) o excepciones (para simular un
    fallo de validacion) que se devuelven una por cada llamada a `llamar`."""
    proveedor = "falso"
    modelo = "falso-1"

    def __init__(self, respuestas):
        self._respuestas = iter(respuestas)

    def llamar(self, *, sistema, usuario, esquema, temperatura=0.0, max_tokens=1024):
        item = next(self._respuestas)
        if isinstance(item, Exception):
            raise item
        return modelo.ResultadoLlamada(
            salida=item, proveedor=self.proveedor, modelo=self.modelo,
            tokens_entrada=10, tokens_salida=5, costo_usd=0.0, latencia_seg=0.001, intentos=1,
        )


def test_adaptadores_se_construyen_con_langsmith_envuelto_sin_llamar_a_nadie():
    """$0: no llama a ningun proveedor, solo construye. Existe porque
    `wrap_anthropic` de langsmith 0.14.1 truena de verdad contra `anthropic`
    1.8.0 si no se le pone el parche de `_SinCompletions` (documento 31) --
    esta prueba es la que atrapa si una version futura de cualquiera de los
    dos vuelve a romper esa combinacion."""
    modelo.AdaptadorAnthropic(api_key="clave-de-prueba-no-se-usa")
    modelo.AdaptadorOpenAI(api_key="clave-de-prueba-no-se-usa")
    modelo.AdaptadorGoogle(api_key="clave-de-prueba-no-se-usa")


def test_costo_usd_calcula_por_millon_de_tokens():
    # Haiku 4.5: $1/$5 por millon (documento 29). 1000 tokens de entrada y
    # 1000 de salida -> (1000*1 + 1000*5) / 1_000_000 = 0.006
    costo = modelo._costo_usd("anthropic", "claude-haiku-4-5-20251001", 1000, 1000)
    assert costo == pytest.approx(0.006)


def test_llamar_modelo_reintenta_una_vez_si_la_salida_no_cumple_el_esquema():
    ok = _RespuestaDePrueba(numero=1, texto="bien")
    adaptador = _AdaptadorFalso([modelo.ErrorSalidaInvalida("primera vez mal"), ok])
    resultado = modelo.llamar_modelo(adaptador, sistema="s", usuario="u", esquema=_RespuestaDePrueba)
    assert resultado.salida == ok
    assert resultado.intentos == 2  # fallo una vez, funciono en el reintento


def test_llamar_modelo_lanza_error_tras_agotar_reintentos():
    adaptador = _AdaptadorFalso([
        modelo.ErrorSalidaInvalida("mal"), modelo.ErrorSalidaInvalida("mal otra vez"),
    ])
    with pytest.raises(modelo.ErrorSalidaInvalida):
        modelo.llamar_modelo(adaptador, sistema="s", usuario="u", esquema=_RespuestaDePrueba, reintentos=1)


# ---------------------------------------------------------------------------
# Proveedores reales. STAFF_BOT_PROBAR_MODELOS=1, y la clave de cada uno.
# ---------------------------------------------------------------------------

_SISTEMA_PRUEBA = "Respondes solo con el JSON pedido, nada mas."
_USUARIO_PRUEBA = "Responde con numero=42 y texto='listo'."


def _validar_llamada_real(resultado: modelo.ResultadoLlamada):
    assert isinstance(resultado.salida, _RespuestaDePrueba)
    assert resultado.salida.numero == 42
    assert resultado.tokens_entrada > 0 and resultado.tokens_salida > 0
    assert resultado.costo_usd > 0
    assert resultado.latencia_seg > 0


@pytest.mark.skipif(not PROBAR_MODELOS_DE_VERDAD, reason="STAFF_BOT_PROBAR_MODELOS=1 no esta puesto (cuesta dinero de verdad)")
@pytest.mark.skipif(not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY no configurada")
def test_adaptador_anthropic_llamada_real():
    adaptador = modelo.AdaptadorAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    resultado = modelo.llamar_modelo(adaptador, sistema=_SISTEMA_PRUEBA, usuario=_USUARIO_PRUEBA,
                                      esquema=_RespuestaDePrueba)
    _validar_llamada_real(resultado)


@pytest.mark.skipif(not PROBAR_MODELOS_DE_VERDAD, reason="STAFF_BOT_PROBAR_MODELOS=1 no esta puesto (cuesta dinero de verdad)")
@pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="OPENAI_API_KEY no configurada")
def test_adaptador_openai_llamada_real():
    adaptador = modelo.AdaptadorOpenAI(api_key=os.environ["OPENAI_API_KEY"])
    resultado = modelo.llamar_modelo(adaptador, sistema=_SISTEMA_PRUEBA, usuario=_USUARIO_PRUEBA,
                                      esquema=_RespuestaDePrueba)
    _validar_llamada_real(resultado)


@pytest.mark.skipif(not PROBAR_MODELOS_DE_VERDAD, reason="STAFF_BOT_PROBAR_MODELOS=1 no esta puesto (cuesta dinero de verdad)")
@pytest.mark.skipif(not os.environ.get("GOOGLE_API_KEY"), reason="GOOGLE_API_KEY no configurada")
def test_adaptador_google_llamada_real():
    adaptador = modelo.AdaptadorGoogle(api_key=os.environ["GOOGLE_API_KEY"])
    resultado = modelo.llamar_modelo(adaptador, sistema=_SISTEMA_PRUEBA, usuario=_USUARIO_PRUEBA,
                                      esquema=_RespuestaDePrueba)
    _validar_llamada_real(resultado)
