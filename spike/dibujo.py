# -*- coding: utf-8 -*-
"""Grafo del staff bot v2 con nodos vacíos, solo para que LangGraph dibuje su propio diagrama."""
from typing import TypedDict

from langgraph.graph import END, START, StateGraph


class Estado(TypedDict, total=False):
    entrada: str
    solicitud: str


def nodo(estado: Estado):
    return {}


def entrada_tipo(estado: Estado):
    return "reloj" if estado.get("entrada") == "reloj" else "mensaje"


def solicitud(estado: Estado):
    return estado.get("solicitud", "no_claro")


g = StateGraph(Estado)
for n in ["entender", "registrar_convertir", "consultar", "cambiar_cancelar", "documentos",
          "pagos", "recordatorios", "proveedores", "pedir_dato", "confirmar_antes_de_escribir",
          "responder", "avisar"]:
    g.add_node(n, nodo)

g.add_conditional_edges(START, entrada_tipo, {"mensaje": "entender", "reloj": "avisar"})
g.add_conditional_edges("entender", solicitud, {
    "registrar": "registrar_convertir", "consultar": "consultar", "cambiar": "cambiar_cancelar",
    "documentos": "documentos", "pagos": "pagos", "recordatorios": "recordatorios",
    "proveedores": "proveedores", "no_claro": "pedir_dato"})
g.add_edge("pedir_dato", "entender")
for escribe in ["registrar_convertir", "cambiar_cancelar", "pagos", "recordatorios", "proveedores"]:
    g.add_edge(escribe, "confirmar_antes_de_escribir")
g.add_edge("consultar", "responder")
g.add_edge("documentos", "responder")
g.add_edge("confirmar_antes_de_escribir", "responder")
g.add_edge("responder", END)
g.add_edge("avisar", END)

app = g.compile()
print(app.get_graph().draw_mermaid())
