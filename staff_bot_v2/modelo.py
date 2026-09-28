# -*- coding: utf-8 -*-
"""Interfaz minima para llamar al modelo (documento 21, corte 0, tarea 8 --
solo la interfaz y los adaptadores por proveedor. La comparacion de los tres
proveedores SOBRE NODOS REALES (enrutador, clasificador de archivos, motivo,
pago, extraccion de PDF -- documento 22) queda bloqueada hasta que esos nodos
existan: son piezas de corte 1 en adelante, ninguna tiene todavia ni esquema
de entrada/salida ni casos de evaluacion. No hay con que comparar sin
inventarlo -- y "eval harness primero, no se itera a ciegas" (constitucion)
significa que ese invento no cuenta. Lo que SI se prueba aqui, con llamadas
reales, es que el mismo esquema pydantic funciona igual de validado contra
los tres proveedores -- la plomeria, no la decision de negocio.

Un nodo (cuando exista) llama `llamar_modelo(adaptador, sistema=..., usuario=...,
esquema=...)` y recibe un `ResultadoLlamada` con la salida YA validada, mas
tokens, costo y latencia -- para que `gasto_llm` (tarea 6) lea de aqui sin
tocar cada nodo otra vez.

Los tres adaptadores usan el mecanismo NATIVO de salida estructurada de cada
proveedor, verificado el 28-sep-2026 leyendo el SDK instalado (no supuesto
de una version anterior -- documento 29):
- Anthropic (`anthropic` 1.8.0): `output_config={"format": {"type":
  "json_schema", "schema": ...}}`. NO se manda `temperature`: esta version
  se lo quito a `Messages.create` (ya documentado en requirements.txt).
- OpenAI (`openai` 2.16.0): API de Responses, `text={"format": {"type":
  "json_schema", ...}}`, `strict=False` a proposito -- el modo estricto de
  verdad exige que el JSON Schema de pydantic tenga `additionalProperties:
  false` en cada nivel y todo campo marcado `required`, cosa que pydantic no
  genera asi por default; se prefiere validar con pydantic DESPUES en vez de
  pelear con esa forma.
- Google (`google-genai` 1.65.0): `response_mime_type="application/json"` +
  `response_json_schema=...`. Su lista de palabras clave soportadas de JSON
  Schema es mas corta que la de pydantic (sin `default`, por ejemplo) --
  esquemas con campos opcionales pueden fallar; se documenta como limite
  conocido, no se resuelve aqui (corte 1, cuando haya un esquema real que lo
  necesite).

Los tres clientes se envuelven con LangSmith (`wrap_anthropic`/`wrap_openai`/
`wrap_gemini`, documento 21 tarea 7b, documento 23) SIEMPRE, en codigo -- lo
que se prende o apaga con la variable de entorno `LANGSMITH_TRACING` es si
esos envoltorios de verdad mandan algo, no si existen (verificado el
28-sep-2026: `langsmith.utils.tracing_is_enabled()` da `False` sin esa
variable, y con eso el envoltorio no hace ninguna llamada de red -- se
comporta identico al cliente sin envolver). Asi que el dia que se quiera
prender la observabilidad, es la variable, no tocar este archivo.

Bug real encontrado al envolver de verdad, no en la documentacion:
`langsmith` 0.14.1 envuelve `client.completions.create` sin comprobar que
exista, y `anthropic` 1.8.0 ya no trae esa API vieja ("Text Completions"):
truena con `AttributeError` al construir. Se le pone un `completions` de
mentiras antes de envolver (nunca se llama: nada en este proyecto usa esa
API) -- ver `_SinCompletions`.

Nada de este archivo importa `langgraph` ni `langchain`.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

# Precio por millon de tokens (entrada, salida), USD. Verificado el
# 28-sep-2026 contra la pagina oficial de cada proveedor (documento 29) -- no
# es un numero heredado sin revisar (disciplina de gasto). Revisar de nuevo
# si `gasto_llm` (tarea 6) da numeros que no cuadran con la factura real.
PRECIO_USD_POR_MILLON: dict[tuple[str, str], tuple[float, float]] = {
    ("anthropic", "claude-haiku-4-5-20251001"): (1.00, 5.00),
    ("openai", "gpt-5-nano"): (0.05, 0.40),
    ("google", "gemini-3.1-flash-lite"): (0.25, 1.50),
}


class ErrorSalidaInvalida(Exception):
    """El modelo respondio algo que no cumple el esquema, tras agotar los
    reintentos (documento 05, estrategia de errores: "el modelo se equivoca
    en un argumento: reintentar una vez; si persiste, preguntar al usuario"
    -- lo segundo lo decide el nodo que llama, no esta funcion)."""


@dataclass
class ResultadoLlamada:
    salida: BaseModel
    proveedor: str
    modelo: str
    tokens_entrada: int
    tokens_salida: int
    costo_usd: float
    latencia_seg: float
    intentos: int


def _costo_usd(proveedor: str, modelo: str, tokens_entrada: int, tokens_salida: int) -> float:
    precio_entrada, precio_salida = PRECIO_USD_POR_MILLON[(proveedor, modelo)]
    return (tokens_entrada * precio_entrada + tokens_salida * precio_salida) / 1_000_000


def _con_additional_properties_false(schema: dict) -> dict:
    """Anthropic exige `additionalProperties: false` explicito en CADA objeto
    del esquema (probado el 28-sep-2026 con una llamada real: sin esto,
    400 "For 'object' type, 'additionalProperties' must be explicitly set to
    false"). `pydantic.model_json_schema()` no lo pone solo, asi que se
    inyecta aqui, recursivo -- incluye lo que cuelga de `$defs`, no solo el
    nivel de arriba."""
    if isinstance(schema, dict):
        if schema.get("type") == "object" and "additionalProperties" not in schema:
            schema = {**schema, "additionalProperties": False}
        return {clave: _con_additional_properties_false(valor) for clave, valor in schema.items()}
    if isinstance(schema, list):
        return [_con_additional_properties_false(v) for v in schema]
    return schema


class AdaptadorProveedor(Protocol):
    proveedor: str
    modelo: str

    def llamar(self, *, sistema: str, usuario: str, esquema: type[T],
               temperatura: float = 0.0, max_tokens: int = 1024) -> ResultadoLlamada:
        """Manda la llamada y devuelve la salida YA validada contra `esquema`.
        Lanza `ErrorSalidaInvalida` si no cumple -- deja que la excepcion del
        proveedor (limite de tope, red, etc.) se propague tal cual, sin
        envolverla: documento 05 dice que esos errores no se reintentan aqui."""
        ...


def llamar_modelo(adaptador: AdaptadorProveedor, *, sistema: str, usuario: str,
                   esquema: type[T], temperatura: float = 0.0, max_tokens: int = 1024,
                   reintentos: int = 1) -> ResultadoLlamada:
    """Un reintento si la salida no cumple el esquema (documento 05), con el
    MISMO adaptador -- el nodo decide el proveedor, no esta funcion."""
    ultimo_error: Exception | None = None
    for intento in range(reintentos + 1):
        try:
            resultado = adaptador.llamar(sistema=sistema, usuario=usuario, esquema=esquema,
                                          temperatura=temperatura, max_tokens=max_tokens)
            resultado.intentos = intento + 1
            return resultado
        except (ValidationError, ErrorSalidaInvalida) as e:
            ultimo_error = e
    raise ErrorSalidaInvalida(f"salida invalida tras {reintentos + 1} intento(s): {ultimo_error}")


class _SinCompletions:
    """Ver docstring del modulo: parche minimo para que `wrap_anthropic` de
    langsmith 0.14.1 no truene contra `anthropic` 1.8.0, que ya no trae la
    API de Completions. Nunca se llama de verdad."""

    def create(self, *args, **kwargs):
        raise NotImplementedError("la API de Completions de Anthropic no existe en este SDK")


class AdaptadorAnthropic:
    proveedor = "anthropic"

    def __init__(self, api_key: str, modelo: str = "claude-haiku-4-5-20251001"):
        import anthropic
        from langsmith.wrappers import wrap_anthropic

        cliente = anthropic.Anthropic(api_key=api_key)
        if not hasattr(cliente, "completions"):
            cliente.completions = _SinCompletions()  # ver _SinCompletions
        self._cliente = wrap_anthropic(cliente)
        self.modelo = modelo

    def llamar(self, *, sistema, usuario, esquema, temperatura=0.0, max_tokens=1024) -> ResultadoLlamada:
        t0 = time.perf_counter()
        respuesta = self._cliente.messages.create(
            model=self.modelo,
            system=sistema,
            messages=[{"role": "user", "content": usuario}],
            max_tokens=max_tokens,
            output_config={"format": {"type": "json_schema",
                                       "schema": _con_additional_properties_false(esquema.model_json_schema())}},
        )
        texto = respuesta.content[0].text
        try:
            salida = esquema.model_validate_json(texto)
        except ValidationError as e:
            raise ErrorSalidaInvalida(str(e)) from e
        return ResultadoLlamada(
            salida=salida, proveedor=self.proveedor, modelo=self.modelo,
            tokens_entrada=respuesta.usage.input_tokens,
            tokens_salida=respuesta.usage.output_tokens,
            costo_usd=_costo_usd(self.proveedor, self.modelo,
                                  respuesta.usage.input_tokens, respuesta.usage.output_tokens),
            latencia_seg=time.perf_counter() - t0, intentos=1,
        )


class AdaptadorOpenAI:
    proveedor = "openai"

    def __init__(self, api_key: str, modelo: str = "gpt-5-nano"):
        import openai
        from langsmith.wrappers import wrap_openai
        self._cliente = wrap_openai(openai.OpenAI(api_key=api_key))
        self.modelo = modelo

    def llamar(self, *, sistema, usuario, esquema, temperatura=0.0, max_tokens=1024) -> ResultadoLlamada:
        # NO se manda `temperature`: probado el 28-sep-2026 con una llamada
        # real -- gpt-5-nano la rechaza con 400 "Unsupported parameter:
        # 'temperature' is not supported with this model" (es de la familia
        # de modelos de razonamiento, igual que Anthropic le quito el
        # parametro a Messages.create en su 1.x). `temperatura` se deja en la
        # firma para cumplir el mismo contrato que los otros dos adaptadores,
        # pero este proveedor/modelo no lo admite.
        t0 = time.perf_counter()
        respuesta = self._cliente.responses.create(
            model=self.modelo,
            instructions=sistema,
            input=usuario,
            max_output_tokens=max_tokens,
            text={"format": {
                "type": "json_schema",
                "name": esquema.__name__,
                "schema": esquema.model_json_schema(),
                "strict": False,  # ver docstring del modulo: strict=True exige otra forma de esquema
            }},
        )
        try:
            salida = esquema.model_validate_json(respuesta.output_text)
        except ValidationError as e:
            raise ErrorSalidaInvalida(str(e)) from e
        uso = respuesta.usage
        return ResultadoLlamada(
            salida=salida, proveedor=self.proveedor, modelo=self.modelo,
            tokens_entrada=uso.input_tokens, tokens_salida=uso.output_tokens,
            costo_usd=_costo_usd(self.proveedor, self.modelo, uso.input_tokens, uso.output_tokens),
            latencia_seg=time.perf_counter() - t0, intentos=1,
        )


class AdaptadorGoogle:
    proveedor = "google"

    def __init__(self, api_key: str, modelo: str = "gemini-3.1-flash-lite"):
        from google import genai
        from langsmith.wrappers import wrap_gemini
        # wrap_gemini esta en beta segun la propia libreria (langsmith 0.14.1
        # lo marca con LangSmithBetaWarning) -- se usa igual, es lo unico que
        # ofrece la documentacion oficial para este proveedor.
        self._cliente = wrap_gemini(genai.Client(api_key=api_key))
        self.modelo = modelo

    def llamar(self, *, sistema, usuario, esquema, temperatura=0.0, max_tokens=1024) -> ResultadoLlamada:
        from google.genai import types
        t0 = time.perf_counter()
        respuesta = self._cliente.models.generate_content(
            model=self.modelo,
            contents=usuario,
            config=types.GenerateContentConfig(
                system_instruction=sistema,
                temperature=temperatura,
                max_output_tokens=max_tokens,
                response_mime_type="application/json",
                response_json_schema=esquema.model_json_schema(),
            ),
        )
        try:
            salida = esquema.model_validate_json(respuesta.text)
        except ValidationError as e:
            raise ErrorSalidaInvalida(str(e)) from e
        uso = respuesta.usage_metadata
        tokens_entrada = uso.prompt_token_count or 0
        tokens_salida = uso.candidates_token_count or 0
        return ResultadoLlamada(
            salida=salida, proveedor=self.proveedor, modelo=self.modelo,
            tokens_entrada=tokens_entrada, tokens_salida=tokens_salida,
            costo_usd=_costo_usd(self.proveedor, self.modelo, tokens_entrada, tokens_salida),
            latencia_seg=time.perf_counter() - t0, intentos=1,
        )
