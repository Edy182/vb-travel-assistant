# -*- coding: utf-8 -*-
"""Graba lo que contesta el modelo y después lo reproduce sin pagarlo.

La suite de conversación cuesta $0.36 y se corría entera cada vez que se
tocaba el código, aunque el modelo no tuviera nada nuevo que decidir. En una
tarde de seis cambios eso son dos dólares por verificar la misma cañería seis
veces.

Con las grabaciones puestas, un cambio de código se verifica **gratis y en
segundos**. Solo se paga cuando cambia algo que el modelo tiene que volver a
decidir.

**Lo que impide el verde falso.** La llave de cada grabación incluye el
prompt de sistema, el modelo y las herramientas. Si tocas cualquiera de los
tres, la grabación deja de corresponder, no aparece, y la prueba se detiene
diciéndote que hay que volver a grabar. No se puede cambiar un prompt y ver
un 26/26 que en realidad no probó nada.

**Lo que NO prueba, y hay que decirlo cada vez.** Reproduciendo se mide el
código: el enrutado, las rejas, lo que se escribe en la base, los permisos.
No se mide si el modelo sigue decidiendo bien, porque su respuesta está
congelada. Tampoco detecta la intermitencia —el "Precio" que fallaba una de
cada cinco veces quedaría grabado en su versión buena y siempre pasaría—.
Para eso está la corrida real.

    python evals/crm/conversacion.py                 # reproduce, gratis
    python evals/crm/conversacion.py --grabar        # llama al modelo y graba
    python evals/crm/conversacion.py --real          # llama al modelo, sin grabar
"""
import hashlib
import json
import os
import re
from types import SimpleNamespace

AQUI = os.path.dirname(os.path.abspath(__file__))
CARPETA = os.path.join(AQUI, "grabaciones")


class FaltaGrabacion(Exception):
    """Se pidió reproducir algo que no está grabado."""


def _llave(metodo, kwargs):
    """Huella de la llamada. Cambia si cambia cualquier cosa que importe.

    Entra el modelo, el prompt de sistema, los mensajes, las herramientas y
    el esfuerzo. Que el prompt entre es lo que hace honesta a la grabación:
    tocarlo la invalida sola.
    """
    h = hashlib.sha256()
    h.update(metodo.encode("utf-8"))
    for campo in ("model", "system", "messages", "tools", "output_config",
                  "max_tokens"):
        crudo = json.dumps(_canonico(kwargs.get(campo)), sort_keys=True,
                           default=str, ensure_ascii=False)
        h.update(_sin_ids_volatiles(crudo).encode("utf-8"))
    return h.hexdigest()[:24]


def _canonico(valor):
    """La misma llamada escrita igual, venga del SDK o de una grabación.

    Al grabar, el historial de la conversación lleva objetos del SDK
    (`ToolUseBlock(...)`); al reproducir lleva los míos. Convertidos a texto
    con `str()` se ven distintos aunque digan exactamente lo mismo, y eso
    bastaba para que la llave no coincidiera nunca en los casos que usan
    herramientas.

    Así que la llave no depende de cómo se imprime un objeto, sino de los
    campos que de verdad importan.
    """
    if isinstance(valor, dict):
        return {k: _canonico(v) for k, v in valor.items()}
    if isinstance(valor, (list, tuple)):
        return [_canonico(v) for v in valor]
    if hasattr(valor, "type"):
        campos = ("type", "name", "input", "text", "tool_use_id",
                  "content", "id")
        return {c: _canonico(getattr(valor, c))
                for c in campos if hasattr(valor, c)}
    return valor


def _sin_ids_volatiles(texto):
    """Quita los identificadores que la API inventa en cada llamada.

    Cada `tool_use` trae un id aleatorio —`toolu_01JqA2T1...`— que viaja en
    el historial de la conversación. No significa nada para lo que el modelo
    decide, es cañería; pero entraba en la llave y hacía que la misma prueba
    pidiera una grabación distinta en cada corrida. Se sustituyen por su
    posición, que sí es estable.
    """
    vistos = {}

    def reemplazo(m):
        return vistos.setdefault(m.group(0), f"tool_{len(vistos)}")

    return re.sub(r"toolu_[A-Za-z0-9]+", reemplazo, texto)


