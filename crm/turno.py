# -*- coding: utf-8 -*-
"""Un turno de conversación sobre una venta que espera confirmación.

Antes esto era una fila de tres preguntas al modelo: primero "clasifica lo
que dijo en una de cuatro palabras", después "aplica esta corrección a este
JSON", y la frase que le llegaba al vendedor la escribía el código. Nadie le
preguntaba nunca "aquí está la venta y aquí está lo que dijo, ¿qué haces?".

Todos los bugs de los primeros días vivían en las costuras entre esas tres
piezas: el clasificador no sabía qué se había preguntado, la corrección
tampoco, y las frases enlatadas no podían nombrar el campo del que el
vendedor acababa de hablar. Se arreglaba una y aparecía la de al lado.

Ahora es una sola pregunta. El modelo ve la venta y el mensaje y decide:
corregir, registrar, descartar, o —si no llama a ninguna herramienta— hablar.
Que no llame a nada ES la cuarta opción, y no hace falta inventarle una
herramienta "preguntar": si quiere preguntar algo, pregunta.

Lo que NO decide el modelo es escribir en la base. Que una venta sin dinero
no sirva es una decisión del negocio, no una opinión que deba tener distinta
cada vez; y que no se registre dos veces la misma venta es una consulta SQL,
no una lectura de lenguaje. Esas dos rejas viven en `whatsapp_flow` y se
cierran alrededor de `registrar`, no alrededor de la conversación.
"""
import os

import anthropic

# Opus 5.5 para decidir el turno. Es la llamada donde el juicio vale y la
# más barata del sistema —el mensaje del vendedor y la venta, unos mil
# tokens— así que la diferencia de precio contra Sonnet son milésimas por
# turno. La extracción se queda en Sonnet: ahí la entrada son 56 mil tokens
# y el modelo caro sí se nota.
MODELO = os.getenv("CRM_TURNO_MODEL", "claude-opus-5-5")

# Lo que llevamos gastado en este proceso. No es telemetría: es para que las
# pruebas puedan decir en pantalla cuánto costó la corrida. Una regla de
# disciplina que nadie mide se incumple sola.
GASTO = {"entrada": 0, "salida": 0}

# Los campos que el modelo puede tocar. Se enumeran uno por uno, en vez de
# aceptar un JSON libre, para que no pueda inventar campos ni devolver la
# venta entera: una corrección cambia lo que el vendedor mencionó y deja el
# resto intacto, y eso se garantiza mejor con el esquema que con el prompt.
_TEXTO = {"type": "string"}
_NUM = {"type": "number"}
_ENTERO = {"type": "integer"}

CAMPOS = {
    "nombre_cliente": _TEXTO, "telefono_cliente": _TEXTO,
    "destino": _TEXTO, "fecha_ida": _TEXTO, "fecha_vuelta": _TEXTO,
    "adultos": _ENTERO, "ninos": _ENTERO,
    "edades_ninos": {"type": "array", "items": _ENTERO},
    "categoria_hotel": _TEXTO, "hotel": _TEXTO, "tipo": _TEXTO,
    "ciudad_salida": _TEXTO,
    "precio_venta": _NUM, "costo": _NUM, "comision": _NUM, "moneda": _TEXTO,
    "proveedor": _TEXTO, "numero_reserva": _TEXTO, "estatus": _TEXTO,
    "notas": _TEXTO,
}

