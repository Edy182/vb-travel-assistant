# -*- coding: utf-8 -*-
"""Esquema de base de datos del staff bot v2 (documento 19).

`migrar(conn)` crea lo que falta y no toca lo que ya existe: mismo patron que
`db.py::init_db` (CREATE TABLE / ADD COLUMN IF NOT EXISTS), y con el mismo candado
de PostgreSQL para que varios procesos arrancando a la vez no se pisen (db.py ya
tuvo ese bug real: "Worker failed to boot" con gunicorn).

No crea `tenants` ni `vendedores`: el documento 19 dice que a esas dos solo se les
agregan columnas, porque son identidad y facturacion de las franquicias, fuera del
alcance del bot (`db.py::init_db` ya las crea). Esta es la unica conexion que
staff_bot_v2 sigue teniendo con `db.py` (28-sep-2026, "no me importa el bot
viejo"): no es compatibilidad con el bot viejo, es que esa tabla es compartida y
`db.py` ya la crea. `migrar(conn)` recibe una conexion `psycopg` v3 propia, no
del `pool` de `db.py` (ver `staff_bot_v2/dev.py`).

`pagos` no expone su saldo como columna: se calcula (documento 19, decision 6).
`sensible` en `documentos` es una columna generada, no una que el codigo escriba
(documento 09).
"""

CANDADO_MIGRACION = 911_002  # distinto del 911_001 que ya usa db.py, para no chocar


def migrar(conn) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (CANDADO_MIGRACION,))

        # Extensiones: confirmadas disponibles en Railway (documento 19, seccion
        # "Verificado en la web"). CREATE EXTENSION exige permiso; si el usuario
        # de la base no lo tiene, esto es lo primero que falla y hay que saberlo
        # ya, no a la mitad de crear `proveedores`.
        cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        cur.execute("CREATE EXTENSION IF NOT EXISTS unaccent")

        # tenants: solo se agregan columnas (documento 19, alcance). No se toca
        # `vendedores`: el documento no le agrega ninguna.
        for columna, tipo in [
            ("zona_horaria", "TEXT NOT NULL DEFAULT 'America/Mexico_City'"),
            ("presupuesto_diario_usd", "NUMERIC(8,2)"),
            ("presupuesto_mensual_usd", "NUMERIC(8,2)"),
            ("dias_seguimiento_cotizacion", "INTEGER NOT NULL DEFAULT 3"),
        ]:
            cur.execute(f"ALTER TABLE tenants ADD COLUMN IF NOT EXISTS {columna} {tipo}")

        _crear_directorio(cur)
        _crear_nucleo(cur)
        _crear_conversacion_y_control(cur)
        _crear_gasto(cur)


def _crear_directorio(cur) -> None:
    # Proveedores y contactos: borrado logico (`borrado_at`), no DELETE, porque
    # una operacion ya registrada conserva el nombre del proveedor aunque se
    # borre despues (documento 12).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS proveedores (
            id                  SERIAL PRIMARY KEY,
            tenant_id           INTEGER NOT NULL REFERENCES tenants(id),
            nombre              TEXT NOT NULL,
            nombre_normalizado  TEXT NOT NULL,
            version             INTEGER NOT NULL DEFAULT 1,
            borrado_at          TIMESTAMPTZ,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_proveedores_nombre_vigente
        ON proveedores (tenant_id, nombre_normalizado) WHERE borrado_at IS NULL
    """)
    # Indice de trigramas para "buscar_parecidos" (documento 12, decision 2):
    # pg_trgm deja buscar por similitud, no solo por coincidencia exacta.
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_proveedores_trgm
        ON proveedores USING GIN (nombre_normalizado gin_trgm_ops)
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS contactos_proveedor (
            id              SERIAL PRIMARY KEY,
            tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
            proveedor_id    INTEGER NOT NULL REFERENCES proveedores(id),
            nombre          TEXT NOT NULL,
            telefono_e164   TEXT,
            correo          TEXT,
            borrado_at      TIMESTAMPTZ,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT contactos_proveedor_medio_de_contacto
                CHECK (telefono_e164 IS NOT NULL OR correo IS NOT NULL)
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_contactos_proveedor_telefono_vigente
        ON contactos_proveedor (proveedor_id, telefono_e164)
        WHERE borrado_at IS NULL AND telefono_e164 IS NOT NULL
    """)


