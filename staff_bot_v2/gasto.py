# -*- coding: utf-8 -*-
"""gasto_llm: documento 21, corte 0, tarea 6. Traza de cada llamada al modelo
y topes de gasto por franquicia, diario y mensual.

Depende de `staff_bot_v2/modelo.py` (tarea 8, ya construida): envuelve
`llamar_modelo` con (a) un chequeo de presupuesto ANTES de llamar -- para no
ni siquiera intentar una llamada que ya se sabe que se va a rechazar por
dinero -- y (b) el registro de la llamada DESPUES, para que el chequeo
siguiente ya la cuente. Los topes salen de `tenants.presupuesto_diario_usd` /
`presupuesto_mensual_usd`, columnas que ya existian desde el documento 19
(alcance de esa tabla: solo se le agregan columnas, nunca se recrea).

"Los errores de tope de Anthropic no se reintentan" (documento 21): ya es
cierto en `modelo.py` sin hacer nada aqui -- `llamar_modelo` solo reintenta
`ValidationError`/`ErrorSalidaInvalida`, cualquier excepcion del SDK del
proveedor se propaga tal cual, una sola vez. Lo que agrega este archivo es
DISTINGUIR esa excepcion (para que quien lo lea sepa que fue el proveedor
quien dijo que no, y no un bug nuestro) usando la jerarquia tipada del SDK
-- documentacion oficial de Anthropic: "catch the SDK's typed classes rather
than string-matching error messages" -- verificado el 28-sep-2026 contra
`docs.anthropic.com`, no supuesto.

Nada de este archivo importa `langgraph` ni `langchain`.
"""
from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from staff_bot_v2 import modelo

T = TypeVar("T", bound=BaseModel)


class PresupuestoExcedido(Exception):
    """El tope DE LA FRANQUICIA (`tenants.presupuesto_diario_usd` /
    `presupuesto_mensual_usd`), no el del proveedor -- para ese otro caso
    ver `ErrorTopeDelProveedor`. Se lanza ANTES de llamar al modelo: no tiene
    sentido intentar una llamada que ya se sabe que va a costar dinero que
    la franquicia no tiene presupuestado."""


class ErrorTopeDelProveedor(Exception):
    """El proveedor (Anthropic, hoy; el resto cuando les toque) rechazo la
    llamada por SU PROPIO tope de gasto -- distinto del de la franquicia.
    Documento 21: no se reintenta. `original` es la excepcion real del SDK,
    para no perder el detalle (request_id, etc.)."""

    def __init__(self, proveedor: str, original: Exception):
        self.proveedor = proveedor
        self.original = original
        super().__init__(f"{proveedor} rechazo la llamada por su propio tope de gasto: {original}")


def _es_tope_del_proveedor(proveedor: str, error: Exception) -> bool:
    """Verificado con la jerarquia de excepciones del SDK instalado, no con
    texto del mensaje (documentacion oficial de Anthropic, citada arriba).
    Solo Anthropic esta verificado -- es el proveedor de produccion
    (documento 22); OpenAI/Google quedan con la misma idea sin confirmar
    contra un caso real, documento 30."""
    if proveedor == "anthropic":
        import anthropic
        # 400 invalid_request_error: tope de organizacion/workspace puesto a
        # mano. 429 rate_limit_error: tambien puede ser el tope mensual del
        # nivel de uso, no solo un limite de velocidad pasajero -- Anthropic
        # ya reintenta 429 dos veces solo (SDK, backoff automatico) antes de
        # que esto se vea, asi que si llega aqui ya no vale la pena un
        # tercer intento nuestro.
        return isinstance(error, (anthropic.RateLimitError, anthropic.BadRequestError))
    return False


def _zona_horaria(conn, tenant_id: int) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT zona_horaria FROM tenants WHERE id = %s", (tenant_id,))
        fila = cur.fetchone()
    return fila[0] if fila else "America/Mexico_City"


def gasto_hoy(conn, tenant_id: int) -> float:
    """Suma de `costo_usd` del dia de calendario DE LA FRANQUICIA, no de UTC
    (mismo motivo que `avisos.vence_local`, documento 19: un dia natural no
    es el mismo instante en todas las zonas horarias)."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT COALESCE(SUM(t.costo_usd), 0)
            FROM trazas_llm t JOIN tenants te ON te.id = t.tenant_id
            WHERE t.tenant_id = %s
              AND (t.created_at AT TIME ZONE te.zona_horaria)::date = (now() AT TIME ZONE te.zona_horaria)::date
        """, (tenant_id,))
        (total,) = cur.fetchone()
    return float(total)


