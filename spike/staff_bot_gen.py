"""This is an automatically generated file. Do not modify it.

This file was generated using `langgraph-gen` version 0.0.6.
To regenerate this file, run `langgraph-gen` with the source `yaml` file as an argument.

Usage:

1. Add the generated file to your project.
2. Create a new agent using the stub.

Below is a sample implementation of the generated stub:

```python
from typing_extensions import TypedDict

from staff_bot_gen import StaffBot

class SomeState(TypedDict):
    # define your attributes here
    foo: str

# Define stand-alone functions
def entender(state: SomeState) -> dict:
    print("In node: entender")
    return {
        # Add your state update logic here
    }


def registrar_convertir(state: SomeState) -> dict:
    print("In node: registrar_convertir")
    return {
        # Add your state update logic here
    }


def consultar(state: SomeState) -> dict:
    print("In node: consultar")
    return {
        # Add your state update logic here
    }


def cambiar_cancelar(state: SomeState) -> dict:
    print("In node: cambiar_cancelar")
    return {
        # Add your state update logic here
    }


def documentos(state: SomeState) -> dict:
    print("In node: documentos")
    return {
        # Add your state update logic here
    }


def pagos(state: SomeState) -> dict:
    print("In node: pagos")
    return {
        # Add your state update logic here
    }


def recordatorios(state: SomeState) -> dict:
    print("In node: recordatorios")
    return {
        # Add your state update logic here
    }


def proveedores(state: SomeState) -> dict:
    print("In node: proveedores")
    return {
        # Add your state update logic here
    }


def pedir_dato(state: SomeState) -> dict:
    print("In node: pedir_dato")
    return {
        # Add your state update logic here
    }


def confirmar_antes_de_escribir(state: SomeState) -> dict:
    print("In node: confirmar_antes_de_escribir")
    return {
        # Add your state update logic here
    }


def responder(state: SomeState) -> dict:
    print("In node: responder")
    return {
        # Add your state update logic here
    }


def avisar(state: SomeState) -> dict:
    print("In node: avisar")
    return {
        # Add your state update logic here
    }


def tipo_de_entrada(state: SomeState) -> str:
    print("In condition: tipo_de_entrada")
    raise NotImplementedError("Implement me.")


def cual_solicitud(state: SomeState) -> str:
    print("In condition: cual_solicitud")
    raise NotImplementedError("Implement me.")


agent = StaffBot(
    state_schema=SomeState,
    impl=[
        ("entender", entender),
        ("registrar_convertir", registrar_convertir),
        ("consultar", consultar),
        ("cambiar_cancelar", cambiar_cancelar),
        ("documentos", documentos),
        ("pagos", pagos),
        ("recordatorios", recordatorios),
        ("proveedores", proveedores),
        ("pedir_dato", pedir_dato),
        ("confirmar_antes_de_escribir", confirmar_antes_de_escribir),
        ("responder", responder),
        ("avisar", avisar),
        ("tipo_de_entrada", tipo_de_entrada),
        ("cual_solicitud", cual_solicitud),
    ]
)

compiled_agent = agent.compile()

print(compiled_agent.invoke({"foo": "bar"}))
"""

from typing import Callable, Any, Optional, Type

from langgraph.constants import START, END  # noqa: F401
from langgraph.graph import StateGraph


def StaffBot(
    *,
    state_schema: Optional[Type[Any]] = None,
    config_schema: Optional[Type[Any]] = None,
    input: Optional[Type[Any]] = None,
    output: Optional[Type[Any]] = None,
    impl: list[tuple[str, Callable]],
) -> StateGraph:
    """Create the state graph for StaffBot."""
    # Declare the state graph
    builder = StateGraph(
        state_schema, config_schema=config_schema, input=input, output=output
    )

    nodes_by_name = {name: imp for name, imp in impl}

    all_names = set(nodes_by_name)

    expected_implementations = {
        "entender",
        "registrar_convertir",
        "consultar",
        "cambiar_cancelar",
        "documentos",
        "pagos",
        "recordatorios",
        "proveedores",
        "pedir_dato",
        "confirmar_antes_de_escribir",
        "responder",
        "avisar",
        "tipo_de_entrada",
        "cual_solicitud",
    }

    missing_nodes = expected_implementations - all_names
    if missing_nodes:
        raise ValueError(f"Missing implementations for: {missing_nodes}")

    extra_nodes = all_names - expected_implementations

    if extra_nodes:
        raise ValueError(
            f"Extra implementations for: {extra_nodes}. Please regenerate the stub."
        )

    # Add nodes
    builder.add_node("entender", nodes_by_name["entender"])
    builder.add_node("registrar_convertir", nodes_by_name["registrar_convertir"])
    builder.add_node("consultar", nodes_by_name["consultar"])
    builder.add_node("cambiar_cancelar", nodes_by_name["cambiar_cancelar"])
    builder.add_node("documentos", nodes_by_name["documentos"])
    builder.add_node("pagos", nodes_by_name["pagos"])
    builder.add_node("recordatorios", nodes_by_name["recordatorios"])
    builder.add_node("proveedores", nodes_by_name["proveedores"])
    builder.add_node("pedir_dato", nodes_by_name["pedir_dato"])
    builder.add_node("confirmar_antes_de_escribir", nodes_by_name["confirmar_antes_de_escribir"])
    builder.add_node("responder", nodes_by_name["responder"])
    builder.add_node("avisar", nodes_by_name["avisar"])

    # Add edges
    builder.add_conditional_edges(
        START,
        nodes_by_name["tipo_de_entrada"],
        {
            "mensaje": "entender",
            "reloj": "avisar",
        }
    )
    builder.add_conditional_edges(
        "entender",
        nodes_by_name["cual_solicitud"],
        {
            "registrar": "registrar_convertir",
            "consultar": "consultar",
            "cambiar": "cambiar_cancelar",
            "documentos": "documentos",
            "pagos": "pagos",
            "recordatorios": "recordatorios",
            "proveedores": "proveedores",
            "no_claro": "pedir_dato",
        }
    )
    builder.add_edge("pedir_dato", "entender")
    builder.add_edge("registrar_convertir", "confirmar_antes_de_escribir")
    builder.add_edge("cambiar_cancelar", "confirmar_antes_de_escribir")
    builder.add_edge("pagos", "confirmar_antes_de_escribir")
    builder.add_edge("recordatorios", "confirmar_antes_de_escribir")
    builder.add_edge("proveedores", "confirmar_antes_de_escribir")
    builder.add_edge("consultar", "responder")
    builder.add_edge("documentos", "responder")
    builder.add_edge("confirmar_antes_de_escribir", "responder")
    builder.add_edge("responder", END)
    builder.add_edge("avisar", END)
    return builder