def _crear_nucleo(cur) -> None:
    cur.execute("""
        CREATE TABLE IF NOT EXISTS clientes (
            id              SERIAL PRIMARY KEY,
            tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
            nombre          TEXT NOT NULL,
            telefono_e164   TEXT,
            correo          TEXT,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_clientes_telefono
        ON clientes (tenant_id, telefono_e164) WHERE telefono_e164 IS NOT NULL
    """)

    # operaciones: cotizacion y venta son EL MISMO registro (documento 02);
    # `tipo` y `estado` separados en vez del `estatus` de texto libre que el
    # bot viejo mezclaba (documento 19, decision re-tomada 2).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS operaciones (
            id                  SERIAL PRIMARY KEY,
            tenant_id           INTEGER NOT NULL REFERENCES tenants(id),
            folio               INTEGER,
            tipo                TEXT NOT NULL CHECK (tipo IN ('cotizacion', 'venta')),
            estado              TEXT NOT NULL DEFAULT 'vigente'
                                    CHECK (estado IN ('vigente', 'cancelada', 'perdida')),
            cliente_id          INTEGER NOT NULL REFERENCES clientes(id),
            vendedor_id         INTEGER REFERENCES vendedores(id),
            destino             TEXT NOT NULL DEFAULT '',
            ciudad_salida       TEXT DEFAULT '',
            hotel               TEXT DEFAULT '',
            categoria_hotel     TEXT DEFAULT '',
            fecha_cotizacion    DATE,
            fecha_venta         DATE,  -- fecha de RESERVA; manda en los reportes (documento 19)
            fecha_salida        DATE,
            fecha_regreso       DATE,
            fecha_limite_pago   DATE,
            adultos             INTEGER NOT NULL DEFAULT 0,
            ninos               INTEGER NOT NULL DEFAULT 0,
            edades_ninos        INTEGER[] NOT NULL DEFAULT '{}',
            precio_cotizado     NUMERIC(12,2),
            precio_venta        NUMERIC(12,2),
            costo               NUMERIC(12,2),
            comision            NUMERIC(12,2),
            moneda              TEXT NOT NULL DEFAULT 'MXN',
            proveedor_id        INTEGER REFERENCES proveedores(id),
            contacto_id         INTEGER REFERENCES contactos_proveedor(id),
            proveedor_nombre    TEXT DEFAULT '',  -- copia del momento del registro
            contacto_nombre     TEXT DEFAULT '',  -- (documento 12: sobrevive si se borra el proveedor)
            numero_reserva      TEXT DEFAULT '',
            notas               TEXT DEFAULT '',
            motivo_cierre       TEXT CHECK (motivo_cierre IN (
                'Desistió', 'Sin respuesta', 'Sin disponibilidad', 'Falta de pago',
                'Mejor precio afuera', 'Pospuesto', 'Error de captura', 'Otro'
            )),
            detalle_cierre      TEXT DEFAULT '',
            version             INTEGER NOT NULL DEFAULT 1,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

            -- Una venta exige comision, proveedor y fecha limite; una cotizacion no
            -- (documento 02, regla REG-02). Posible porque solo entran registros
            -- confirmados: un borrador incompleto vive en `borradores`, no aqui.
            CONSTRAINT operaciones_obligatorios_de_venta CHECK (
                tipo = 'cotizacion'
                OR (comision IS NOT NULL AND proveedor_id IS NOT NULL AND fecha_limite_pago IS NOT NULL)
            ),
            CONSTRAINT operaciones_regreso_no_antes_de_salida CHECK (
                fecha_regreso IS NULL OR fecha_salida IS NULL OR fecha_regreso >= fecha_salida
            ),
            -- "perdida" solo para una cotizacion, "cancelada" solo para una venta.
            CONSTRAINT operaciones_estado_segun_tipo CHECK (
                (estado <> 'perdida' OR tipo = 'cotizacion')
                AND (estado <> 'cancelada' OR tipo = 'venta')
            )
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_operaciones_folio
        ON operaciones (tenant_id, folio) WHERE folio IS NOT NULL
    """)
    for idx, cols in [
        ("idx_operaciones_tenant", "tenant_id"),
        ("idx_operaciones_cliente", "cliente_id"),
        ("idx_operaciones_vendedor", "vendedor_id"),
        ("idx_operaciones_fecha_venta", "fecha_venta"),  # para reportes por reserva
    ]:
        cur.execute(f"CREATE INDEX IF NOT EXISTS {idx} ON operaciones ({cols})")

    # borradores: lo que el bot arma antes de confirmar. NO es una operacion a
    # medias (documento 19, decision re-tomada 1): una operacion real nunca
    # tiene datos faltantes, por eso las restricciones de arriba SI pueden
    # exigir lo obligatorio.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS borradores (
            id                      SERIAL PRIMARY KEY,
            tenant_id               INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id             INTEGER NOT NULL REFERENCES vendedores(id),
            objetivo                TEXT NOT NULL CHECK (objetivo IN ('cotizacion', 'venta', 'conversion')),
            operacion_id            INTEGER REFERENCES operaciones(id),  -- si es conversion
            payload                 JSONB NOT NULL DEFAULT '{}',
            dudas                   JSONB NOT NULL DEFAULT '{}',
            material                JSONB NOT NULL DEFAULT '{}',
            estado                  TEXT NOT NULL DEFAULT 'abierto'
                                        CHECK (estado IN ('abierto', 'confirmado', 'descartado', 'vencido')),
            operacion_resultante_id INTEGER REFERENCES operaciones(id),
            payload_confirmado      JSONB,
            modelo                  TEXT DEFAULT '',
            prompt_hash             TEXT,
            vence_at                TIMESTAMPTZ,
            confirmado_at           TIMESTAMPTZ,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_borradores_abiertos
        ON borradores (tenant_id, vendedor_id) WHERE estado = 'abierto'
    """)

    # pagos: nunca se editan, se corrigen (documento 10). El saldo NO es
    # columna: se calcula sumando `pagos_vigentes` (documento 19, decision 6).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS pagos (
            id              SERIAL PRIMARY KEY,
            tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
            operacion_id    INTEGER NOT NULL REFERENCES operaciones(id),
            monto           NUMERIC(12,2) NOT NULL CHECK (monto > 0),
            moneda          TEXT NOT NULL DEFAULT 'MXN',
            monto_original  NUMERIC(12,2),
            moneda_original TEXT,
            fecha           DATE NOT NULL,
            estado          TEXT NOT NULL DEFAULT 'vigente' CHECK (estado IN ('vigente', 'corregido')),
            corrige_a       INTEGER REFERENCES pagos(id),
            nota            TEXT DEFAULT '',
            registrado_por  INTEGER REFERENCES vendedores(id),
            clave           TEXT,  -- idempotencia: el sid del mensaje que lo origino
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_pagos_clave
        ON pagos (tenant_id, clave) WHERE clave IS NOT NULL
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pagos_operacion ON pagos (operacion_id)")
    # Vista, no columna: todo lo que sume pagos debe leer de aqui, nunca de
    # `pagos` directo, o contaria un pago corregido junto con su reemplazo
    # (documento 19, "Que cuesta cambiar": punto de regresion detectado).
    cur.execute("CREATE OR REPLACE VIEW pagos_vigentes AS SELECT * FROM pagos WHERE estado = 'vigente'")

    # documentos: `operacion_id` admite nulo (a diferencia del bot viejo) para
    # que un archivo sin dueno pueda existir (documento 09, decision 2).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS documentos (
            id              SERIAL PRIMARY KEY,
            tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
            operacion_id    INTEGER REFERENCES operaciones(id),
            borrador_id     INTEGER REFERENCES borradores(id),
            pago_id         INTEGER REFERENCES pagos(id),
            estado          TEXT NOT NULL DEFAULT 'adjunto' CHECK (estado IN ('pendiente', 'adjunto')),
            tipo            TEXT NOT NULL DEFAULT 'otro' CHECK (tipo IN (
                'itinerario', 'cotizacion', 'voucher', 'comprobante_pago',
                'identificacion', 'pasaporte', 'otro'
            )),
            nombre_archivo  TEXT NOT NULL,
            url             TEXT,
            mime            TEXT,
            tamano_bytes    INTEGER,
            huella          TEXT,  -- SHA-256 del contenido, para "ya lo tenia"
            texto           TEXT,
            sensible        BOOLEAN GENERATED ALWAYS AS (tipo IN ('identificacion', 'pasaporte')) STORED,
            subido_por      INTEGER REFERENCES vendedores(id),
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT documentos_pendiente_sin_dueno CHECK (operacion_id IS NOT NULL OR estado = 'pendiente')
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_documentos_huella
        ON documentos (operacion_id, huella) WHERE huella IS NOT NULL AND operacion_id IS NOT NULL
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_documentos_operacion ON documentos (operacion_id)")
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_documentos_pendientes
        ON documentos (tenant_id) WHERE estado = 'pendiente'
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS pasajeros (
            id           SERIAL PRIMARY KEY,
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            operacion_id INTEGER NOT NULL REFERENCES operaciones(id),
            nombre       TEXT NOT NULL,
            tipo         TEXT NOT NULL DEFAULT 'adulto' CHECK (tipo IN ('adulto', 'nino')),
            edad         INTEGER,
            es_titular   BOOLEAN NOT NULL DEFAULT FALSE,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS vuelos (
            id           SERIAL PRIMARY KEY,
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            operacion_id INTEGER NOT NULL REFERENCES operaciones(id),
            tramo        TEXT NOT NULL DEFAULT 'otro' CHECK (tramo IN ('ida', 'vuelta', 'otro')),
            aerolinea    TEXT DEFAULT '',
            numero       TEXT DEFAULT '',
            origen       TEXT DEFAULT '',
            destino      TEXT DEFAULT '',
            sale_at      TIMESTAMPTZ,
            llega_at     TIMESTAMPTZ,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS servicios (
            id           SERIAL PRIMARY KEY,
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            operacion_id INTEGER NOT NULL REFERENCES operaciones(id),
            tipo         TEXT NOT NULL DEFAULT 'otro' CHECK (tipo IN ('hotel', 'traslado', 'tour', 'otro')),
            nombre       TEXT DEFAULT '',
            desde        DATE,
            hasta        DATE,
            proveedor_id INTEGER REFERENCES proveedores(id),
            notas        TEXT DEFAULT '',
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    for tabla in ("pasajeros", "vuelos", "servicios"):
        cur.execute(f"CREATE INDEX IF NOT EXISTS idx_{tabla}_operacion ON {tabla} (operacion_id)")


def _crear_conversacion_y_control(cur) -> None:
    # rafagas_pendientes: NO estaba en el documento 19 original. Se agrego al
    # disenar recepcion (corte 0): una fila por vendedor con UN solo `vence_at`,
    # que cada mensaje nuevo empuja hacia adelante (ON CONFLICT ... UPDATE), en
    # vez de la ventana fija que usaba el bot viejo (dormir un tiempo fijo desde
    # el primer mensaje). Patron verificado contra un articulo de terceros sobre
    # debounce con Postgres (sin Redis); el indice unico es lo que garantiza una
    # sola ventana pendiente por vendedor a la vez, igual que ese patron.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS rafagas_pendientes (
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id  INTEGER NOT NULL REFERENCES vendedores(id),
            vence_at     TIMESTAMPTZ NOT NULL,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, vendedor_id)
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_rafagas_vencidas ON rafagas_pendientes (vence_at)")

    # avisos: recordatorios pedidos y avisos automaticos, una sola tabla
    # (documentos 11 y 17). `vence_local` es hora de pared SIN zona a
    # proposito (documento 19, "Hora futura local"): un instante futuro en
    # UTC se desplaza si cambian las reglas de horario de verano.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS avisos (
            id           SERIAL PRIMARY KEY,
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id  INTEGER NOT NULL REFERENCES vendedores(id),
            tipo         TEXT NOT NULL CHECK (tipo IN (
                'recordatorio_pedido', 'pago_por_vencer', 'pago_vencido',
                'viaje_proximo', 'seguimiento_cotizacion', 'borrador_sin_respuesta'
            )),
            texto        TEXT DEFAULT '',
            operacion_id INTEGER REFERENCES operaciones(id),
            borrador_id  INTEGER REFERENCES borradores(id),
            vence_at     TIMESTAMPTZ NOT NULL,
            vence_local  TIMESTAMP,
            zona         TEXT DEFAULT 'America/Mexico_City',
            etapa        INTEGER NOT NULL DEFAULT 0,
            estado       TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN (
                'pendiente', 'reclamado', 'enviado', 'hecho', 'apagado', 'pospuesto'
            )),
            reclamado_at TIMESTAMPTZ,
            enviado_at   TIMESTAMPTZ,
            intentos     INTEGER NOT NULL DEFAULT 0,
            clave        TEXT,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_avisos_clave
        ON avisos (tenant_id, clave) WHERE clave IS NOT NULL
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_avisos_pendientes
        ON avisos (vence_at) WHERE estado = 'pendiente'
    """)

    # propuestas: la pieza de confirmar (documento 14). El id de la fila va en
    # el identificador del boton (c:<id>:ok).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS propuestas (
            id             SERIAL PRIMARY KEY,
            tenant_id      INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id    INTEGER NOT NULL REFERENCES vendedores(id),
            accion         TEXT NOT NULL,
            datos          JSONB NOT NULL DEFAULT '{}',
            antes          JSONB,
            version_leida  INTEGER,
            huella         TEXT,
            estado         TEXT NOT NULL DEFAULT 'pendiente'
                               CHECK (estado IN ('pendiente', 'ejecutada', 'descartada', 'vencida')),
            vence_at       TIMESTAMPTZ NOT NULL,
            resultado      JSONB,
            ejecutada_at   TIMESTAMPTZ,
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    # preguntas_pendientes: la pieza de pedir dato (documento 15).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS preguntas_pendientes (
            id             SERIAL PRIMARY KEY,
            tenant_id      INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id    INTEGER NOT NULL REFERENCES vendedores(id),
            borrador_id    INTEGER REFERENCES borradores(id),
            operacion_id   INTEGER REFERENCES operaciones(id),
            datos          JSONB NOT NULL DEFAULT '{}',
            opciones       JSONB,
            intentos       INTEGER NOT NULL DEFAULT 0,
            vence_at       TIMESTAMPTZ,
            estado         TEXT NOT NULL DEFAULT 'abierta'
                               CHECK (estado IN ('abierta', 'en_espera', 'resuelta', 'descartada')),
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_preguntas_pendientes_abiertas
        ON preguntas_pendientes (tenant_id, vendedor_id) WHERE estado IN ('abierta', 'en_espera')
    """)

    # bandeja_entrada / bandeja_salida: dos colas separadas, misma forma
    # (documento 19, decision re-tomada 5). `sid` en entrada y `clave` en
    # salida son la idempotencia real, con restriccion unica, no solo la
    # intencion de no duplicar (constitucion, principio 4).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS bandeja_entrada (
            id             SERIAL PRIMARY KEY,
            tenant_id      INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id    INTEGER REFERENCES vendedores(id),
            sid            TEXT,
            origen         TEXT NOT NULL DEFAULT 'texto' CHECK (origen IN ('texto', 'audio')),
            texto          TEXT DEFAULT '',
            stt_confianza  NUMERIC(4,3),
            archivo        JSONB,
            estado         TEXT NOT NULL DEFAULT 'pendiente',
            intentos       INTEGER NOT NULL DEFAULT 0,
            error          TEXT,
            procesado_at   TIMESTAMPTZ,
            fallido_at     TIMESTAMPTZ,
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_bandeja_entrada_sid
        ON bandeja_entrada (tenant_id, sid) WHERE sid IS NOT NULL
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_bandeja_entrada_sin_procesar
        ON bandeja_entrada (tenant_id, vendedor_id, created_at) WHERE procesado_at IS NULL
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS bandeja_salida (
            id             SERIAL PRIMARY KEY,
            tenant_id      INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id    INTEGER NOT NULL REFERENCES vendedores(id),
            destino        TEXT NOT NULL,  -- telefono en formato internacional
            tipo           TEXT NOT NULL CHECK (tipo IN ('texto', 'botones', 'lista', 'adjunto', 'plantilla')),
            cuerpo         JSONB NOT NULL DEFAULT '{}',
            plantilla      TEXT,
            variables      JSONB,
            orden          INTEGER NOT NULL DEFAULT 0,
            clave          TEXT,  -- entrada + orden: unico por franquicia
            estado         TEXT NOT NULL DEFAULT 'pendiente'
                               CHECK (estado IN ('pendiente', 'enviando', 'enviado', 'fallido')),
            intentos       INTEGER NOT NULL DEFAULT 0,
            -- NULL = listo para mandarse ya. Con retroceso (2s, 4s...) tras un
            -- fallo, para no reintentar en el mismo instante (staff_bot_v2/envio.py,
            -- agregado al construir la tarea 5 del corte 0, no estaba en el
            -- documento 19 original -- mismo patron que `rafagas_pendientes`).
            disponible_en  TIMESTAMPTZ,
            reclamado_at   TIMESTAMPTZ,
            enviado_at     TIMESTAMPTZ,
            sid_proveedor  TEXT,
            error          TEXT,
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_bandeja_salida_clave
        ON bandeja_salida (tenant_id, clave) WHERE clave IS NOT NULL
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_bandeja_salida_pendientes
        ON bandeja_salida (tenant_id, vendedor_id) WHERE estado = 'pendiente'
    """)

    # historial: una sola tabla para todas las entidades, con el estado de
    # la intencion antes de escribir y el resultado despues (documento 14).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS historial (
            id            BIGSERIAL PRIMARY KEY,
            tenant_id     INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id   INTEGER REFERENCES vendedores(id),
            entidad       TEXT NOT NULL,  -- operacion, pago, proveedor, contacto, aviso, ...
            entidad_id    INTEGER NOT NULL,
            accion        TEXT NOT NULL,  -- incluye 'seguimiento' para respuestas a avisos
            campo         TEXT,
            antes         TEXT,
            despues       TEXT,
            propuesta_id  INTEGER REFERENCES propuestas(id),
            estado        TEXT NOT NULL DEFAULT 'ok' CHECK (estado IN ('intencion', 'ok', 'fallo')),
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_historial_entidad
        ON historial (entidad, entidad_id, created_at DESC)
    """)


