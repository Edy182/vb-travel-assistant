# -*- coding: utf-8 -*-
"""Contratos del staff bot v2: la unica fuente de cada vocabulario, el estado del
grafo, los mensajes y lo que cada nodo devuelve.

Es el documento 20 (docs/staff-bot/20-contratos.md) hecho codigo. Regla de la
constitucion (docs/staff-bot/00-constitucion.md, principio 5): un valor de lista
cerrada se define UNA vez aqui y todo lo demas lo importa. `crm/vocabulario.py` es
la advertencia de por que: los mismos campos declarados tres veces (extraccion,
turno, consulta) se desincronizaron solos, y el bot llego a ofrecer un estatus que
no existia.
"""
from enum import StrEnum
from typing import Literal, NotRequired, Optional, TypedDict

from pydantic import BaseModel, Field, TypeAdapter

# Las 12 solicitudes que puede mandar un vendedor (documento 02). La 13 (pedir_dato)
# y la 14 (avisar) no las manda el usuario, por eso no estan aqui.
Solicitud = Literal[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]


class Grupo(StrEnum):
    """A que subgrafo enruta `entender`. `no_claro` y `fuera_de_alcance` no tienen
    solicitud: son las dos salidas de la compuerta que no van a ningun subgrafo."""
    REGISTRAR_CONVERTIR = "registrar_convertir"
    CONSULTAR = "consultar"
    CAMBIAR_CANCELAR = "cambiar_cancelar"
    DOCUMENTOS = "documentos"
    PAGOS = "pagos"
    RECORDATORIOS = "recordatorios"
    PROVEEDORES = "proveedores"
    NO_CLARO = "no_claro"
    FUERA_DE_ALCANCE = "fuera_de_alcance"


class TipoOperacion(StrEnum):
    COTIZACION = "cotizacion"
    VENTA = "venta"


class EstadoOperacion(StrEnum):
    """`perdida` solo aplica a una cotizacion y `cancelada` solo a una venta
    (documento 19); la restriccion vive en la base de datos, no aqui."""
    VIGENTE = "vigente"
    CANCELADA = "cancelada"
    PERDIDA = "perdida"


class TipoDocumento(StrEnum):
    ITINERARIO = "itinerario"
    COTIZACION = "cotizacion"
    VOUCHER = "voucher"
    COMPROBANTE_PAGO = "comprobante_pago"
    IDENTIFICACION = "identificacion"
    PASAPORTE = "pasaporte"
    OTRO = "otro"

    @property
    def sensible(self) -> bool:
        """Identificacion y pasaporte: no se transcriben ni se leen en consultas
        (documento 09, decision 5)."""
        return self in (TipoDocumento.IDENTIFICACION, TipoDocumento.PASAPORTE)


# Motivos de cierre: misma lista y mismo orden que `crm/vocabulario.py`, para que
# los datos del bot viejo se puedan migrar sin traducir nada.
class MotivoCierre(StrEnum):
    DESISTIO = "Desistió"
    SIN_RESPUESTA = "Sin respuesta"
    SIN_DISPONIBILIDAD = "Sin disponibilidad"
    FALTA_DE_PAGO = "Falta de pago"
    MEJOR_PRECIO_AFUERA = "Mejor precio afuera"
    POSPUESTO = "Pospuesto"
    ERROR_DE_CAPTURA = "Error de captura"
    OTRO = "Otro"


class RespondePendiente(StrEnum):
    """Lo que decide `clasificar_solicitud` sobre si el mensaje contesta la
    pregunta que el bot dejo pendiente (documento 13)."""
    SI = "si"
    NO = "no"
    DUDOSO = "dudoso"
    NO_APLICA = "no_aplica"


class OrigenCanal(StrEnum):
    TEXTO = "texto"
    AUDIO = "audio"


class Rol(StrEnum):
    DUENO = "dueno"
    VENDEDOR = "vendedor"


