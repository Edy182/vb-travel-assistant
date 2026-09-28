# -*- coding: utf-8 -*-
"""Pruebas del esquema contra una base real. NO son gratis de correr en el sentido
de "no llaman a un modelo" (nada aqui llama a un modelo), pero SI necesitan un
Postgres real levantado, a diferencia de test_contratos.py. Se saltan solas si no
hay una base de pruebas configurada, para que `pytest` sin Docker arriba no falle.

Para correrlas:
    docker run -d --name pg-staff-bot-dev -e POSTGRES_PASSWORD=dev -p 55433:5432 postgres:16
    STAFF_BOT_DEV_DATABASE_URL=postgresql://postgres:dev@localhost:55433/postgres pytest staff_bot_v2/tests/test_esquema.py
"""

import os

import psycopg2
import pytest

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL no configurada")


@pytest.fixture(scope="module")
def conn():
    from staff_bot_v2.dev import preparar_base_de_pruebas
    c = preparar_base_de_pruebas(DSN)
    yield c
    c.rollback()


@pytest.fixture(scope="module")
def tenant_y_vendedor(conn):
    # Una sola vez para todo el archivo, no una vez por prueba: la primera
    # version usaba os.getpid() como "unico", pero el PID es el mismo en toda
    # la corrida de pytest, asi que la segunda prueba chocaba con la
    # restriccion UNIQUE de whatsapp y esa falla dejaba la conexion (module-
    # scoped, compartida) envenenada para el resto de las pruebas.
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM tenants ORDER BY id LIMIT 1")
        tenant_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO vendedores (tenant_id, nombre, whatsapp) VALUES (%s, 'Vendedor de prueba', '5215599999999') RETURNING id",
            (tenant_id,),
        )
        vendedor_id = cur.fetchone()[0]
    conn.commit()
    return tenant_id, vendedor_id


def _crear_cliente(conn, tenant_id, telefono):
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO clientes (tenant_id, nombre, telefono_e164) VALUES (%s, 'Cliente de prueba', %s) RETURNING id",
            (tenant_id, telefono),
        )
        return cur.fetchone()[0]


def test_una_venta_sin_comision_no_se_puede_guardar(conn, tenant_y_vendedor):
    # Regla REG-02 (evals/staff_v2/reglas.json): una venta exige comision,
    # proveedor y fecha limite de pago. Aqui se prueba que la BASE lo exige,
    # no solo el codigo del subgrafo.
    tenant_id, vendedor_id = tenant_y_vendedor
    cliente_id = _crear_cliente(conn, tenant_id, "5215500000001")
    with conn.cursor() as cur:
        with pytest.raises(psycopg2.errors.CheckViolation):
            cur.execute(
                "INSERT INTO operaciones (tenant_id, tipo, cliente_id, vendedor_id, destino) "
                "VALUES (%s, 'venta', %s, %s, 'Cancún')",
                (tenant_id, cliente_id, vendedor_id),
            )
    conn.rollback()


def test_una_cotizacion_sin_comision_si_se_puede_guardar(conn, tenant_y_vendedor):
    tenant_id, vendedor_id = tenant_y_vendedor
    cliente_id = _crear_cliente(conn, tenant_id, "5215500000002")
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO operaciones (tenant_id, tipo, cliente_id, vendedor_id, destino) "
            "VALUES (%s, 'cotizacion', %s, %s, 'Cancún') RETURNING id",
            (tenant_id, cliente_id, vendedor_id),
        )
        assert cur.fetchone()[0] is not None
    conn.commit()


def test_una_cotizacion_no_puede_quedar_cancelada_ni_una_venta_perdida(conn, tenant_y_vendedor):
    # "perdida" solo para cotizacion, "cancelada" solo para venta (documento 19).
    tenant_id, vendedor_id = tenant_y_vendedor
    cliente_id = _crear_cliente(conn, tenant_id, "5215500000003")
    with conn.cursor() as cur:
        with pytest.raises(psycopg2.errors.CheckViolation):
            cur.execute(
                "INSERT INTO operaciones (tenant_id, tipo, estado, cliente_id, vendedor_id, destino) "
                "VALUES (%s, 'cotizacion', 'cancelada', %s, %s, 'Cancún')",
                (tenant_id, cliente_id, vendedor_id),
            )
    conn.rollback()