def _crear_gasto(cur) -> None:
    # trazas_llm: documento 21, corte 0, tarea 6. Una fila por llamada al
    # modelo que paso por staff_bot_v2/modelo.py -- de aqui lee gasto.py para
    # sumar el gasto de hoy y del mes por franquicia. No estaba en el
    # documento 19 original (igual que rafagas_pendientes y disponible_en):
    # se agrego al construir la tarea 6, cuando modelo.py (tarea 8) ya
    # devolvia costo/tokens/latencia y hacia falta donde guardarlos.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS trazas_llm (
            id             BIGSERIAL PRIMARY KEY,
            tenant_id      INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id    INTEGER REFERENCES vendedores(id),
            nodo           TEXT NOT NULL,  -- que nodo hizo la llamada, p.ej. 'clasificar_solicitud'
            proveedor      TEXT NOT NULL,
            modelo         TEXT NOT NULL,
            tokens_entrada INTEGER NOT NULL,
            tokens_salida  INTEGER NOT NULL,
            costo_usd      NUMERIC(10,6) NOT NULL,
            latencia_seg   NUMERIC(8,3) NOT NULL,
            intentos       INTEGER NOT NULL DEFAULT 1,
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_trazas_llm_tenant_fecha
        ON trazas_llm (tenant_id, created_at)
    """)