def gasto_mes(conn, tenant_id: int) -> float:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT COALESCE(SUM(t.costo_usd), 0)
            FROM trazas_llm t JOIN tenants te ON te.id = t.tenant_id
            WHERE t.tenant_id = %s
              AND date_trunc('month', t.created_at AT TIME ZONE te.zona_horaria)
                = date_trunc('month', now() AT TIME ZONE te.zona_horaria)
        """, (tenant_id,))
        (total,) = cur.fetchone()
    return float(total)


def verificar_presupuesto(conn, tenant_id: int) -> None:
    """Lanza `PresupuestoExcedido` si YA se alcanzo el tope diario o mensual
    de esa franquicia. `NULL` en la columna = sin tope (no se compara)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT presupuesto_diario_usd, presupuesto_mensual_usd FROM tenants WHERE id = %s",
            (tenant_id,),
        )
        fila = cur.fetchone()
    if fila is None:
        return
    presupuesto_diario, presupuesto_mensual = fila

    if presupuesto_diario is not None:
        gastado = gasto_hoy(conn, tenant_id)
        if gastado >= float(presupuesto_diario):
            raise PresupuestoExcedido(
                f"tope diario alcanzado para tenant {tenant_id}: ${gastado:.4f} >= ${presupuesto_diario}"
            )
    if presupuesto_mensual is not None:
        gastado = gasto_mes(conn, tenant_id)
        if gastado >= float(presupuesto_mensual):
            raise PresupuestoExcedido(
                f"tope mensual alcanzado para tenant {tenant_id}: ${gastado:.4f} >= ${presupuesto_mensual}"
            )


def registrar_llamada(conn, tenant_id: int, nodo: str, resultado: modelo.ResultadoLlamada,
                       vendedor_id: int | None = None) -> None:
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO trazas_llm
                (tenant_id, vendedor_id, nodo, proveedor, modelo,
                 tokens_entrada, tokens_salida, costo_usd, latencia_seg, intentos)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (tenant_id, vendedor_id, nodo, resultado.proveedor, resultado.modelo,
              resultado.tokens_entrada, resultado.tokens_salida, resultado.costo_usd,
              resultado.latencia_seg, resultado.intentos))
    conn.commit()


def llamar_modelo_con_gasto(
    conn, tenant_id: int, nodo: str, adaptador: modelo.AdaptadorProveedor, *,
    sistema: str, usuario: str, esquema: type[T],
    vendedor_id: int | None = None, temperatura: float = 0.0, max_tokens: int = 1024,
    reintentos: int = 1,
) -> modelo.ResultadoLlamada:
    """Lo que un nodo llama en la practica: chequea presupuesto, llama al
    modelo, registra el gasto. Si el proveedor rechaza por SU propio tope
    (`_es_tope_del_proveedor`), se relanza como `ErrorTopeDelProveedor` --
    identificado, no reintentado -- en vez de dejar pasar la excepcion cruda
    del SDK sin marcar de donde vino.

    Nota de alcance: si la llamada falla la validacion del esquema tras
    agotar los reintentos (`ErrorSalidaInvalida`), ese consumo de tokens NO
    se registra en `trazas_llm` -- `modelo.py` no expone tokens en un fallo
    de validacion. Es un hueco conocido, no arreglado aqui (constitucion,
    principio 1: el caso comun es que el reintento sí funcione; si `gasto_llm`
    empieza a no cuadrar con la factura real del proveedor, ese es el
    momento de resolverlo, no antes)."""
    verificar_presupuesto(conn, tenant_id)
    try:
        resultado = modelo.llamar_modelo(
            adaptador, sistema=sistema, usuario=usuario, esquema=esquema,
            temperatura=temperatura, max_tokens=max_tokens, reintentos=reintentos,
        )
    except Exception as e:
        if _es_tope_del_proveedor(adaptador.proveedor, e):
            raise ErrorTopeDelProveedor(adaptador.proveedor, e) from e
        raise
    registrar_llamada(conn, tenant_id, nodo, resultado, vendedor_id=vendedor_id)
    return resultado