def test_el_regreso_no_puede_ser_antes_que_la_salida(conn, tenant_y_vendedor):
    tenant_id, vendedor_id = tenant_y_vendedor
    cliente_id = _crear_cliente(conn, tenant_id, "5215500000004")
    with conn.cursor() as cur:
        with pytest.raises(psycopg2.errors.CheckViolation):
            cur.execute(
                "INSERT INTO operaciones (tenant_id, tipo, cliente_id, vendedor_id, destino, fecha_salida, fecha_regreso) "
                "VALUES (%s, 'cotizacion', %s, %s, 'Cancún', '2026-10-10', '2026-10-05')",
                (tenant_id, cliente_id, vendedor_id),
            )
    conn.rollback()


def test_el_saldo_se_calcula_de_pagos_vigentes_y_no_cuenta_lo_corregido(conn, tenant_y_vendedor):
    # PAG-09 (evals/staff_v2/reglas.json): el saldo se calcula de los pagos
    # vigentes. Este es justo el punto de regresion que anoto el documento 19:
    # sumar `pagos` a secas contaria el pago corregido junto con su reemplazo.
    tenant_id, vendedor_id = tenant_y_vendedor
    cliente_id = _crear_cliente(conn, tenant_id, "5215500000005")
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO proveedores (tenant_id, nombre, nombre_normalizado) VALUES (%s, 'Mayoreo Sol', 'mayoreo sol') RETURNING id",
            (tenant_id,),
        )
        proveedor_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO operaciones (tenant_id, tipo, cliente_id, vendedor_id, destino, precio_venta, "
            "comision, proveedor_id, fecha_limite_pago) "
            "VALUES (%s, 'venta', %s, %s, 'Cancún', 20000.00, 2000.00, %s, '2026-11-01') RETURNING id",
            (tenant_id, cliente_id, vendedor_id, proveedor_id),
        )
        operacion_id = cur.fetchone()[0]

        cur.execute(
            "INSERT INTO pagos (tenant_id, operacion_id, monto, fecha, estado) VALUES (%s, %s, 4000.00, '2026-10-01', 'vigente') RETURNING id",
            (tenant_id, operacion_id),
        )
        pago_original_id = cur.fetchone()[0]

        # Se corrige: el original pasa a 'corregido' y se agrega uno nuevo vigente.
        cur.execute("UPDATE pagos SET estado = 'corregido' WHERE id = %s", (pago_original_id,))
        cur.execute(
            "INSERT INTO pagos (tenant_id, operacion_id, monto, fecha, estado, corrige_a) VALUES (%s, %s, 5000.00, '2026-10-01', 'vigente', %s)",
            (tenant_id, operacion_id, pago_original_id),
        )

        cur.execute("SELECT COALESCE(SUM(monto), 0) FROM pagos_vigentes WHERE operacion_id = %s", (operacion_id,))
        suma_vigente = cur.fetchone()[0]
        cur.execute("SELECT COALESCE(SUM(monto), 0) FROM pagos WHERE operacion_id = %s", (operacion_id,))
        suma_total = cur.fetchone()[0]

    assert suma_vigente == 5000.00  # solo el pago corregido, no el original
    assert suma_total == 9000.00  # 4000 + 5000: lo que pasaria si alguien sumara `pagos` a secas
    conn.rollback()


def test_un_documento_sin_operacion_solo_se_permite_pendiente(conn, tenant_y_vendedor):
    tenant_id, _ = tenant_y_vendedor
    with conn.cursor() as cur:
        with pytest.raises(psycopg2.errors.CheckViolation):
            cur.execute(
                "INSERT INTO documentos (tenant_id, estado, nombre_archivo) VALUES (%s, 'adjunto', 'x.pdf')",
                (tenant_id,),
            )
    conn.rollback()

    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO documentos (tenant_id, estado, nombre_archivo, tipo) VALUES (%s, 'pendiente', 'x.pdf', 'identificacion') RETURNING sensible",
            (tenant_id,),
        )
        assert cur.fetchone()[0] is True  # la columna generada, no algo que el codigo escribio
    conn.commit()


def test_proveedores_parecidos_por_trigramas(conn, tenant_y_vendedor):
    # Decision del documento 12: pg_trgm para "buscar_parecidos".
    tenant_id, _ = tenant_y_vendedor
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO proveedores (tenant_id, nombre, nombre_normalizado) VALUES (%s, 'Viajes del Bosque', 'viajes del bosque')",
            (tenant_id,),
        )
        cur.execute(
            "SELECT nombre, similarity(nombre_normalizado, %s) AS s FROM proveedores "
            "WHERE tenant_id = %s AND nombre_normalizado %% %s ORDER BY s DESC",
            ("viajes del vosque", tenant_id, "viajes del vosque"),  # con "v" en vez de "b"
        )
        parecidos = cur.fetchall()
    assert any(nombre == "Viajes del Bosque" for nombre, _ in parecidos)
    conn.rollback()
