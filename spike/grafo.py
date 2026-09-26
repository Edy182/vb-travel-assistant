# -*- coding: utf-8 -*-
"""Prueba de concepto: solicitud 7 (guardar un archivo en una operación) con LangGraph.

Solo la librería (langgraph + guardado SQLite), sin LangChain ni LangSmith. Los nodos son funciones
normales; el modelo se llama con el SDK de Anthropic directo.

Alcance: reglas 1, 2, 3 y 6 de la solicitud 7. Fuera de la prueba: leer el PDF (4) y ligas (5).
"""
import hashlib
import os
import sqlite3
from typing import TypedDict

import anthropic
from dotenv import load_dotenv
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

load_dotenv(os.path.join(os.path.dirname(__file__), "..", "..", "vb_poc", ".env"))

MODELO = "claude-haiku-4-5"

# "Base de datos" de la prueba: las operaciones que existen y los documentos ya guardados.
OPERACIONES = [
    {"id": 1, "cliente": "Javier Duarte Carmona", "destino": "Japón"},
    {"id": 2, "cliente": "Javier Ruiz Soto", "destino": "Cancún"},
    {"id": 3, "cliente": "Norma Pérez Lara", "destino": "Punta Cana"},
]
DOCUMENTOS = []  # cada uno: {operacion_id, nombre, huella, tipo}
USO = {"llamadas": 0, "entrada": 0, "salida": 0}  # cuánto costó la prueba

TIPOS = ["itinerario", "cotización", "voucher", "comprobante de pago",
         "identificación", "pasaporte", "otro"]


class Estado(TypedDict, total=False):
    # entrada
    texto: str
    archivo_nombre: str
    archivo_huella: str
    # lo que se decide en el camino
    cliente_buscado: str
    tipo: str
    candidatas: list
    operacion_id: int
    # salida
    respuesta: str


def _llamar_modelo(texto, nombre):
    """Decide si el archivo es de una operación existente y de quién. Mismo criterio que el bot de hoy."""
    entrada = texto or "(sin mensaje escrito)"
    entrada += f"\n\nNombre del archivo: {nombre}"
    resp = anthropic.Anthropic().messages.create(
        model=MODELO, max_tokens=200,
        system=(
            "Alguien que vende viajes te mandó un archivo. Decide de qué operación es. "
            "Llama a `clasificar` con `cliente` (nombre o destino si el mensaje o el nombre del "
            "archivo lo dicen; vacío si no) y `tipo` de documento. NUNCA inventes un cliente ni "
            "repitas 'itinerario' o 'voucher' como si fuera un cliente."),
        messages=[{"role": "user", "content": entrada}],
        tools=[{"name": "clasificar", "description": "Clasifica el archivo.",
                "input_schema": {"type": "object", "properties": {
                    "cliente": {"type": "string"},
                    "tipo": {"type": "string", "enum": TIPOS}}}}],
        tool_choice={"type": "tool", "name": "clasificar"},
    )
    USO["llamadas"] += 1
    USO["entrada"] += resp.usage.input_tokens
    USO["salida"] += resp.usage.output_tokens
    for b in resp.content:
        if b.type == "tool_use":
            return b.input
    return {}


def clasificar(estado: Estado):
    datos = _llamar_modelo(estado.get("texto", ""), estado["archivo_nombre"])
    return {"cliente_buscado": (datos.get("cliente") or "").strip(),
            "tipo": datos.get("tipo") or "otro"}


def buscar(estado: Estado):
    """Determinista: busca coincidencias por nombre o destino."""
    q = estado.get("cliente_buscado", "").lower()
    if not q:
        return {"candidatas": []}
    cand = [o for o in OPERACIONES if q in o["cliente"].lower() or q in o["destino"].lower()]
    return {"candidatas": cand}


def decidir(estado: Estado):
    """Arista condicional: a dónde ir según cuántas coincidencias hay."""
    n = len(estado.get("candidatas", []))
    if n == 1:
        return "guardar"
    if n == 0:
        return "preguntar_de_quien"
    return "preguntar_cual"


# Los nodos que preguntan no hacen NADA antes de interrupt(): al reanudar el nodo se ejecuta
# desde el principio, así que cualquier efecto previo se repetiría.
def preguntar_de_quien(estado: Estado):
    respuesta = interrupt({"pregunta": "Ese archivo suena a que es de una venta que ya tienes "
                           "registrada, pero no supe de cuál. Dime el nombre del cliente."})
    return {"cliente_buscado": respuesta.strip()}


def preguntar_cual(estado: Estado):
    opciones = [f"{o['cliente']} a {o['destino']}" for o in estado["candidatas"]]
    respuesta = interrupt({"pregunta": "¿Cuál de estas: " + " o ".join(opciones) + "?"})
    return {"cliente_buscado": respuesta.strip()}


def guardar(estado: Estado):
    op = estado["candidatas"][0]
    huella = estado.get("archivo_huella", "")
    for d in DOCUMENTOS:
        if d["operacion_id"] == op["id"] and d["huella"] == huella:
            return {"respuesta": "Ya tenía ese archivo en la venta de "
                                 f"{op['cliente']}; no lo dupliqué.", "operacion_id": op["id"]}
    DOCUMENTOS.append({"operacion_id": op["id"], "nombre": estado["archivo_nombre"],
                       "huella": huella, "tipo": estado["tipo"]})
    return {"respuesta": f"Guardé el {estado['tipo']} en la venta de {op['cliente']} a {op['destino']}.",
            "operacion_id": op["id"]}


def construir(ruta_sqlite):
    g = StateGraph(Estado)
    g.add_node("clasificar", clasificar)
    g.add_node("buscar", buscar)
    g.add_node("preguntar_de_quien", preguntar_de_quien)
    g.add_node("preguntar_cual", preguntar_cual)
    g.add_node("guardar", guardar)
    g.add_edge(START, "clasificar")
    g.add_edge("clasificar", "buscar")
    g.add_conditional_edges("buscar", decidir,
                            ["guardar", "preguntar_de_quien", "preguntar_cual"])
    g.add_edge("preguntar_de_quien", "buscar")   # con la respuesta, vuelve a buscar
    g.add_edge("preguntar_cual", "buscar")
    g.add_edge("guardar", END)
    conn = sqlite3.connect(ruta_sqlite, check_same_thread=False)
    return g.compile(checkpointer=SqliteSaver(conn))


def huella(datos: bytes):
    return hashlib.sha256(datos).hexdigest()[:16]


def mensaje(app, hilo, texto, archivo=None):
    """Lo que haría el webhook: si el hilo tiene una pausa abierta, se reanuda; si no, entrada nueva."""
    cfg = {"configurable": {"thread_id": hilo}}
    pendiente = app.get_state(cfg).interrupts
    if pendiente:
        salida = app.invoke(Command(resume=texto), cfg)
    else:
        nombre, contenido = archivo
        salida = app.invoke({"texto": texto, "archivo_nombre": nombre,
                             "archivo_huella": huella(contenido)}, cfg)
    if "__interrupt__" in salida:
        return "PREGUNTA: " + salida["__interrupt__"][0].value["pregunta"]
    return "RESPUESTA: " + salida["respuesta"]
