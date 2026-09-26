"""This file was generated using `langgraph-gen` version 0.0.6.

This file provides a placeholder implementation for the corresponding stub.

Replace the placeholder implementation with your own logic.
"""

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
    ],
)

compiled_agent = agent.compile()

print(compiled_agent.invoke({"foo": "bar"}))
