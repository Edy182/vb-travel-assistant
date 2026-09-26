# -*- coding: utf-8 -*-
"""Escenarios de la solicitud 7. Uso: python prueba.py  |  python prueba.py parte1|parte2 <db>"""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import grafo

PDF = ("itinerario.pdf", b"%PDF-1.4 contenido A")
OTRO = ("IMG-20270310-WA0007.pdf", b"%PDF-1.4 contenido B")
ECO = ("itinerario_completo_samurai.pdf", b"%PDF-1.4 contenido C")
resultados = []


def verificar(nombre, obtenido, debe_contener):
    ok = debe_contener.lower() in obtenido.lower()
    resultados.append(ok)
    print(("OK   " if ok else "FALLA"), nombre, "->", obtenido)


if len(sys.argv) > 1 and sys.argv[1] in ("parte1", "parte2"):
    app = grafo.construir(sys.argv[2])
    if sys.argv[1] == "parte1":
        print(grafo.mensaje(app, "hilo-reinicio", "Es su itinerario", OTRO))
    else:
        print(grafo.mensaje(app, "hilo-reinicio", "Duarte"))
    sys.exit(0)

db = os.path.join(tempfile.mkdtemp(), "checkpoints.sqlite")
app = grafo.construir(db)

# 1. El mensaje nombra al cliente: se guarda directo (regla 1)
verificar("1 nombra al cliente", grafo.mensaje(app, "h1", "es el itinerario de Javier Duarte", PDF),
          "Guardé el itinerario en la venta de Javier Duarte")

# 2. Sin nombre: pregunta y la respuesta corta se conecta con el archivo (regla 2)
p = grafo.mensaje(app, "h2", "Es su itinerario", OTRO)
verificar("2a pregunta de quién", p, "PREGUNTA")
verificar("2b respuesta corta 'Duarte'", grafo.mensaje(app, "h2", "Duarte"), "Guardé")

# 3. Dos coincidencias: pregunta cuál (regla 3)
p = grafo.mensaje(app, "h3", "es el itinerario de Javier", ("otro.pdf", b"%PDF-1.4 D"))
verificar("3a pregunta cuál", p, "Javier Duarte Carmona a Japón o Javier Ruiz Soto")
verificar("3b elige 'Ruiz'", grafo.mensaje(app, "h3", "Ruiz"), "Javier Ruiz Soto")

# 4. Mismo archivo dos veces: no se duplica (regla 6)
grafo.mensaje(app, "h4a", "es el itinerario de Norma", ("n.pdf", b"%PDF-1.4 N"))
verificar("4 mismo archivo dos veces",
          grafo.mensaje(app, "h4b", "es el itinerario de Norma", ("n.pdf", b"%PDF-1.4 N")),
          "no lo dupliqué")

# 5. WhatsApp rellena el mensaje con el nombre del archivo
verificar("5 mensaje = nombre del archivo",
          grafo.mensaje(app, "h5", "itinerario_completo_samurai.pdf", ECO), "PREGUNTA")

# 6. Reinicio: la pregunta y la respuesta ocurren en PROCESOS distintos
py = sys.executable
r1 = subprocess.run([py, __file__, "parte1", db], capture_output=True, text=True, encoding="utf-8")
verificar("6a proceso 1 pregunta", r1.stdout, "PREGUNTA")
r2 = subprocess.run([py, __file__, "parte2", db], capture_output=True, text=True, encoding="utf-8")
verificar("6b proceso 2 reanuda", r2.stdout, "Guardé")

print(f"\n{sum(resultados)}/{len(resultados)} escenarios OK")
print("modelo:", grafo.USO, "(solo este proceso)")