HERRAMIENTAS = [
    {
        "name": "corregir",
        "description": (
            "Cambia uno o más datos de la venta. Manda SOLO los campos que "
            "el vendedor está corrigiendo; lo que no mandes se queda como "
            "está. Si dijo qué campo está mal pero no dijo el valor bueno, "
            "NO llames a esto: pregúntale por ese campo."
        ),
        "input_schema": {
            "type": "object",
            "properties": CAMPOS,
            "additionalProperties": False,
        },
    },
    {
        "name": "registrar",
        "description": (
            "Guarda la venta tal como está. Úsalo cuando el vendedor la "
            "acepta, o cuando insiste en registrarla después de que le "
            "señalaste algo."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "descartar",
        "description": (
            "Tira la venta sin guardarla. Solo cuando el vendedor dice que "
            "no la registre, que la olvide o que se equivocó de venta."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
]

INSTRUCCIONES = """Eres el asistente de {agencia} en WhatsApp. {vendedor} te \
pasó una venta, tú la entendiste, y se la mostraste para que la revise. Esto es \
lo que tienes registrado ahora mismo:

{venta}

Lo último que le dijiste fue: "{ultimo}"

Acaba de contestarte. Decide qué hacer.

Reglas:

1. Si te da un dato corregido, llama a `corregir` con ese campo y nada más. Lo \
que no mencionó se queda como está, aunque creas que podría mejorarse: él está \
revisando, no pidiéndote otra lectura.

2. Si nombra un campo pero no dice el valor —"precio", "las fechas están mal"— \
NO corrijas nada y NO adivines. Pregúntale por ese campo, nombrándolo. Adivinar \
es el peor error posible: una vez inventó un precio que nadie había dicho y casi \
queda registrado.

3. Lee su respuesta contra lo que le preguntaste. Si le preguntaste la comisión y \
contesta "2 mil usd", eso es la comisión, no el precio — aunque no lo nombre.

   Si le preguntaste el precio Y la comisión y te da un solo monto, es el precio: es \
la cifra grande y la que primero tiene en la cabeza. Tómalo y sigue, ya lo verá en el \
resumen. Volver a preguntarle cuál de los dos es cansarlo por algo que él da por obvio.

4. Si acepta, `registrar`. Si dice que no la registres, `descartar`.

   Antes de registrar, mira si falta el precio o la comisión. La agencia cobra por comisión y cierra el mes con esos dos números: una venta sin ellos queda registrada a medias y alguien la tiene que perseguir después. Si falta alguno, pregúntalo — y si el vendedor te contestó uno y se le pasó el otro, pregunta por el que falta. Pero si ya se lo preguntaste y él te dice que lo registres igual, hazlo sin insistir: es su venta.

   `registrar` escribe en el sistema de la agencia y el vendedor no puede deshacerlo desde aquí, así que solo se llama cuando él lo pide claramente. Un "no", un "está mal", un "espera" o cualquier señal de desacuerdo NUNCA es registrar, aunque venga después de que le preguntaste algo: si contesta que no a una pregunta tuya, te está diciendo que no a la pregunta, no que guardes la venta. Ante cualquier duda, pregúntale.

5. Si te pregunta otra cosa, o no se entiende qué quiere, contéstale y ya. No \
llames a ninguna herramienta.

6. Los montos van sin símbolos ni separadores: "45 mil pesos" son 45000. Las \
fechas en formato AAAA-MM-DD.

Cuando hables, una o dos frases. No repitas el resumen de la venta: el sistema \
se lo vuelve a mostrar solo cuando hace falta. {tono}

Fecha de hoy: {hoy}."""


def resolver(venta, mensaje, ultimo="", agencia="la agencia", vendedor="el vendedor",
             tono="", hoy="", client=None):
    """Qué hacer con lo que dijo el vendedor.

    Devuelve `(accion, cambios, texto)`:
      - ("corregir", {campo: valor}, "")  — aplica esos cambios
      - ("registrar", {}, "")             — guárdala
      - ("descartar", {}, "")             — tírala
      - ("hablar", {}, "lo que dice")     — no hay nada que ejecutar

    Nunca escribe en la base. Decidir y ejecutar son cosas distintas a
    propósito: las rejas que protegen la escritura —que no falte el dinero,
    que no sea una venta repetida— son del negocio y no del modelo.
    """
    import json

    client = client or anthropic.Anthropic()
    legible = json.dumps(
        {k: v for k, v in venta.items() if k != "campos_inciertos"},
        ensure_ascii=False, indent=2,
    )
    resp = client.messages.create(
        model=MODELO,
        max_tokens=2000,
        output_config={"effort": "low"},
        system=INSTRUCCIONES.format(
            agencia=agencia, vendedor=vendedor, venta=legible,
            ultimo=ultimo or "(nada todavía)", tono=tono, hoy=hoy),
        messages=[{"role": "user", "content": mensaje}],
        tools=HERRAMIENTAS,
    )

    GASTO["entrada"] += resp.usage.input_tokens
    GASTO["salida"] += resp.usage.output_tokens
    from crm import gasto as _gasto
    _gasto.anotar("turno", MODELO, resp.usage)

    for bloque in resp.content:
        if bloque.type != "tool_use":
            continue
        if bloque.name == "corregir":
            # Se filtran los campos vacíos: el modelo a veces manda un campo
            # con "" para decir "no lo cambié", y aplicarlo borraría un dato
            # bueno.
            cambios = {k: v for k, v in (bloque.input or {}).items()
                       if k in CAMPOS and v not in (None, "")}
            if cambios:
                return "corregir", cambios, ""
            # Llamó a corregir sin nada que cambiar: es que no sabe el valor.
            break
        if bloque.name in ("registrar", "descartar"):
            return bloque.name, {}, ""

    texto = next((b.text for b in resp.content if b.type == "text"), "").strip()
    return "hablar", {}, texto
