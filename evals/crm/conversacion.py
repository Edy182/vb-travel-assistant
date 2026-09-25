# -*- coding: utf-8 -*-
"""Regresión de la conversación completa.

Los otros dos conjuntos miden piezas sueltas: `run.py` mide qué entiende el
modelo de un material, `clasificador.py` mide qué entiende de una respuesta.
Ninguno toca el camino donde de verdad se rompió todo — confirmar, preguntar,
contestar, corregir, registrar — y por eso cada bug de esa costura lo
encontró Edgar escribiendo por WhatsApp en vez de una prueba.

Corre contra los modelos de verdad y el tenant de pruebas, no contra
simulacros: los fallos vivían justo en la juntura entre entender y ejecutar,
y un simulacro no la toca.

    venv/Scripts/python.exe evals/crm/conversacion.py
    venv/Scripts/python.exe evals/crm/conversacion.py --origen real
    venv/Scripts/python.exe evals/crm/conversacion.py --caso comision_sin_nombrar

## Qué se afirma

El estado, no la prosa. El bot redacta distinto cada vez y exigirle una
frase literal haría la prueba frágil por la razón equivocada. Así que se
afirma qué quedó en el borrador (`campos`), si se registró la venta
(`registrada`), y qué reja se disparó (`pide`).

`pide` se detecta con frases que son NUESTRAS, no del modelo: "Antes de
registrarla: no encontré", "Esa venta ya está registrada", "Puedes subirlo
aquí". Están escritas a mano en el código, así que compararlas es estable.
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from dotenv import load_dotenv

load_dotenv()

# Lo que gasta la prueba no es gasto de producción. Sin esto, las
# llamadas de una corrida aparecen en el reporte de la franquicia y
# el costo por venta sale varias veces más alto de lo real.
os.environ["CRM_REGISTRAR_GASTO"] = "0"

# Lo que gasta la prueba no es gasto de producción. Sin esto, las 22
# llamadas de una corrida aparecen en el reporte de la franquicia y el
# costo por venta sale diez veces más alto de lo real.
os.environ["CRM_REGISTRAR_GASTO"] = "0"

import db  # noqa: E402
from crm.whatsapp_flow import manejar_mensaje, manejar_lote  # noqa: E402

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ_REPO = os.path.dirname(os.path.dirname(AQUI))

# El tenant de pruebas. Nunca el 1: durante el desarrollo se confirmó por
# accidente una venta que Edgar estaba capturando en vivo, y eso no se puede
# volver a permitir desde un script automático.
TENANT = int(os.getenv("CRM_EVAL_TENANT", "2"))
VENDEDOR = int(os.getenv("CRM_EVAL_VENDEDOR", "4"))

# Frases nuestras, no del modelo. Cada una identifica una rama del flujo.
REJAS = {
    # Se llamaba "dinero" cuando solo preguntaba por el precio y la
    # comisión. Ahora la misma reja pide el apellido del titular, si la
    # venta ya se vendió y hasta cuándo hay que liquidarla, así que el
    # nombre viejo mentía. La frase también cambió: decía "no encontré X",
    # que dejó de ser verdad con la fecha límite —ésa no está en ningún
    # documento, no es que no se haya encontrado—.
    "faltantes": "Antes de registrarla me falta algo",
    "valor": "Entendí que hay algo que corregir, pero no cuál",
    "duplicado": "Esa venta ya está registrada",
    "liga": "Puedes subirlo aquí",
    "que_corregir": "Dime qué está mal y lo corrijo",
    "descartada": "De acuerdo, no la registro",
    "resuelta": "Esa venta ya se resolvió",
}


def _rama(texto):
    """Qué reja contestó, o None si fue un resumen o texto libre."""
    for nombre, frase in REJAS.items():
        if frase in texto:
            return nombre
    if texto.startswith("Registrada"):
        return "registrada"
    # El resumen siempre cierra con esa pregunta, la pone `_pedir_confirmacion`.
    # Todo lo demás es el bot hablando con sus propias palabras, que desde la
    # reescritura es una rama de verdad y no un hueco.
    if "registro así" in texto:
        return "resumen"
    return "hablando"


def _limpiar():
    """Deja el tenant de pruebas en cero antes de cada caso.

    También se borran las ventas, no solo lo pendiente: sin eso el aviso de
    duplicado se dispara con la venta que dejó el caso anterior y los casos
    dejan de ser independientes. Pasó en la primera corrida.
    """
    for e in db.listar_extracciones(TENANT, "pendiente", limite=50):
        db.descartar_extraccion(e["id"], TENANT)
    conn = db._pool.getconn()
    try:
        with conn.cursor() as cur:
            # `pagos` va antes que `ventas` y con la misma razón: un abono
            # del caso anterior le cambiaría el saldo al siguiente y el
            # fallo parecería del producto.
            for tabla in ("documentos", "pagos", "extracciones", "ventas",
                          "clientes"):
                donde = ("venta_id IN (SELECT id FROM ventas WHERE tenant_id = %s)"
                         if tabla == "documentos" else "tenant_id = %s")
                cur.execute(f"DELETE FROM {tabla} WHERE {donde}", (TENANT,))
        conn.commit()
    finally:
        db._pool.putconn(conn)


def _borrador(extraccion_id):
    e = db.get_extraccion(extraccion_id, TENANT) if extraccion_id else None
    if not e:
        return {}
    return e.get("confirmado") or e.get("propuesta") or {}


def _quitar_acentos(t):
    import unicodedata
    t = unicodedata.normalize("NFKD", t or "")
    return "".join(c for c in t if not unicodedata.combining(c))


def _igual(esperado, obtenido):
    """Compara como lo haría una persona: 2000, 2000.0 y Decimal('2000.00')
    son lo mismo. El Decimal viene de Postgres cuando se afirma sobre una
    venta ya registrada, y sin esto cuatro casos buenos salían en rojo."""
    from decimal import Decimal
    numeros = (int, float, Decimal)
    if isinstance(esperado, numeros) and isinstance(obtenido, numeros):
        return float(esperado) == float(obtenido)
    return str(esperado).strip().lower() == str(obtenido).strip().lower()


# Ids fijos para las ventas sembradas. Sin esto, cada corrida les da un id
# nuevo, ese id viaja en el resultado de `buscar_ventas`, y el resultado
# entra en la llave de la grabación: la misma prueba pedía una grabación
# distinta cada vez. Una prueba que no es reproducible no se puede grabar.
ID_BASE = 900000

# Cuántas llamadas se reusaron de la grabación y cuántas hubo que pagar.
REUSADAS = 0
NUEVAS = 0


def _sembrar_venta(v, n=0):
    """Mete una venta ya registrada en el tenant de pruebas, con id fijo."""
    conn = db._pool.getconn()
    try:
        with conn.cursor() as cur:
            cliente_id = ID_BASE + n
            cur.execute("""
                INSERT INTO clientes (id, tenant_id, nombre, telefono)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET nombre = EXCLUDED.nombre
            """, (cliente_id, TENANT, v.get("cliente", "Cliente"),
                  v.get("telefono")))
            # created_at fija, y DISTINTA por venta. Fija porque la fecha de
            # registro viaja en lo que ve el modelo, y una grabación de hoy
            # no serviría mañana. Distinta porque `buscar_ventas` ordena por
            # ella: con dos ventas a la misma hora el orden es indefinido y
            # cambiaba entre corridas, lo que bastaba para que la grabación
            # dejara de corresponder.
            cur.execute("""
                INSERT INTO ventas (id, tenant_id, vendedor_id, cliente_id, destino,
                    fecha_ida, fecha_vuelta, adultos, ninos, hotel, ciudad_salida,
                    precio_venta, comision, moneda, proveedor, numero_reserva,
                    estatus, notas, folio, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s)
            """, (ID_BASE + n, TENANT, v.get("vendedor_id", VENDEDOR), cliente_id,
                  v.get("destino", ""), v.get("fecha_ida"), v.get("fecha_vuelta"),
                  v.get("adultos", 0), v.get("ninos", 0), v.get("hotel", ""),
                  v.get("ciudad_salida", ""), v.get("precio_venta"),
                  v.get("comision"), v.get("moneda", "MXN"),
                  v.get("proveedor", ""), v.get("numero_reserva", ""),
                  v.get("estatus", "vendida"), v.get("notas", ""),
                  v.get("folio"), f"2026-09-01T{12 + n:02d}:00:00+00"))
        conn.commit()
    finally:
        db._pool.putconn(conn)


def _sembrar_documento(venta_id, d):
    """Un documento ya guardado en una venta, con lo que dice.

    No se guarda un archivo de verdad: lo que se prueba es que el bot lea el
    texto y sepa devolver el archivo, no que el disco funcione.
    """
    db.guardar_documento(
        venta_id, TENANT, d.get("nombre", "documento.pdf"),
        d.get("ruta", "eval/documento.pdf"), tipo=d.get("tipo", "otro"),
        subido_por=VENDEDOR, texto=d.get("texto"))


def _sembrar_ultima_consulta(texto):
    conn = db._pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE vendedores SET ultima_conversacion = %s "
                        "WHERE id = %s", (texto, VENDEDOR))
        conn.commit()
    finally:
        db._pool.putconn(conn)


def _venta_en_base(cliente):
    """La venta sembrada de ese cliente, para afirmar sobre ella."""
    filas = db.buscar_ventas(TENANT, cliente, limite=1)
    return filas[0] if filas else {}


def _turno_con_archivo(tenant, vendedor, turno, db, client):
    """Simula que llegó un archivo por WhatsApp, con lo que haya escrito el
    vendedor junto a él.

    Todos los demás turnos pasan por `manejar_mensaje`, que nunca ve un
    archivo llegar. Esto ejercita `manejar_lote`, el camino real de
    producción — es el que se saltaba lo que el usuario escribía y trataba
    cualquier PDF suelto como venta nueva.

    El contenido del PDF no importa para la mayoría de los casos —el
    clasificador de la venta existente solo lee el texto que lo acompaña, no
    el archivo, y basta la firma para que `es_pdf` lo reconozca—. Cuando SÍ
    importa —probar que el texto se transcribe y queda disponible para
    preguntas después, que es justo lo que falló en producción con el
    itinerario de Javier— el turno trae `archivo.ruta_local` apuntando a un
    PDF de verdad del repo.
    """
    from crm import almacen

    archivo = turno["archivo"]
    ruta_local = archivo.get("ruta_local")
    if ruta_local:
        with open(os.path.join(RAIZ_REPO, ruta_local), "rb") as f:
            datos = f.read()
    else:
        datos = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj<<>>endobj\n%%EOF"
    ruta = almacen.guardar(TENANT, archivo.get("nombre", "documento.pdf"), datos)
    mensajes = [{
        "texto": turno.get("vendedor", ""),
        "archivo_path": ruta,
        "archivo_nombre": archivo.get("nombre", "documento.pdf"),
        "content_type": archivo.get("content_type", "application/pdf"),
    }]
    return manejar_lote(tenant, vendedor, mensajes, db=db, client=client)


def correr_caso(caso, verboso=False, modo="reproducir", desde_cero=False):
    """Devuelve (fallos, segundos). Un fallo es (turno, qué, esperado, obtenido)."""
    t0 = time.time()
    _limpiar()
    fallos = []

    # Ventas que ya existen antes de que empiece el diálogo. Las necesitan
    # los casos de consulta: preguntar "¿cuándo sale Javier?" no significa
    # nada contra una base vacía.
    for n, v in enumerate(caso.get("ventas_previas") or []):
        _sembrar_venta(v, n)
        for d in (v.get("documentos") or []):
            _sembrar_documento(ID_BASE + n, d)

    # Lo que el bot le dijo al vendedor en el mensaje anterior. Lo necesitan
    # los casos donde su respuesta es corta —"Cotizada", "Sí"— y solo se
    # entiende junto a la pregunta que la provocó.
    _sembrar_ultima_consulta(caso.get("ultima_consulta", ""))

    eid = None
    if caso.get("propuesta"):
        eid = db.crear_extraccion(
            TENANT, caso.get("material", "caso de regresión"),
            caso.get("origen_material", "export"),
            dict(caso["propuesta"]), "eval", vendedor_id=VENDEDOR)

    from grabadora import Grabadora
    grabadora = Grabadora(caso["id"], modo=modo, desde_cero=desde_cero)

    tenant = {"id": TENANT, "name": "Agencia de Pruebas"}
    vendedor = {"id": VENDEDOR, "nombre": "Vendedor de pruebas",
                "es_dueno": True,
                "ultima_conversacion": caso.get("ultima_consulta", "")}

    from grabadora import FaltaGrabacion

    for i, turno in enumerate(caso["turnos"], 1):
        try:
            if turno.get("archivo"):
                respuesta = _turno_con_archivo(tenant, vendedor, turno,
                                               db=db, client=grabadora)
            else:
                respuesta = manejar_mensaje(
                    tenant, vendedor, turno.get("vendedor", ""), db=db,
                    boton=turno.get("boton", ""), client=grabadora)
        except FaltaGrabacion:
            # Un hueco no aborta la corrida entera: se anota y se sigue, para
            # que UNA pasada gratis diga todos los casos que hay que regrabar
            # en vez de solo el primero.
            fallos.append((i, "falta grabación", "grabado",
                           "cambió el prompt"))
            break
        texto = respuesta.texto

        # Lo mismo que hace app.py::_responder_vendedor. Sin esto la
        # corrección y el clasificador se quedan ciegos — que era el bug.
        # Una sola memoria y cuelga del vendedor, como en producción.
        db.recordar_conversacion(VENDEDOR, TENANT,
                                 turno.get("vendedor", ""), texto)
        vendedor["ultima_conversacion"] = (
            f"Te dijo: {turno.get('vendedor', '')}\nTú contestaste: {texto}")
        pend = db.listar_extracciones(TENANT, "pendiente", limite=1,
                                      vendedor_id=VENDEDOR)
        if pend:
            eid = pend[0]["id"]

        espera = turno.get("espera") or {}
        rama = _rama(texto)

        if verboso:
            etq = f"[{turno.get('boton')}]" if turno.get("boton") else repr(turno.get("vendedor", ""))
            print(f"    turno {i} {etq} -> {rama or 'resumen'}: {texto.splitlines()[0][:90]}")

        if "pide" in espera and rama != espera["pide"]:
            fallos.append((i, "rama", espera["pide"], rama or "resumen"))

        if espera.get("registrada") and rama != "registrada":
            fallos.append((i, "no se registró", "registrada", rama or "resumen"))
        if espera.get("registrada") is False and rama == "registrada":
            fallos.append((i, "se registró de más", "no registrada", "registrada"))

        for cliente, campos in (espera.get("venta") or {}).items():
            fila = _venta_en_base(cliente)
            for campo, valor in campos.items():
                if not _igual(valor, fila.get(campo)):
                    fallos.append((i, f"venta de {cliente}: {campo}",
                                   valor, fila.get(campo)))

        for frase in (espera.get("dice") or []):
            if _quitar_acentos(frase.lower()) not in _quitar_acentos(texto.lower()):
                fallos.append((i, "no lo dijo", frase, texto[:70]))

        for cliente, cuantos in (espera.get("documentos") or {}).items():
            fila = _venta_en_base(cliente)
            hay = len(db.listar_documentos(fila.get("id", 0), TENANT))
            if hay != cuantos:
                fallos.append((i, f"documentos de {cliente}", cuantos, hay))

        for campo, valor in (espera.get("campos") or {}).items():
            obtenido = _borrador(eid).get(campo)
            if not _igual(valor, obtenido):
                fallos.append((i, campo, valor, obtenido))

        for campo in (espera.get("sin_tocar") or []):
            antes = (caso.get("propuesta") or {}).get(campo)
            if not _igual(antes, _borrador(eid).get(campo)):
                fallos.append((i, f"{campo} (no debía cambiar)", antes,
                               _borrador(eid).get(campo)))

    _limpiar()
    grabadora.guardar()
    global REUSADAS, NUEVAS
    REUSADAS += grabadora.reusadas
    NUEVAS += grabadora.nuevas
    return fallos, time.time() - t0


def _tomar_el_tenant():
    """Una sola corrida a la vez sobre el tenant de pruebas.

    Dos procesos a la vez se pisan de una forma que engaña: cada uno limpia
    los datos del otro y `_pendiente_vigente` levanta la venta ajena, así que
    salen fallos con valores de otro caso —un precio de Los Cabos dentro del
    caso de Japón— y se ven como bugs del producto. Pasó, y costó un rato
    entender que no lo era.

    El candado es de sesión y se suelta solo al morir el proceso.
    """
    conn = db._pool.getconn()
    with conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", (770_000 + TENANT,))
        if not cur.fetchone()[0]:
            print("Ya hay otra corrida usando el tenant de pruebas. "
                  "Espera a que termine.")
            sys.exit(3)
    # La conexión NO se devuelve al pool: el candado vive con ella.


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--caso",
                    help="corre solo esos ids, separados por coma. Varios en "
                         "una corrida y no una por caso: el tope de gasto "
                         "vive en el proceso, así que ocho procesos son ocho "
                         "topes de un dólar y no uno")
    ap.add_argument("--origen", choices=("real", "sintetico"),
                    help="real = pasó en producción; sintetico = generado")
    ap.add_argument("-v", "--verboso", action="store_true")
    ap.add_argument("--grabar", action="store_true",
                    help="llama al modelo de verdad y guarda lo que contesta")
    ap.add_argument("--real", action="store_true",
                    help="llama al modelo de verdad sin usar ni guardar grabaciones")
    ap.add_argument("--tope", type=float, metavar="USD",
                    help="corta la corrida al llegar a ese gasto. Cuenta "
                         "TODAS las llamadas —turno, enrutador, "
                         "clasificador, extracción y consulta—, no solo la "
                         "del turno, que es lo único que sumaba el reporte "
                         "de abajo")
    ap.add_argument("--regrabar", action="store_true",
                    help="tira las grabaciones y las vuelve a hacer todas "
                         "($0.38). Para refrescarlas de vez en cuando: si no, "
                         "una grabación puede quedarse un año sin que nadie "
                         "compruebe que el modelo sigue contestando igual")
    args = ap.parse_args()

    db.init_db()
    _tomar_el_tenant()
    with open(os.path.join(AQUI, "casos_conversacion.json"), encoding="utf-8") as f:
        cfg = json.load(f)

    casos = cfg["casos"]
    if args.caso:
        pedidos = [x.strip() for x in args.caso.split(",") if x.strip()]
        casos = [c for c in casos if c["id"] in pedidos]
        faltantes = set(pedidos) - {c["id"] for c in casos}
        if faltantes:
            print("no existen:", ", ".join(sorted(faltantes)))
            sys.exit(2)
    if args.origen:
        casos = [c for c in casos if c.get("origen") == args.origen]
    if not casos:
        print("ningún caso coincide")
        sys.exit(2)

    modo = ("grabar" if (args.grabar or args.regrabar)
            else ("real" if args.real else "reproducir"))

    # El freno. Va antes de la primera llamada y cuenta todas: si algo se
    # desmadra, la corrida se corta sola en vez de confiar en que el
    # estimado de antes siga valiendo.
    if args.tope:
        from crm.gasto import poner_tope
        poner_tope(args.tope)
        print(f"Tope de gasto: ${args.tope:.2f} — al llegar, se corta")

    print("=" * 78)
    print(f"Regresión de conversación — {len(casos)} casos · modo {modo}")
    print("=" * 78)

    from crm.gasto import TopeExcedido

    malos = []
    cortado = None
    for n, caso in enumerate(casos, 1):
        marca = "real" if caso.get("origen") == "real" else "sint"
        try:
            fallos, seg = correr_caso(caso, verboso=args.verboso, modo=modo,
                                      desde_cero=args.regrabar)
        except TopeExcedido as e:
            cortado = (n, caso["id"], str(e))
            break
        estado = "OK" if not fallos else f"FALLA ({len(fallos)})"
        print(f"\n[{n}/{len(casos)}] {marca} · {caso['id']} ({seg:.0f}s) {estado}")
        if fallos:
            malos.append((caso, fallos))
            for turno, que, esperado, obtenido in fallos:
                print(f"      turno {turno} · {que}: esperaba {esperado!r}, obtuvo {obtenido!r}")

    print("\n" + "=" * 78)
    for origen in ("real", "sintetico"):
        del_tipo = [c for c in casos if c.get("origen") == origen]
        if not del_tipo:
            continue
        fallados = sum(1 for c, _ in malos if c.get("origen") == origen)
        print(f"  {origen:9s} {len(del_tipo) - fallados}/{len(del_tipo)} sin fallos")
    print(f"  {'TOTAL':9s} {len(casos) - len(malos)}/{len(casos)}")

    # Lo que costó, en pantalla y en dólares. La disciplina de no correr la
    # suite completa por cada cambio de redacción solo se sostiene si el
    # precio se ve; una regla que nadie mide se incumple sola.
    from crm.turno import GASTO, MODELO as M
    precio = {"claude-opus-5-5": (4, 20), "claude-opus-5": (5, 25),
              "claude-sonnet-5": (2, 10), "claude-haiku-4-5": (1, 5)}
    ent, sal = precio.get(M, (4, 20))
    costo = GASTO["entrada"] * ent / 1e6 + GASTO["salida"] * sal / 1e6
    # El de verdad: cuenta las cinco piezas que hablan con el modelo, no
    # solo el turno. `costo` se queda para la línea de "habría costado".
    from crm.gasto import ACUMULADO
    real = ACUMULADO["usd"]
    if modo == "reproducir":
        # Los tokens que trae la grabación son los de cuando se grabó. Decir
        # que esta corrida costó eso sería mentir sobre el único número que
        # hay que vigilar.
        print("\n  costó $0.00 — reproducido, no se llamó al modelo")
        print(f"  (habría costado ${costo:.2f} en real)")
        print("\n  OJO: esto midió el CÓDIGO, no el modelo. Sus respuestas")
        print("  están congeladas, así que no detecta si empezó a decidir")
        print("  distinto, ni la intermitencia. Para eso, --real.")
    elif modo == "grabar":
        # Grabando, lo que ya estaba no se vuelve a pagar: cambiar un prompt
        # invalida solo los casos que lo usan y la llave sabe cuáles.
        print(f"\n  se reusaron {REUSADAS} llamadas ya grabadas; "
              f"se pagaron {NUEVAS}")
        print(f"  costó ${real:.2f} en {ACUMULADO['llamadas']} llamadas")
        if not NUEVAS:
            print("  no había cambiado nada que grabar")
    else:
        print(f"\n  costó ${costo:.2f} — {GASTO['entrada']:,d} tokens de "
              f"entrada y {GASTO['salida']:,d} de salida en {M}")

    if cortado:
        sys.exit(4)
    if malos:
        sys.exit(1)


if __name__ == "__main__":
    main()