def _a_dict(resp, output_format=None):
    """Lo mínimo de una respuesta que el código de producción llega a leer."""
    bloques = []
    for b in resp.content:
        if b.type == "tool_use":
            bloques.append({"type": "tool_use", "id": getattr(b, "id", "t0"),
                            "name": b.name, "input": b.input})
        elif b.type == "text":
            bloques.append({"type": "text", "text": b.text})
    guardado = {
        "content": bloques,
        "usage": {"input_tokens": resp.usage.input_tokens,
                  "output_tokens": resp.usage.output_tokens},
    }
    analizado = getattr(resp, "parsed_output", None)
    if analizado is not None:
        guardado["parsed"] = analizado.model_dump(mode="json")
    return guardado


def _a_objeto(d, output_format=None):
    resp = SimpleNamespace(
        content=[SimpleNamespace(**b) for b in d["content"]],
        usage=SimpleNamespace(**d["usage"]),
    )
    if output_format is not None and "parsed" in d:
        resp.parsed_output = output_format(**d["parsed"])
    return resp


class Grabadora:
    """Se pasa donde el código espera un cliente de Anthropic.

    `modo` es "reproducir" (lee del archivo y nunca paga), "grabar" (llama de
    verdad y guarda) o "real" (llama de verdad y no guarda).
    """

    def __init__(self, caso_id, modo="reproducir", desde_cero=False):
        self.caso_id = caso_id
        self.modo = modo
        self.ruta = os.path.join(CARPETA, f"{caso_id}.json")
        self.grabado = {}
        if not desde_cero and modo != "real" and os.path.exists(self.ruta):
            with open(self.ruta, encoding="utf-8") as f:
                self.grabado = json.load(f)
        self.nuevo = dict(self.grabado) if modo == "grabar" else {}
        # Para poder decir en pantalla cuánto se reusó y cuánto se pagó.
        self.reusadas = 0
        self.nuevas = 0
        self._real = None
        self.messages = _Messages(self)

    def cliente_real(self):
        if self._real is None:
            import anthropic
            self._real = anthropic.Anthropic()
        return self._real

    def guardar(self):
        if self.modo != "grabar":
            return
        os.makedirs(CARPETA, exist_ok=True)
        with open(self.ruta, "w", encoding="utf-8", newline="\n") as f:
            json.dump(self.nuevo, f, ensure_ascii=False, indent=2,
                      sort_keys=True)
            f.write("\n")


class _Messages:
    """Imita `client.messages` con los dos métodos que el CRM usa."""

    def __init__(self, grabadora):
        self.g = grabadora

    def create(self, **kwargs):
        return self._llamar("create", kwargs)

    def parse(self, **kwargs):
        return self._llamar("parse", kwargs, kwargs.get("output_format"))

    def _llamar(self, metodo, kwargs, output_format=None):
        g = self.g
        llave = _llave(metodo, kwargs)

        if g.modo == "reproducir":
            if llave not in g.grabado:
                raise FaltaGrabacion(
                    f"el caso '{g.caso_id}' pide una respuesta que no está "
                    f"grabada.\n\n"
                    f"  Pasa cuando cambias un prompt, el modelo o una "
                    f"herramienta: la grabación vieja ya no corresponde, y "
                    f"dejarla pasar sería un verde que no probó nada.\n\n"
                    f"  Vuelve a grabar este caso (llama al modelo, cuesta "
                    f"unos centavos):\n\n"
                    f"      python evals/crm/conversacion.py --grabar "
                    f"--caso {g.caso_id}\n"
                )
            return _a_objeto(g.grabado[llave], output_format)

        if os.getenv("CRM_VOLCAR_LLAVES"):
            destino = os.getenv("CRM_VOLCAR_LLAVES")
            os.makedirs(destino, exist_ok=True)
            n = len(os.listdir(destino))
            with open(os.path.join(destino, f"{n:02d}.json"), "w",
                      encoding="utf-8") as f:
                json.dump({k: kwargs.get(k) for k in
                           ("model", "system", "messages", "tools",
                            "output_config", "max_tokens")},
                          f, ensure_ascii=False, indent=2, default=str,
                          sort_keys=True)

        # Grabando, lo que ya está grabado no se vuelve a pagar. Cambiar un
        # prompt invalida solo los casos que lo usan —la llave lo sabe— así
        # que regrabar los 27 para arreglar cinco era tirar el resto. Esto no
        # es muestrear a ojo: es exacto, porque la llave dice cuáles siguen
        # correspondiendo.
        if g.modo == "grabar" and llave in g.grabado:
            g.reusadas += 1
            return _a_objeto(g.grabado[llave], output_format)

        resp = getattr(g.cliente_real().messages, metodo)(**kwargs)
        if g.modo == "grabar":
            g.nuevo[llave] = _a_dict(resp, output_format)
            g.nuevas += 1
        return resp
