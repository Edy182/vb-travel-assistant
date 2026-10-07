"""Cuánto cuesta la IA por franquicia: lo medido en producción, no un estimado.

    DATABASE_URL="<la dirección pública de la base>" python scripts/costo_ia_por_franquicia.py [--dias 30]

Solo LEE (la conexión es de solo lectura) y solo imprime totales: ningún mensaje, nombre de cliente, número ni contraseña.
De dónde salen los datos: `llm_traces` guarda UNA fila por cada llamada al modelo (nodo, modelo, tokens, costo en dólares) y
`inbox` guarda cada mensaje que escribió una persona. Con eso:

  1. por franquicia y por mes: llamadas, dólares, mensajes recibidos, dólares por mensaje y personas activas;
  2. en qué nodos se va el dinero (el router, la lectura de cotizaciones, los agentes...) y con qué modelo;
  3. el costo mensual proyectado de las franquicias del periodo.

Léelo con esto en mente: lo que hay hoy en producción son pruebas de Edgar y de Gisela, no una franquicia trabajando todo el mes.
Las pruebas se cuentan igual que el uso real: el número es una cota, no la cifra definitiva. Y el costo del modelo NO incluye
lo que cobra Twilio por mensaje (`docs/staff-bot/22-ai-provider-and-channel.md`).
"""
import argparse
import os
import sys

import psycopg

ZONA = "America/Mexico_City"


def conectar():
    url = os.environ.get("DATABASE_URL") or os.environ.get("DATABASE_PUBLIC_URL")
    if not url:
        sys.exit("falta DATABASE_URL (la dirección pública de la base de producción)")
    conn = psycopg.connect(url)
    conn.read_only = True   # nada de lo que haga este script puede escribir
    return conn


def tabla(titulo, encabezado, filas):
    print(f"\n=== {titulo}")
    if not filas:
        print("(sin datos)")
        return
    ancho = [max(len(str(c)) for c in col) for col in zip(encabezado, *filas)]
    print("  ".join(str(c).ljust(a) for c, a in zip(encabezado, ancho)))
    print("  ".join("-" * a for a in ancho))
    for fila in filas:
        print("  ".join(str(c).ljust(a) for c, a in zip(fila, ancho)))


def verificar_base(conn) -> None:
    """Dice a qué base se conectó (solo su nombre, nunca la dirección ni la contraseña) y para si no es la del bot: sin `llm_traces` es otra base (la del bot viejo, por ejemplo)."""
    with conn.cursor() as cur:
        cur.execute("SELECT current_database()")
        (nombre,) = cur.fetchone()
        cur.execute("SELECT count(*) FILTER (WHERE table_name = 'llm_traces'), count(*) FROM information_schema.tables WHERE table_schema = 'public'")
        con_trazas, tablas = cur.fetchone()
    print(f"base: {nombre} ({tablas} tablas)")
    if not con_trazas:
        sys.exit("esta base NO tiene `llm_traces`: no es la del bot nuevo. Prueba con la dirección pública de la base que usa el servicio staff-bot-web:\n"
                 "  DATABASE_URL=\"$(railway variables --service staff-bot-web --kv | grep -a '^DATABASE_PUBLIC_URL=' | cut -d= -f2-)\" python scripts/costo_ia_por_franquicia.py")


