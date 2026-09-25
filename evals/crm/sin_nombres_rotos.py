# -*- coding: utf-8 -*-
"""Que no haya nombres que no existen. Gratis, sin hablar con el modelo.

`py_compile` —que es lo que corríamos antes de cada PR— solo revisa que el
archivo sea Python válido. Una función que se usa sin importar compila
perfecto y truena la primera vez que un usuario pasa por esa línea.

Nos pasó dos veces el mismo día:

  - `motivo_por_numero` se usó sin importarla, y cancelar una venta empezó a
    contestar "algo falló de mi lado". El PR estaba verde.
  - `abort` nunca se importó en `app.py`, y `verify_tenant_access` —la
    función que impide que una franquicia vea las conversaciones de otra—
    llevaba desde siempre devolviendo un 500 en vez de un 403. Once
    endpoints la llaman.

Esto corre pyflakes y falla SOLO con nombres indefinidos. Lo demás que
reporta —importes sin usar, variables asignadas y nunca leídas— es ruido
para este propósito: molesta, no rompe. Una revisión que grita por todo se
acaba ignorando, y entonces no revisa nada.
"""
import os
import subprocess
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(os.path.dirname(AQUI))

# Lo que se despliega. Los scripts sueltos y las pruebas no van: que un
# script de mantenimiento tenga un nombre roto lo descubre quien lo corre,
# no un vendedor a media venta.
OBJETIVOS = ["app.py", "db.py", "chat.py", "crm"]


def main():
    try:
        salida = subprocess.run(
            [sys.executable, "-m", "pyflakes"] + OBJETIVOS,
            cwd=RAIZ, capture_output=True, text=True,
        )
    except FileNotFoundError:
        print("pyflakes no está instalado: pip install pyflakes")
        return 1

    if "No module named pyflakes" in salida.stderr:
        print("pyflakes no está instalado: pip install pyflakes")
        return 1

    rotos = [l for l in salida.stdout.splitlines() if "undefined name" in l]

    print("=" * 74)
    print("Nombres que no existen")
    print("=" * 74)
    if not rotos:
        print("\nNinguno. Todo lo que se usa está definido o importado.\n")
        return 0

    print()
    for linea in rotos:
        print(f"  {linea}")
    print(f"\n{len(rotos)} nombre(s) indefinido(s). Eso truena en producción,")
    print("no al compilar.\n")
    return 1


if __name__ == "__main__":
    sys.exit(main())