# --------------------------------------------------------------------------------
# Estado del grafo (documento 20, seccion 1).
#
# LangGraph no borra nada solo: un campo marcado abajo como "no se guarda entre
# turnos" solo se queda vacio si algun nodo nuestro lo pone en None a proposito.
# El candidato natural es `responder` (documento 16), que es el ultimo nodo de
# cada turno: limpia `solicitudes`, `referencia_operacion`, `responde_a_pendiente`,
# `trabajo`, `resultado` y `salida` antes de terminar. Si no lo hace, esos datos
# del turno anterior seguirian ahi la proxima vez que se lea el estado.
#
# Los borradores, propuestas, preguntas y avisos NO estan aqui: viven en tablas
# (documento 19). La prueba con Postgres (documento 05, seccion 15) confirmo por
# que: mientras un subgrafo esta pausado, el estado de arriba no ve lo que ese
# subgrafo ya calculo. Si guardaramos ahi el borrador, se volveria invisible justo
# cuando mas se necesita.
# --------------------------------------------------------------------------------


class ArchivoEntrada(TypedDict):
    nombre: str
    mime: str
    tamano_bytes: int
    documento_id: NotRequired[Optional[int]]  # se llena si ya se guardo en `documentos`


class Boton(TypedDict):
    id: str  # documento 20 §0: c:<id>:ok|fix|no, aviso:<id>:..., p:<id>:<n>, l:<id>:<n>
    titulo: str


class Entrada(TypedDict):
    """Lo que llego en esta rafaga. No se guarda entre turnos."""
    sid: str
    texto: str
    boton: NotRequired[Optional[Boton]]
    archivos: NotRequired[list[ArchivoEntrada]]
    origen_canal: OrigenCanal
    stt_confianza: NotRequired[Optional[float]]
    recibido_en: str  # instante ISO 8601 en UTC


class Usuario(TypedDict):
    """De la sesion, nunca del modelo (constitucion, principio 6)."""
    tenant_id: int
    vendedor_id: int
    nombre: str
    rol: Rol
    zona_horaria: str


class PreguntaPendiente(TypedDict):
    id: int
    tipo: str
    borrador_id: NotRequired[Optional[int]]
    operacion_id: NotRequired[Optional[int]]
    datos_faltantes: list[str]
    opciones: NotRequired[Optional[list[str]]]


class Trabajo(TypedDict, total=False):
    """Lo que un subgrafo trae mientras trabaja un turno. No se guarda entre turnos."""
    borrador_id: int
    propuesta_id: int
    version_leida: int
    iteraciones: int  # tope de 5 en el agente de consulta (documento 07)


class Control(TypedDict):
    traza_id: str
    errores: list[str]
    reintentos: int


class Estado(TypedDict, total=False):
    entrada: Entrada
    usuario: Usuario
    pregunta_pendiente: Optional[PreguntaPendiente]
    operacion_activa: Optional[int]
    solicitudes: list[Solicitud]  # hasta 2; no_claro/fuera_de_alcance van solas
    cola_solicitudes: list[dict]  # solicitudes que esperan su turno, con su texto
    referencia_operacion: Optional[str]
    responde_a_pendiente: RespondePendiente
    trabajo: Trabajo
    resultado: Optional[dict]  # union con etiqueta `tipo`, seccion 2.3 mas abajo
    salida: "list[MensajeSalida]"  # seccion 2.2 mas abajo
    control: Control


# --------------------------------------------------------------------------------
# Mensajes de salida (documento 20, seccion 2.2).
#
# Estos SI se validan con pydantic y no con TypedDict: son limites reales de la
# API de WhatsApp (verificados contra la documentacion oficial de Meta en el
# documento 15), y un boton de 30 caracteres o una lista de 12 filas no se debe
# poder construir en Python, no solo rechazarse cuando WhatsApp lo rebota.
# Documento 20, nota: no se verificaron todavia estos mismos limites en Twilio,
# que es por donde corre el bot hoy (documento 22); se revisa antes del corte 1.
# --------------------------------------------------------------------------------


class BotonMensaje(BaseModel):
    id: str = Field(max_length=200)  # verificado 28-sep-2026 contra la doc de Twilio: era 256, el limite real es 200
    titulo: str = Field(max_length=20)


