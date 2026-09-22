"""Dónde viven los archivos de las franquicias.

Vouchers, itinerarios, cotizaciones en PDF. Se guardan en disco, en un
volumen persistente de Railway, y NO en un almacenamiento público tipo S3 o
Blob. La razón no es el costo sino la privacidad: un voucher trae nombre,
teléfono y a veces datos de pasaporte de un cliente que no es nuestro. Con
liga pública, cualquiera que la tenga entra. Aquí los sirve Flask contra la
sesión de la franquicia, así que solo los ve quien debe.

Todo lo que toca el disco pasa por este módulo, que es chico a propósito:
el día que el volumen se quede corto y haya que mover esto a R2 o a S3, el
cambio es de dos funciones y nada más las llama.

`STORAGE_DIR` apunta al volumen montado en Railway. En local cae en
`uploads/`, que ya está en el .gitignore.
"""

import os
import re
import unicodedata
import uuid
from datetime import date
from pathlib import Path

RAIZ = Path(os.getenv("STORAGE_DIR", "uploads")).resolve()

MAX_BYTES = 25 * 1024 * 1024


class ArchivoNoEncontrado(Exception):
    pass


def _nombre_seguro(nombre):
    """Un nombre de archivo que venga de WhatsApp puede traer cualquier cosa.
    Se conserva algo legible para que el vendedor lo reconozca, pero sin
    acentos, espacios ni nada que permita salirse del directorio."""
    limpio = unicodedata.normalize("NFKD", nombre or "")
    limpio = limpio.encode("ascii", "ignore").decode("ascii")
    limpio = re.sub(r"[^A-Za-z0-9._-]+", "_", limpio).strip("._-")
    return (limpio or "archivo")[:80]


def guardar(tenant_id, nombre_original, datos):
    """Escribe el archivo y devuelve su ruta relativa, que es lo que se
    guarda en la base. Nunca se guarda la ruta absoluta: cambia entre el
    volumen de Railway y una máquina local."""
    if len(datos) > MAX_BYTES:
        raise ValueError("el archivo excede el tamaño permitido")

    hoy = date.today()
    relativa = Path(
        str(tenant_id),
        f"{hoy:%Y-%m}",
        f"{uuid.uuid4().hex[:12]}-{_nombre_seguro(nombre_original)}",
    )
    destino = RAIZ / relativa
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(datos)
    return relativa.as_posix()


def ruta_absoluta(relativa):
    """Resuelve una ruta guardada, verificando que no se salga de la raíz.

    La comprobación importa porque la ruta viaja por la base de datos y un
    día podría venir de otro lado: sin esto, un `../../` bien puesto serviría
    cualquier archivo del servidor.
    """
    destino = (RAIZ / relativa).resolve()
    if RAIZ not in destino.parents and destino != RAIZ:
        raise ArchivoNoEncontrado("ruta fuera del almacén")
    if not destino.is_file():
        raise ArchivoNoEncontrado("el archivo ya no está")
    return destino


def leer(relativa):
    return ruta_absoluta(relativa).read_bytes()


def borrar(relativa):
    try:
        ruta_absoluta(relativa).unlink()
        return True
    except ArchivoNoEncontrado:
        return False
