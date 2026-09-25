# -*- coding: utf-8 -*-
"""Que ninguna pieza decida a ciegas.

Tres bugs distintos en una sola noche tuvieron la misma causa: una pieza que
no sabía lo que la conversación ya sabía.

  · El clasificador recibía "15,988.00 USD" sin el resumen ni la pregunta que
    lo provocó, y lo mandaba a "otro".
  · La corrección recibía "2 mil usd" sin saber que se había preguntado la
    comisión, y la metía en el precio.
  · El enrutador recibía "Cotizada" sin saber que el bot acababa de ofrecer
    "cotizada o vendida", y contestaba "¿podrías dar más detalles?".

Las tres se arreglaron una por una, y la tercera apareció DESPUÉS de arreglar
las dos primeras. Arreglar donde duele no impide que aparezca al lado: hace
falta que el sistema se niegue a tener una pieza ciega.

Eso es lo que hace esto. Recorre el árbol sintáctico, encuentra cada función
que habla con el modelo, y comprueba que reciba algo de la conversación. Las
que legítimamente no lo necesitan están en la lista de abajo CON su razón —
si mañana alguien escribe una función nueva que llama al modelo sin contexto,
esta prueba falla y hay que decidir a conciencia en cuál de los dos grupos
está.

No cuesta un token ni tarda un segundo. Córrelo siempre.

    venv/Scripts/python.exe evals/crm/sin_puntos_ciegos.py

La literatura le llama a esto *dialogue state tracking*, y el modo de falla
documentado es el nuestro: la agregación ingenua del historial por recencia
pierde las referencias indirectas. La recomendación es un solo estado de la
conversación disponible para todos los componentes, en vez de que cada pieza
improvise el suyo.
"""
import ast
import pathlib
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[2]

# Cómo se llama, en este código, "algo de la conversación". Si mañana se
# agrega otra forma de pasar contexto, va aquí.
CONTEXTO = {"ultimo", "ultimo_bot", "ultima_consulta", "historia",
            "resumen", "venta", "pendiente", "mensajes"}

# Las que hablan con el modelo SIN contexto a propósito, y por qué. La razón
# es obligatoria: sin ella esta lista se convierte en el lugar donde se
# esconden los bugs.
A_CIEGAS_A_PROPOSITO = {
    "extraer_venta": "lee material —un PDF, un export, una captura— no una "
                     "conversación. Lo que necesita saber está en el archivo.",
    "bienvenida": "es el primer mensaje que ese vendedor recibe en su vida. "
                  "No hay conversación previa que conocer.",
    "respond": "es el bot que atiende a los CLIENTES en chat.py, otro "
               "producto. Lleva su propio historial en la sesión.",
    "_clasificar_archivo_caption": "juzga el mensaje que acompaña a un "
                                   "archivo recién llegado, no una "
                                   "respuesta a algo que el bot preguntó. "
                                   "No hay 'último' que darle: el archivo "
                                   "es lo primero de ese intercambio.",
    "_transcribir_pdf": "lee material —un PDF que se acaba de adjuntar— no "
                        "una conversación. Mismo caso que extraer_venta.",
}

ARCHIVOS = sorted((RAIZ / "crm").glob("*.py")) + [RAIZ / "chat.py"]


def _habla_con_el_modelo(nodo):
    fuente = ast.unparse(nodo)
    return "messages.create" in fuente or "messages.parse" in fuente


def main():
    ciegas, justificadas, con_contexto = [], [], []

    for ruta in ARCHIVOS:
        if not ruta.exists():
            continue
        arbol = ast.parse(ruta.read_text(encoding="utf-8"))
        for nodo in ast.walk(arbol):
            if not isinstance(nodo, ast.FunctionDef):
                continue
            if not _habla_con_el_modelo(nodo):
                continue
            args = ({a.arg for a in nodo.args.args}
                    | {a.arg for a in nodo.args.kwonlyargs})
            tiene = sorted(args & CONTEXTO)
            donde = f"{ruta.relative_to(RAIZ)}"
            if tiene:
                con_contexto.append((nodo.name, donde, tiene))
            elif nodo.name in A_CIEGAS_A_PROPOSITO:
                justificadas.append((nodo.name, donde))
            else:
                ciegas.append((nodo.name, donde))

    print("=" * 74)
    print("Puntos de decisión que hablan con el modelo")
    print("=" * 74)

    print(f"\nCon contexto de la conversación ({len(con_contexto)})")
    for nombre, donde, tiene in sorted(con_contexto):
        print(f"  ok  {nombre:24s} {donde:24s} {', '.join(tiene)}")

    print(f"\nA ciegas a propósito ({len(justificadas)})")
    for nombre, donde in sorted(justificadas):
        print(f"  --  {nombre:24s} {donde}")
        print(f"      {A_CIEGAS_A_PROPOSITO[nombre]}")

    if ciegas:
        print(f"\nA CIEGAS SIN JUSTIFICAR ({len(ciegas)})")
        for nombre, donde in sorted(ciegas):
            print(f"  !!  {nombre:24s} {donde}")
        print("\nCada una de estas es un bug esperando a que un vendedor "
              "conteste algo corto.")
        print("O le pasas contexto, o la agregas a A_CIEGAS_A_PROPOSITO "
              "con la razón.")
        sys.exit(1)

    print("\nNinguna pieza decide a ciegas sin justificarlo.")


if __name__ == "__main__":
    main()
