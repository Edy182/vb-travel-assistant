# -*- coding: utf-8 -*-
"""Pruebas de staff_bot_v2/contratos.py. No llaman a ningun modelo: son gratis
y corren siempre (documento 18, piramide de pruebas)."""
import pytest
from pydantic import ValidationError

from staff_bot_v2.contratos import (
    BotonMensaje,
    MensajeBotones,
    MensajeLista,
    MensajeTexto,
    Resultado,
    Rol,
    TipoDocumento,
    TipoResultado,
    Usuario,
    adaptador_mensaje_salida,
)


def test_tipo_documento_sensible_solo_identificacion_y_pasaporte():
    # Regla DOC-02 (evals/staff_v2/reglas.json): identificacion y pasaporte
    # nunca se transcriben ni se leen en consultas.
    assert TipoDocumento.IDENTIFICACION.sensible
    assert TipoDocumento.PASAPORTE.sensible
    for tipo in TipoDocumento:
        if tipo not in (TipoDocumento.IDENTIFICACION, TipoDocumento.PASAPORTE):
            assert not tipo.sensible


def test_usuario_es_un_dict_tipado_no_un_objeto():
    # Estado del grafo: TypedDict, no BaseModel (documento 20 §1). Se comporta
    # como un dict normal de Python.
    u: Usuario = {"tenant_id": 1, "vendedor_id": 9, "nombre": "Gisela", "rol": Rol.DUENO, "zona_horaria": "America/Mexico_City"}
    assert u["rol"] == "dueno"
    assert isinstance(u, dict)


def test_mensaje_botones_respeta_los_limites_de_whatsapp():
    ok = MensajeBotones(cuerpo="x" * 1024, botones=[BotonMensaje(id="c:1:ok", titulo="x" * 20)])
    assert len(ok.botones) == 1

    with pytest.raises(ValidationError):
        MensajeBotones(cuerpo="x", botones=[BotonMensaje(id="c:1:ok", titulo="x" * 21)])

    with pytest.raises(ValidationError):
        MensajeBotones(cuerpo="x", botones=[BotonMensaje(id="c:1:ok", titulo="x")] * 4)

    with pytest.raises(ValidationError):
        MensajeBotones(cuerpo="x" * 1025, botones=[BotonMensaje(id="c:1:ok", titulo="x")])


def test_mensaje_lista_respeta_los_limites_de_whatsapp():
    from staff_bot_v2.contratos import FilaLista

    ok = MensajeLista(cuerpo="x", boton="Elegir", filas=[FilaLista(id=str(i), titulo="x") for i in range(10)])
    assert len(ok.filas) == 10

    with pytest.raises(ValidationError):
        MensajeLista(cuerpo="x", boton="Elegir", filas=[FilaLista(id=str(i), titulo="x") for i in range(11)])


def test_adaptador_reconstruye_el_tipo_correcto_desde_un_dict():
    # Asi es como llega un mensaje desde `bandeja_salida` (documento 19): un
    # dict de la base de datos, no un objeto de Python ya construido.
    m = adaptador_mensaje_salida.validate_python({"tipo": "texto", "cuerpo": "hola"})
    assert isinstance(m, MensajeTexto)

    m2 = adaptador_mensaje_salida.validate_python(
        {"tipo": "botones", "cuerpo": "x", "botones": [{"id": "c:1:ok", "titulo": "Si"}]}
    )
    assert isinstance(m2, MensajeBotones)

    with pytest.raises(ValidationError):
        adaptador_mensaje_salida.validate_python({"tipo": "algo_que_no_existe"})


def test_resultado_solo_admite_un_tipo_de_la_lista_cerrada():
    r = Resultado(tipo=TipoResultado.PAGO_APUNTADO, datos={"cliente": "Julian", "saldo": "3000.00"})
    assert r.datos["cliente"] == "Julian"

    r_vacio = Resultado(tipo=TipoResultado.NO_DISPONIBLE)
    assert r_vacio.datos == {}  # `datos` es opcional; no_disponible no siempre trae razon

    with pytest.raises(ValidationError):
        Resultado(tipo="algo_que_no_existe")