def reporte(conn, dias: int) -> None:
    verificar_base(conn)
    with conn.cursor() as cur:
        # 1. por franquicia y por mes
        cur.execute(
            """
            WITH costo AS (
              SELECT tenant_id, date_trunc('month', created_at AT TIME ZONE %(z)s) AS mes, count(*) AS llamadas, sum(cost_usd) AS dolares
              FROM llm_traces GROUP BY 1, 2),
            mensajes AS (
              SELECT tenant_id, date_trunc('month', created_at AT TIME ZONE %(z)s) AS mes, count(*) AS recibidos, count(DISTINCT vendedor_id) AS personas
              FROM inbox WHERE vendedor_id IS NOT NULL GROUP BY 1, 2)
            SELECT t.name, to_char(c.mes, 'YYYY-MM'), c.llamadas, round(c.dolares, 2), COALESCE(m.recibidos, 0), COALESCE(m.personas, 0),
                   CASE WHEN COALESCE(m.recibidos, 0) > 0 THEN round(c.dolares / m.recibidos, 4) END
            FROM costo c JOIN tenants t ON t.id = c.tenant_id LEFT JOIN mensajes m ON m.tenant_id = c.tenant_id AND m.mes = c.mes
            ORDER BY c.mes DESC, c.dolares DESC""", {"z": ZONA})
        tabla("Por franquicia y por mes (el mes en curso está incompleto)", ["franquicia", "mes", "llamadas", "dólares", "mensajes recibidos", "personas", "dólares por mensaje"], cur.fetchall())

        # 2. en qué nodos se va el dinero
        cur.execute(
            """
            SELECT node, model, count(*), round(sum(cost_usd), 2), round(avg(cost_usd), 4), round(100 * sum(cost_usd) / NULLIF(sum(sum(cost_usd)) OVER (), 0), 1)
            FROM llm_traces WHERE created_at >= now() - make_interval(days => %s)
            GROUP BY node, model ORDER BY sum(cost_usd) DESC LIMIT 25""", (dias,))
        tabla(f"En qué se va el dinero (últimos {dias} días, por nodo y modelo)", ["nodo", "modelo", "llamadas", "dólares", "dólares por llamada", "% del total"], cur.fetchall())

        # 3. el periodo completo y su proyección a un mes
        cur.execute(
            """
            SELECT count(DISTINCT tenant_id), count(*), COALESCE(round(sum(cost_usd), 2), 0), min(created_at AT TIME ZONE %(z)s)::date, max(created_at AT TIME ZONE %(z)s)::date
            FROM llm_traces WHERE created_at >= now() - make_interval(days => %(d)s)""", {"z": ZONA, "d": dias})
        franquicias, llamadas, dolares, desde, hasta = cur.fetchone()
        cur.execute("SELECT count(*) FROM inbox WHERE vendedor_id IS NOT NULL AND created_at >= now() - make_interval(days => %s)", (dias,))
        (recibidos,) = cur.fetchone()
        # Los dólares POR MENSAJE solo cuentan lo gastado en los meses de cada franquicia que SÍ tienen mensajes guardados: si se borraron (la limpieza de la base del 4 de octubre borró los mensajes y
        # conservó `llm_traces`), dividir todo el gasto entre los mensajes que quedan lo inflaría.
        cur.execute(
            """
            SELECT COALESCE(sum(l.cost_usd), 0), count(*) FROM llm_traces l
            WHERE l.created_at >= now() - make_interval(days => %(d)s)
              AND EXISTS (SELECT 1 FROM inbox i WHERE i.tenant_id = l.tenant_id AND i.vendedor_id IS NOT NULL
                          AND date_trunc('month', i.created_at AT TIME ZONE %(z)s) = date_trunc('month', l.created_at AT TIME ZONE %(z)s))""", {"d": dias, "z": ZONA})
        dolares_con_mensajes, llamadas_con_mensajes = cur.fetchone()
    print(f"\n=== Resumen de los últimos {dias} días")
    print(f"franquicias con gasto: {franquicias} | llamadas al modelo: {llamadas} | dólares: {dolares} | mensajes recibidos: {recibidos}")
    if llamadas and desde and hasta:
        dias_reales = max((hasta - desde).days + 1, 1)
        por_mes = float(dolares) / dias_reales * 30
        print(f"datos de {desde} a {hasta} ({dias_reales} días): proyectado a 30 días, {round(por_mes, 2)} dólares en total"
              + (f", unos {round(por_mes / franquicias, 2)} por franquicia" if franquicias else ""))
        if recibidos and llamadas_con_mensajes:
            print(f"dólares por mensaje recibido (solo en los meses con mensajes guardados): {round(float(dolares_con_mensajes) / recibidos, 4)} | llamadas al modelo por mensaje: {round(llamadas_con_mensajes / recibidos, 1)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dias", type=int, default=30, help="cuántos días hacia atrás cuentan el desglose por nodo y el resumen (30 por omisión)")
    argumentos = parser.parse_args()
    with conectar() as conexion:
        reporte(conexion, argumentos.dias)