class FilaLista(BaseModel):
    id: str = Field(max_length=200)
    titulo: str = Field(max_length=24)
    descripcion: str = Field(default="", max_length=72)


class MensajeTexto(BaseModel):
    tipo: Literal["texto"] = "texto"
    cuerpo: str = Field(max_length=4096)


class MensajeBotones(BaseModel):
    tipo: Literal["botones"] = "botones"
    cuerpo: str = Field(max_length=1024)
    botones: list[BotonMensaje] = Field(min_length=1, max_length=3)


class MensajeLista(BaseModel):
    tipo: Literal["lista"] = "lista"
    cuerpo: str = Field(max_length=1024)
    boton: str = Field(max_length=20)  # el texto del boton que abre la lista
    filas: list[FilaLista] = Field(min_length=1, max_length=10)


class MensajeAdjunto(BaseModel):
    tipo: Literal["adjunto"] = "adjunto"
    documento_id: Optional[int] = None
    url: Optional[str] = None
    nombre: str


class MensajePlantilla(BaseModel):
    """Solo para mensajes que el bot inicia fuera de la ventana de 24 horas
    (documento 17). `nombre` debe ser una de las 6 plantillas aprobadas por Meta."""
    tipo: Literal["plantilla"] = "plantilla"
    nombre: str
    variables: dict[str, str] = Field(default_factory=dict)


# El discriminador `tipo` es justo por lo que se puede armar un MensajeSalida
# a partir de un dict con solo saber que dice `{"tipo": "botones", ...}`: pydantic
# elige la clase correcta sola, en vez de que cada nodo importe las 5 clases.
MensajeSalida = MensajeTexto | MensajeBotones | MensajeLista | MensajeAdjunto | MensajePlantilla
adaptador_mensaje_salida = TypeAdapter(MensajeSalida)


# --------------------------------------------------------------------------------
# Resultado (documento 20, seccion 2.3): lo que un subgrafo le entrega a `responder`
# al terminar un turno. `responder` (corte 1) lo convierte en `MensajeSalida` con
# una plantilla por tipo; esa conversion no vive aqui todavia porque `responder.py`
# no existe hasta el corte 1 (documento 21).
#
# `datos` se deja como diccionario libre a proposito: los campos exactos de cada
# tipo (por ejemplo los de "pago_apuntado") se terminan de fijar cuando se
# construye ESE subgrafo, no antes; fijarlos hoy seria adivinar (constitucion,
# principio 1: complejidad solo cuando se demuestra necesaria). Lo que SI se
# tipa desde ahora es el nombre del resultado, para que un typo truene al
# momento y no se descubra hasta que `responder` no encuentre su plantilla.
# --------------------------------------------------------------------------------
class TipoResultado(StrEnum):
    REGISTRADA = "registrada"
    CONVERTIDA = "convertida"
    CAMBIADA = "cambiada"
    CANCELADA = "cancelada"
    PAGO_APUNTADO = "pago_apuntado"
    PAGO_CORREGIDO = "pago_corregido"
    DOCUMENTO_GUARDADO = "documento_guardado"
    DOCUMENTO_EN_ESPERA = "documento_en_espera"
    DOCUMENTO_ENTREGADO = "documento_entregado"
    CONSULTA = "consulta"  # texto ya verificado por verificar_cifras (documento 07)
    RESPUESTA_GENERAL = "respuesta_general"
    RECORDATORIO_CREADO = "recordatorio_creado"
    RECORDATORIO_CAMBIADO = "recordatorio_cambiado"
    RECORDATORIOS_LISTADOS = "recordatorios_listados"
    PROVEEDOR_GUARDADO = "proveedor_guardado"
    PROVEEDOR_BORRADO = "proveedor_borrado"
    NO_ENCONTRADA = "no_encontrada"
    SIN_PERMISO = "sin_permiso"
    NO_DISPONIBLE = "no_disponible"  # cuota o falla (documento 18, tope de gasto)
    NO_SE_HIZO = "no_se_hizo"  # con `razon`


class Resultado(BaseModel):
    tipo: TipoResultado
    datos: dict = Field(default_factory=dict)
