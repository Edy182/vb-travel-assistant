import os
import json
from psycopg2 import pool
from werkzeug.security import generate_password_hash, check_password_hash

_pool = None


def init_db():
    global _pool
    url = os.getenv("DATABASE_URL") or os.getenv("DATABASE_PUBLIC_URL")
    if not url:
        raise RuntimeError("DATABASE_URL or DATABASE_PUBLIC_URL is required")
    url = url.replace("postgres://", "postgresql://", 1)
    _pool = pool.SimpleConnectionPool(1, 5, url)
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            # Un solo proceso hace el trabajo de esquema.
            #
            # Gunicorn levanta tres trabajadores a la vez y los tres corrían
            # esto al mismo tiempo. Los CREATE TABLE IF NOT EXISTS se toleran,
            # pero los ALTER TABLE se traban entre sí: en el despliegue de
            # ayer los tres murieron con "deadlock detected" y gunicorn se
            # apagó con "Worker failed to boot".
            #
            # El candado de Postgres es a nivel de base y se libera solo al
            # cerrar la sesión: el primero que llega migra y los otros dos
            # esperan a que termine, en vez de pelearse.
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (911_001,))

            # Tenants table
            cur.execute("""
                CREATE TABLE IF NOT EXISTS tenants (
                    id              SERIAL PRIMARY KEY,
                    slug            TEXT UNIQUE NOT NULL,
                    name            TEXT NOT NULL,
                    email           TEXT UNIQUE NOT NULL,
                    password_hash   TEXT NOT NULL,
                    twilio_account_sid  TEXT DEFAULT '',
                    twilio_auth_token   TEXT DEFAULT '',
                    twilio_phone        TEXT DEFAULT '',
                    travelinn_user      TEXT DEFAULT '',
                    travelinn_pass      TEXT DEFAULT '',
                    notify_numbers      TEXT DEFAULT '',
                    stripe_customer_id  TEXT DEFAULT '',
                    stripe_subscription_id TEXT DEFAULT '',
                    subscription_status TEXT DEFAULT 'inactive',
                    subscription_plan   TEXT DEFAULT '',
                    is_admin        BOOLEAN DEFAULT FALSE,
                    active          BOOLEAN DEFAULT TRUE,
                    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            # Conversations table
            cur.execute("""
                CREATE TABLE IF NOT EXISTS conversations (
                    session_id  TEXT PRIMARY KEY,
                    data        JSONB NOT NULL DEFAULT '{}',
                    tenant_id   INTEGER,
                    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            # Migration: add tenant_id column if missing
            cur.execute("""
                DO $$ BEGIN
                    ALTER TABLE conversations ADD COLUMN tenant_id INTEGER;
                EXCEPTION WHEN duplicate_column THEN NULL;
                END $$
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_conversations_tenant
                ON conversations(tenant_id)
            """)
            # Migration: add stripe columns to tenants if missing
            for col, default in [
                ("stripe_customer_id", "''"),
                ("stripe_subscription_id", "''"),
                ("subscription_status", "'inactive'"),
                ("subscription_plan", "''"),
            ]:
                cur.execute(f"""
                    DO $$ BEGIN
                        ALTER TABLE tenants ADD COLUMN {col} TEXT DEFAULT {default};
                    EXCEPTION WHEN duplicate_column THEN NULL;
                    END $$
                """)
            # Migration: add auto_scrape_enabled flag for the supplier
            # browser-agent integration. Default false so the scraper
            # only runs for tenants that explicitly opt in via SQL or
            # the admin UI.
            cur.execute("""
                DO $$ BEGIN
                    ALTER TABLE tenants ADD COLUMN auto_scrape_enabled BOOLEAN DEFAULT FALSE;
                EXCEPTION WHEN duplicate_column THEN NULL;
                END $$
            """)
            # Error log
            #
            # Antes de esta tabla existir aqui iba un DO-block que le agregaba
            # `tenant_id` con ALTER, dejado de una migracion vieja. En una base
            # que ya tenia `error_log` era un no-op (la columna ya existia). En
            # una base nueva truena: intenta alterar una tabla que el CREATE
            # TABLE de abajo, que ya declara `tenant_id`, todavia no ha creado.
            # Se quita: es redundante desde que la columna vive en el CREATE.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS error_log (
                    id          SERIAL PRIMARY KEY,
                    session_id  TEXT,
                    tenant_id   INTEGER REFERENCES tenants(id),
                    error_type  TEXT NOT NULL,
                    error_msg   TEXT,
                    context     JSONB DEFAULT '{}',
                    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            # Price history — stores min/max seen per destination+stars+board+month
            cur.execute("""
                CREATE TABLE IF NOT EXISTS price_history (
                    id          SERIAL PRIMARY KEY,
                    destination TEXT NOT NULL,
                    stars       INTEGER NOT NULL DEFAULT 0,
                    board       TEXT NOT NULL DEFAULT '',
                    nights      INTEGER NOT NULL DEFAULT 1,
                    adults      INTEGER NOT NULL DEFAULT 2,
                    children    INTEGER NOT NULL DEFAULT 0,
                    travel_month INTEGER NOT NULL DEFAULT 0,
                    min_price   NUMERIC NOT NULL,
                    max_price   NUMERIC NOT NULL,
                    currency    TEXT NOT NULL DEFAULT 'MXN',
                    sample_count INTEGER NOT NULL DEFAULT 1,
                    last_supplier TEXT DEFAULT '',
                    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_price_history_key_v2
                ON price_history (destination, stars, board, nights, adults, children, travel_month)
            """)

            # ═══════════════════════════════════════════════════════════
            # CRM — ver docs/crm/schema_v0.sql para el diseño y el porqué
            # de cada decisión. Lo de aquí abajo es ese documento hecho
            # código; si cambia uno, cambia el otro.
            # ═══════════════════════════════════════════════════════════

            # Vendedores. Hoy casi todas las franquicias las atiende la
            # dueña, así que esta tabla vive apagada: sin pantalla para
            # administrarla. Existe desde el principio porque
            # `ventas.vendedor_id` no se puede rellenar hacia atrás el día
            # que una franquicia tenga dos usuarios.
            # PENDIENTE: al dar de alta un tenant hay que crearle su fila de
            # usuario con los datos de la dueña. Va junto con el flujo de
            # WhatsApp, que es lo primero que necesita saber de quién es un
            # export. Hoy la tabla se crea vacía y nadie la llena.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS vendedores (
                    id          SERIAL PRIMARY KEY,
                    tenant_id   INTEGER NOT NULL REFERENCES tenants(id),
                    nombre      TEXT NOT NULL,
                    email       TEXT,
                    whatsapp    TEXT,
                    activo      BOOLEAN NOT NULL DEFAULT TRUE,
                    -- Cuándo se le mandó la bienvenida. Se manda UNA vez: un
                    -- bot que explica lo mismo cada semana cansa.
                    bienvenida_at TIMESTAMPTZ,
                    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (tenant_id, whatsapp)
                )
            """)

            # Clientes. Se identifican por teléfono porque es lo único que
            # siempre existe en una conversación de WhatsApp.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS clientes (
                    id          SERIAL PRIMARY KEY,
                    tenant_id   INTEGER NOT NULL REFERENCES tenants(id),
                    nombre      TEXT NOT NULL,
                    telefono    TEXT,
                    email       TEXT,
                    notas       TEXT DEFAULT '',
                    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    UNIQUE (tenant_id, telefono)
                )
            """)

            # Ventas. Los campos del viaje son el espejo del JSON que el bot
            # ya genera en chat.py (###QUOTE_REQUEST###), para que lo que se
            # extraiga de un export caiga aquí sin traducción.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ventas (
                    id              SERIAL PRIMARY KEY,
                    tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
                    vendedor_id     INTEGER REFERENCES vendedores(id),
                    cliente_id      INTEGER NOT NULL REFERENCES clientes(id),
                    destino         TEXT NOT NULL,
                    fecha_ida       DATE,
                    fecha_vuelta    DATE,
                    adultos         INTEGER NOT NULL DEFAULT 0,
                    ninos           INTEGER NOT NULL DEFAULT 0,
                    edades_ninos    INTEGER[] DEFAULT '{}',
                    categoria_hotel TEXT DEFAULT '',
                    hotel           TEXT DEFAULT '',
                    tipo            TEXT DEFAULT '',
                    ciudad_salida   TEXT DEFAULT '',
                    precio_venta    NUMERIC(12,2),
                    costo           NUMERIC(12,2),
                    comision        NUMERIC(12,2),
                    moneda          TEXT NOT NULL DEFAULT 'MXN',
                    proveedor       TEXT DEFAULT '',
                    -- El número con el que el proveedor identifica la
                    -- reserva. Tiene campo propio porque es lo que el cliente
                    -- pide por teléfono; en las notas no se puede buscar.
                    numero_reserva  TEXT DEFAULT '',
                    estatus         TEXT NOT NULL DEFAULT 'cotizada',
                    fecha_cierre    DATE,
                    notas           TEXT DEFAULT '',
                    -- El número que ve el usuario. Cuenta desde 1 para cada
                    -- franquicia, a diferencia del `id`, que es global y no
                    -- se recicla al borrar: con varias franquicias en la
                    -- misma base, decirle a la segunda que su primera venta
                    -- es la #347 confunde y además le revela cuántas llevan
                    -- las demás.
                    folio           INTEGER,
                    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            for idx, cols in [
                ("idx_ventas_tenant", "tenant_id"),
                ("idx_ventas_vendedor", "vendedor_id"),
                ("idx_ventas_cliente", "cliente_id"),
                ("idx_ventas_fecha_ida", "fecha_ida"),
            ]:
                cur.execute(
                    f"CREATE INDEX IF NOT EXISTS {idx} ON ventas ({cols})"
                )

            # Documentos: itinerarios, vouchers, comprobantes. Se guarda la
            # URL, no el archivo. No se extrae su contenido — el caso de uso
            # es encontrarlos y reenviarlos, no responder sobre ellos.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS documentos (
                    id              SERIAL PRIMARY KEY,
                    venta_id        INTEGER NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
                    tipo            TEXT NOT NULL DEFAULT 'otro',
                    nombre_archivo  TEXT NOT NULL,
                    url             TEXT NOT NULL,
                    subido_por      INTEGER REFERENCES vendedores(id),
                    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_documentos_venta
                ON documentos (venta_id)
            """)

            # Abonos. Lo que el cliente va pagando, un renglón por pago.
            #
            # Una tabla y no dos columnas en `ventas` porque un paquete casi
            # nunca se paga de una: hay anticipo y liquidación, y a veces
            # tres o cuatro pagos. Con un solo campo "abonado" se pierde
            # cuándo pagó cada parte, que es justo lo que se necesita para
            # saber si va al corriente.
            #
            # Lo abonado y lo restante NO se guardan: se calculan. Un total
            # guardado al lado de sus partes es un total que tarde o
            # temprano no coincide con ellas.
            #
            # Esto REGISTRA pagos, no los cobra. Procesar el dinero del
            # cliente es otro negocio —licencias, contracargos, fondos de
            # terceros— y no es éste.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS pagos (
                    id           SERIAL PRIMARY KEY,
                    tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
                    venta_id     INTEGER NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
                    monto        NUMERIC(12,2) NOT NULL,
                    fecha        DATE NOT NULL,
                    nota         TEXT DEFAULT '',
                    registrado_por INTEGER REFERENCES vendedores(id),
                    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_pagos_venta ON pagos (venta_id)
            """)

            # Extracciones. Guarda lo que la IA sacó de un export junto con
            # lo que el usuario dejó tras corregirlo. Operativamente es la
            # bandeja de confirmación; a mediano plazo es el dataset de
            # evaluación, porque cada corrección es una respuesta correcta
            # anotada por un humano. Ese dato no se reconstruye después.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS extracciones (
                    id              SERIAL PRIMARY KEY,
                    tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
                    vendedor_id     INTEGER REFERENCES vendedores(id),
                    texto_original  TEXT NOT NULL,
                    origen          TEXT NOT NULL DEFAULT 'export',
                    -- Los archivos que alimentaron esta extracción, como
                    -- [{"path": ..., "nombre": ...}]. Son varios y no uno
                    -- porque una misma venta puede llegar en dos piezas: la
                    -- conversación con el cliente y la cotización del
                    -- mayorista en PDF. Todavía no pueden colgarse de
                    -- `documentos` porque esa tabla apunta a una venta, y la
                    -- venta no existe hasta que alguien confirme; al
                    -- confirmar se crea una fila por archivo.
                    archivos        JSONB NOT NULL DEFAULT '[]',
                    propuesta       JSONB NOT NULL,
                    modelo          TEXT NOT NULL DEFAULT '',
                    confirmado      JSONB,
                    sin_cambios     BOOLEAN,
                    estatus         TEXT NOT NULL DEFAULT 'pendiente',
                    venta_id        INTEGER REFERENCES ventas(id),
                    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    confirmada_at   TIMESTAMPTZ
                )
            """)
            for idx, cols in [
                ("idx_extracciones_tenant", "tenant_id"),
                ("idx_extracciones_estatus", "estatus"),
            ]:
                cur.execute(
                    f"CREATE INDEX IF NOT EXISTS {idx} ON extracciones ({cols})"
                )

            # Cola de mensajes que llegan en ráfaga. Ver encolar_mensaje más
            # abajo para el porqué: dos PDFs de la misma venta mandados con
            # segundos de diferencia acababan como dos ventas distintas.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS mensajes_entrantes (
                    id              SERIAL PRIMARY KEY,
                    tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
                    vendedor_id     INTEGER REFERENCES vendedores(id),
                    texto           TEXT NOT NULL DEFAULT '',
                    archivo_path    TEXT,
                    archivo_nombre  TEXT,
                    content_type    TEXT,
                    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    procesado_at    TIMESTAMPTZ
                )
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_mensajes_sin_procesar
                ON mensajes_entrantes (tenant_id, vendedor_id, created_at)
                WHERE procesado_at IS NULL
            """)

            # Lo que cuesta cada cosa que hace el bot, en tokens y en
            # dólares, con su fecha. Hasta ahora el costo se estimaba
            # mirando el tamaño del material, y eso sirve para una
            # conversación pero no aguanta una decisión de precio ni
            # contesta "¿cuál franquicia me cuesta de más?".
            #
            # `tenant_id` puede ser NULL: hay llamadas —una prueba desde un
            # script, un arranque— que no son de nadie. Preferimos anotarlas
            # sin dueño a perderlas.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS gasto_llm (
                    id             BIGSERIAL PRIMARY KEY,
                    tenant_id      INTEGER REFERENCES tenants(id),
                    vendedor_id    INTEGER REFERENCES vendedores(id),
                    operacion      TEXT NOT NULL,
                    modelo         TEXT NOT NULL,
                    entrada        INTEGER NOT NULL DEFAULT 0,
                    salida         INTEGER NOT NULL DEFAULT 0,
                    cache_lectura  INTEGER NOT NULL DEFAULT 0,
                    costo_usd      NUMERIC(10,6) NOT NULL DEFAULT 0,
                    referencia     INTEGER,
                    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
                )
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_gasto_tenant_fecha
                ON gasto_llm (tenant_id, created_at DESC)
            """)

            # Lo que ya se le sacó a un material idéntico. No es caché de
            # prompt —eso ahorra centavos— sino no volver a llamar al modelo:
            # una conversación de 92 mil caracteres cuesta 30 centavos cada
            # vez que se extrae, y en pruebas la misma se subió ocho veces.
            #
            # La llave es el hash del material MÁS el modelo y las
            # instrucciones completas, así que cambiar el contrato o el modelo
            # invalida todo solo, sin números de versión que mantener. Las
            # instrucciones traen la fecha de hoy, de modo que un material con
            # fechas relativas —"el viernes que viene"— se vuelve a resolver
            # al día siguiente en vez de arrastrar la lectura de ayer.
            #
            # No lleva tenant: para pegarle hay que tener los bytes exactos,
            # o sea que quien consulta ya posee el material. Igual caduca a
            # los 30 días; esto es un atajo, no un archivo.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS cache_extraccion (
                    clave       TEXT PRIMARY KEY,
                    propuesta   JSONB NOT NULL,
                    modelo      TEXT NOT NULL,
                    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
                )
            """)

            # Quién tocó qué venta, cuándo y qué había antes. Una venta
            # registrada es el papel donde vive una comisión: si alguien le
            # cambia el precio en octubre, el dueño de la franquicia tiene
            # que poder ver quién fue sin reconstruirlo de memoria.
            #
            # Es barato ahora y caro después: sin esta tabla desde el primer
            # día, el historial de los meses anteriores no existe y no hay
            # forma de inventarlo.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS cambios_venta (
                    id           BIGSERIAL PRIMARY KEY,
                    venta_id     INTEGER NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
                    tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
                    vendedor_id  INTEGER REFERENCES vendedores(id),
                    campo        TEXT NOT NULL,
                    antes        TEXT,
                    despues      TEXT,
                    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
                )
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_cambios_venta
                ON cambios_venta (venta_id, created_at DESC)
            """)

            # Qué hizo el bot con cada mensaje, paso por paso. Sin esto,
            # diagnosticar un fallo es cruzar a mano el historial de Twilio
            # con filas de varias tablas y adivinar qué rama del código se
            # tomó — media hora por bug, y adivinando.
            #
            # `detalle` es JSONB y no columnas fijas porque cada tipo de paso
            # guarda cosas distintas: una llamada al modelo guarda la
            # decisión, una herramienta guarda su entrada y su salida.
            cur.execute("""
                CREATE TABLE IF NOT EXISTS traza (
                    id           BIGSERIAL PRIMARY KEY,
                    traza_id     TEXT NOT NULL,
                    tenant_id    INTEGER REFERENCES tenants(id),
                    vendedor_id  INTEGER REFERENCES vendedores(id),
                    tipo         TEXT NOT NULL,
                    detalle      JSONB NOT NULL DEFAULT '{}',
                    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
                )
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_traza_id
                ON traza (traza_id, created_at)
            """)
            cur.execute("""
                CREATE INDEX IF NOT EXISTS idx_traza_reciente
                ON traza (created_at DESC)
            """)

            # Columnas que se agregaron después de que la tabla ya existía en
            # producción: `CREATE TABLE IF NOT EXISTS` no las añade solo.
            for tabla, columna, tipo in [
                ("vendedores", "bienvenida_at", "TIMESTAMPTZ"),
                # La contraseña del panel, por persona. Antes había una sola
                # por franquicia: Edgar y Gisela son los dos dueños de
                # Polaris y tenían que compartirla, y compartir contraseña
                # es no tener contraseña — no se puede quitarle el acceso a
                # uno sin quitárselo al otro. Nula significa "esta persona
                # todavía no entra al panel, solo usa WhatsApp".
                ("vendedores", "password_hash", "TEXT"),
                # Quién administra la PLATAFORMA, no una agencia. Es una
                # tercera marca distinta de `activo` y de `es_dueno`:
                #
                #   activo        ¿sigue trabajando aquí?
                #   es_dueno      ¿puede editar las ventas de los demás?
                #   es_plataforma ¿administra el sistema completo?
                #
                # Vive en la persona y no en una cuenta aparte: una cuenta de
                # plataforma sin dueño es una cuenta que nadie reclama, que
                # es justo lo que estamos quitando.
                ("vendedores", "es_plataforma", "BOOLEAN NOT NULL DEFAULT FALSE"),
                # Lo que DICE el documento, no solo dónde está.
                #
                # Una liga se muere: la página del mayorista caduca, el
                # portal cambia, y a los seis meses queda una URL que no
                # abre nada. El texto sobrevive, y además es lo único con lo
                # que el bot puede contestar "¿a qué hora sale Javier?" sin
                # volver a abrir el PDF cada vez.
                ("documentos", "texto", "TEXT"),
                # Si el bot que atiende a los CLIENTES está prendido para
                # esta franquicia. Apagado por omisión: el flujo de atención
                # al cliente todavía no está definido, y un bot a medias
                # hablando con el cliente de alguien más es peor que ninguno.
                # Mientras está apagado, un número que no sea staff no
                # recibe respuesta.
                ("tenants", "bot_clientes_activo", "BOOLEAN NOT NULL DEFAULT FALSE"),
                ("extracciones", "archivos", "JSONB NOT NULL DEFAULT '[]'"),
                ("extracciones", "origen", "TEXT NOT NULL DEFAULT 'export'"),
                ("ventas", "comision", "NUMERIC(12,2)"),
                ("ventas", "folio", "INTEGER"),
                ("ventas", "numero_reserva", "TEXT DEFAULT ''"),
                ("extracciones", "precio_preguntado", "BOOLEAN NOT NULL DEFAULT FALSE"),
                # La fecha límite necesita su propia bandera: solo se puede
                # preguntar DESPUÉS de saber que la venta está vendida, o
                # sea en una segunda vuelta. Con una sola bandera, la
                # pregunta de "¿ya la vendiste?" se gastaba el único turno
                # disponible y la fecha ya no se preguntaba nunca.
                ("extracciones", "limite_preguntado", "BOOLEAN NOT NULL DEFAULT FALSE"),
                ("extracciones", "ultimo_bot", "TEXT DEFAULT ''"),
                ("extracciones", "duplicado_avisado", "BOOLEAN NOT NULL DEFAULT FALSE"),
                # El dueño de la franquicia puede tocar las ventas de todos;
                # un usuario ve todas pero solo edita las suyas. Sin esta
                # bandera no hay forma de distinguirlos, y en una agencia
                # donde el dueño atiende y además revisa a su equipo esa
                # distinción es el día a día.
                ("vendedores", "es_dueno", "BOOLEAN NOT NULL DEFAULT FALSE"),
                # Las dos últimas frases de la consulta, para que "déjala
                # como vendida" sepa de cuál venta habla. Consultar es
                # multi-turno por naturaleza y no tiene dónde colgarse: no
                # hay extracción pendiente como en el registro.
                ("vendedores", "ultima_conversacion", "TEXT DEFAULT ''"),
                # Por qué se cayó, contable. El motivo estaba yendo a `notas`
                # —y encima sobrescribiéndolas— así que ni se podía contar ni
                # se podía leer: el bot lo veía ahí y se lo repetía a la
                # usuaria cada vez que miraba la venta.
                ("ventas", "motivo_cancelacion", "TEXT DEFAULT ''"),
                ("ventas", "detalle_cancelacion", "TEXT DEFAULT ''"),
                # Hasta cuándo el mayorista espera la liquidación. De las
                # cuatro fechas de una venta es la única que, si se olvida,
                # cuesta dinero: pasado ese día cancelan la reserva y se va
                # la venta entera con su comisión.
                ("ventas", "fecha_limite_pago", "DATE"),
                # Para poder juntar el costo con lo que pasó en ese turno.
                ("gasto_llm", "traza_id", "TEXT"),
                # Huella del prompt que produjo esa salida. Los prompts
                # cambian a diario y viven en git, pero sin esto no hay forma
                # de saber CUÁL versión leyó una venta de hace tres semanas:
                # se mira el código de hoy y se saca la conclusión
                # equivocada.
                ("gasto_llm", "prompt_hash", "TEXT"),
            ]:
                cur.execute(
                    f"ALTER TABLE {tabla} ADD COLUMN IF NOT EXISTS {columna} {tipo}"
                )

            # Va después de las migraciones porque el índice necesita que la
            # columna exista: en una base que ya tenía la tabla, `folio` nace
            # arriba con el ALTER, no con el CREATE TABLE.
            cur.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS idx_ventas_folio
                ON ventas (tenant_id, folio) WHERE folio IS NOT NULL
            """)
            # Seed admin tenant from env vars if no tenants exist
            cur.execute("SELECT COUNT(*) FROM tenants")
            if cur.fetchone()[0] == 0:
                admin_hash = generate_password_hash(
                    os.getenv("AGENT_PASSWORD", "admin123")
                )
                cur.execute("""
                    INSERT INTO tenants (slug, name, email, password_hash,
                        twilio_account_sid, twilio_auth_token, twilio_phone,
                        travelinn_user, travelinn_pass, is_admin)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE)
                """, (
                    "admin",
                    os.getenv("TENANT_NAME", "Admin"),
                    os.getenv("ADMIN_EMAIL", "admin@polaris.ai"),
                    admin_hash,
                    os.getenv("TWILIO_ACCOUNT_SID", ""),
                    os.getenv("TWILIO_AUTH_TOKEN", ""),
                    os.getenv("TWILIO_WHATSAPP_NUMBER", ""),
                    os.getenv("TRAVELINN_USER", ""),
                    os.getenv("TRAVELINN_PASS", ""),
                ))
                print("Seeded admin tenant from env vars")
            # Note: env vars are bootstrap-only. Once the admin tenant
            # exists, manage it through the admin UI. Re-syncing on every
            # boot would silently overwrite UI edits on each redeploy.
        conn.commit()
        print("Database: PostgreSQL (multi-tenant)")
    finally:
        _pool.putconn(conn)


# ═══════════════════════════════════
# TENANT OPERATIONS
# ═══════════════════════════════════

def create_tenant(slug, name, email, password, **kwargs):
    phone = kwargs.get("twilio_phone", "")
    if phone:
        existing = get_tenant_by_twilio_phone(phone)
        if existing:
            raise ValueError(f"Phone number {phone} is already used by tenant '{existing['name']}'")
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO tenants (slug, name, email, password_hash,
                    twilio_account_sid, twilio_auth_token, twilio_phone,
                    travelinn_user, travelinn_pass, notify_numbers, is_admin)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (
                slug, name, email, generate_password_hash(password),
                kwargs.get("twilio_account_sid", ""),
                kwargs.get("twilio_auth_token", ""),
                kwargs.get("twilio_phone", ""),
                kwargs.get("travelinn_user", ""),
                kwargs.get("travelinn_pass", ""),
                kwargs.get("notify_numbers", ""),
                kwargs.get("is_admin", False),
            ))
            tenant_id = cur.fetchone()[0]
        conn.commit()
        return tenant_id
    finally:
        _pool.putconn(conn)


def get_tenant(tenant_id):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM tenants WHERE id = %s AND active = TRUE", (tenant_id,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
    finally:
        _pool.putconn(conn)


def get_tenant_by_email(email):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM tenants WHERE email = %s AND active = TRUE", (email,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
    finally:
        _pool.putconn(conn)


def get_tenant_by_twilio_phone(phone):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM tenants WHERE twilio_phone = %s AND active = TRUE", (phone,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
    finally:
        _pool.putconn(conn)


def get_tenant_by_slug(slug):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM tenants WHERE slug = %s AND active = TRUE", (slug,))
            row = cur.fetchone()
            if not row:
                return None
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))
    finally:
        _pool.putconn(conn)


def list_tenants():
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, slug, name, email, is_admin, active, auto_scrape_enabled, bot_clientes_activo, twilio_phone, notify_numbers, created_at FROM tenants ORDER BY id")
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        _pool.putconn(conn)


def update_tenant(tenant_id, **fields):
    if "password" in fields:
        fields["password_hash"] = generate_password_hash(fields.pop("password"))
    # Enforce phone uniqueness: if changing twilio_phone, make sure no
    # other active tenant already has it.
    new_phone = fields.get("twilio_phone")
    if new_phone:
        existing = get_tenant_by_twilio_phone(new_phone)
        if existing and existing["id"] != tenant_id:
            raise ValueError(f"Phone number {new_phone} is already used by tenant '{existing['name']}'")
    allowed = ["name", "email", "password_hash", "twilio_account_sid", "twilio_auth_token",
               "twilio_phone", "travelinn_user", "travelinn_pass", "notify_numbers",
               "stripe_customer_id", "stripe_subscription_id", "subscription_status",
               "subscription_plan", "is_admin", "active", "slug", "auto_scrape_enabled",
               "bot_clientes_activo"]
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            sets = ", ".join(f"{k} = %s" for k in updates)
            vals = list(updates.values()) + [tenant_id]
            cur.execute(f"UPDATE tenants SET {sets} WHERE id = %s", vals)
        conn.commit()
    finally:
        _pool.putconn(conn)


# ═══════════════════════════════════
# CONVERSATION OPERATIONS
# ═══════════════════════════════════

def load_conversation(session_id):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT data FROM conversations WHERE session_id = %s", (session_id,))
            row = cur.fetchone()
            return row[0] if row else None
    finally:
        _pool.putconn(conn)


def save_conversation(session_id, convo, tenant_id=None):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            if tenant_id is not None:
                cur.execute("""
                    INSERT INTO conversations (session_id, data, tenant_id)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (session_id)
                    DO UPDATE SET data = EXCLUDED.data, updated_at = NOW()
                """, (session_id, json.dumps(convo), tenant_id))
            else:
                cur.execute("""
                    INSERT INTO conversations (session_id, data)
                    VALUES (%s, %s)
                    ON CONFLICT (session_id)
                    DO UPDATE SET data = EXCLUDED.data, updated_at = NOW()
                """, (session_id, json.dumps(convo)))
        conn.commit()
    finally:
        _pool.putconn(conn)


def load_all_conversations(tenant_id=None):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            if tenant_id is not None:
                cur.execute("SELECT session_id, data FROM conversations WHERE tenant_id = %s", (tenant_id,))
            else:
                cur.execute("SELECT session_id, data FROM conversations")
            return {row[0]: row[1] for row in cur.fetchall()}
    finally:
        _pool.putconn(conn)


def get_conversation_tenant_id(session_id):
    """Get the tenant_id for a conversation."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT tenant_id FROM conversations WHERE session_id = %s", (session_id,))
            row = cur.fetchone()
            return row[0] if row else None
    finally:
        _pool.putconn(conn)


# ═══════════════════════════════════
# ERROR LOG
# ═══════════════════════════════════

def log_error(session_id, error_type, error_msg, context=None, tenant_id=None):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO error_log (session_id, tenant_id, error_type, error_msg, context)
                VALUES (%s, %s, %s, %s, %s)
            """, (session_id, tenant_id, error_type, str(error_msg), json.dumps(context or {})))
        conn.commit()
    finally:
        _pool.putconn(conn)


def load_errors(limit=50, tenant_id=None):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            if tenant_id is not None:
                cur.execute("""
                    SELECT id, session_id, error_type, error_msg, context, created_at
                    FROM error_log WHERE tenant_id = %s
                    ORDER BY created_at DESC LIMIT %s
                """, (tenant_id, limit))
            else:
                cur.execute("""
                    SELECT id, session_id, error_type, error_msg, context, created_at
                    FROM error_log ORDER BY created_at DESC LIMIT %s
                """, (limit,))
            return [{"id": r[0], "session_id": r[1], "error_type": r[2],
                     "error_msg": r[3], "context": r[4],
                     "created_at": r[5].isoformat() if r[5] else None}
                    for r in cur.fetchall()]
    finally:
        _pool.putconn(conn)


def clear_errors(tenant_id=None):
    """Delete all error_log rows for a tenant (or all rows if tenant_id
    is None, reserved for admin maintenance). Returns the row count that
    was removed."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            if tenant_id is not None:
                cur.execute("DELETE FROM error_log WHERE tenant_id = %s", (tenant_id,))
            else:
                cur.execute("DELETE FROM error_log")
            removed = cur.rowcount
        conn.commit()
        return removed
    finally:
        _pool.putconn(conn)


def delete_conversation(session_id):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM conversations WHERE session_id = %s", (session_id,))
        conn.commit()
    finally:
        _pool.putconn(conn)


# ═══════════════════════════════════
# PRICE HISTORY
# ═══════════════════════════════════

def _normalize_destination(dest):
    """Normalize destination for consistent lookups."""
    import unicodedata
    s = dest.strip().lower()
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s


def record_prices(destination, results, quote_request):
    """Record min/max prices from a search into price_history.

    Called after every successful multi-provider search to build
    the historical price database. Prices are stored per travel_month
    so seasonal patterns are captured (December ≠ August).
    """
    if not results or not _pool:
        return

    dest_key = _normalize_destination(destination)
    adults = quote_request.get("adultos", 2)
    children = quote_request.get("ninos", 0)

    # Determine travel month from check-in date
    travel_month = 0
    try:
        fecha_ida = quote_request.get("fecha_ida", "")
        if fecha_ida:
            travel_month = int(fecha_ida.split("-")[1])
    except Exception:
        pass

    # Group results by (stars, board, nights)
    groups = {}
    for r in results:
        stars = r.get("stars", 0) or 0
        board = (r.get("board") or "").strip()
        nights = r.get("nights", 0) or 0
        price = r.get("price_total", 0) or 0
        currency = r.get("price_currency", "MXN")
        supplier = r.get("supplier", "")

        if price <= 0 or nights <= 0:
            continue

        key = (stars, board, nights)
        if key not in groups:
            groups[key] = {"min": price, "max": price, "currency": currency, "supplier": supplier, "count": 1}
        else:
            groups[key]["min"] = min(groups[key]["min"], price)
            groups[key]["max"] = max(groups[key]["max"], price)
            groups[key]["count"] += 1

    if not groups:
        return

    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            for (stars, board, nights), data in groups.items():
                cur.execute("""
                    INSERT INTO price_history
                        (destination, stars, board, nights, adults, children,
                         travel_month, min_price, max_price, currency,
                         sample_count, last_supplier, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (destination, stars, board, nights, adults, children, travel_month)
                    DO UPDATE SET
                        min_price = LEAST(price_history.min_price, EXCLUDED.min_price),
                        max_price = GREATEST(price_history.max_price, EXCLUDED.max_price),
                        sample_count = price_history.sample_count + EXCLUDED.sample_count,
                        last_supplier = EXCLUDED.last_supplier,
                        updated_at = NOW()
                """, (
                    dest_key, stars, board, nights, adults, children,
                    travel_month, data["min"], data["max"], data["currency"],
                    data["count"], data["supplier"],
                ))
        conn.commit()
    except Exception as e:
        print(f"[PriceHistory] Record error: {e}", flush=True)
        conn.rollback()
    finally:
        _pool.putconn(conn)


def get_price_range(destination, stars=0, board="", nights=5, adults=2, children=0, travel_month=0):
    """Look up historical price range for a destination+criteria+season.

    Cascade: exact month → nearby months (±1) → any month → any criteria.
    Returns: {"min": float, "max": float, "currency": str, "samples": int,
              "last_updated": str, "seasonal": bool}
    or None if no data.
    """
    if not _pool:
        return None

    dest_key = _normalize_destination(destination)
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            # 1. Exact match: dest+stars+board+nights+occ+month
            if travel_month > 0:
                cur.execute("""
                    SELECT MIN(min_price), MAX(max_price), MIN(currency),
                           SUM(sample_count), MAX(updated_at)
                    FROM price_history
                    WHERE destination = %s AND stars = %s AND board = %s
                        AND nights = %s AND adults = %s AND children = %s
                        AND travel_month = %s
                """, (dest_key, stars, board, nights, adults, children, travel_month))
                row = cur.fetchone()
                if row and row[0]:
                    return _price_row(row, seasonal=True)

                # 2. Nearby months (±1) for same criteria
                nearby = [(travel_month - 1) if travel_month > 1 else 12,
                           (travel_month + 1) if travel_month < 12 else 1]
                cur.execute("""
                    SELECT MIN(min_price), MAX(max_price), MIN(currency),
                           SUM(sample_count), MAX(updated_at)
                    FROM price_history
                    WHERE destination = %s AND (stars = %s OR %s = 0)
                        AND travel_month IN (%s, %s)
                """, (dest_key, stars, stars, nearby[0], nearby[1]))
                row = cur.fetchone()
                if row and row[0]:
                    return _price_row(row, seasonal=True)

            # 3. Same destination+stars, any month
            cur.execute("""
                SELECT MIN(min_price), MAX(max_price), MIN(currency),
                       SUM(sample_count), MAX(updated_at)
                FROM price_history
                WHERE destination = %s AND (stars = %s OR %s = 0)
            """, (dest_key, stars, stars))
            row = cur.fetchone()
            if row and row[0]:
                return _price_row(row, seasonal=False)

            # 4. Last resort: any criteria for this destination
            cur.execute("""
                SELECT MIN(min_price), MAX(max_price), MIN(currency),
                       SUM(sample_count), MAX(updated_at)
                FROM price_history
                WHERE destination = %s
            """, (dest_key,))
            row = cur.fetchone()
            if row and row[0]:
                return _price_row(row, seasonal=False)

            return None
    finally:
        _pool.putconn(conn)


def _price_row(row, seasonal=False):
    return {
        "min": float(row[0]),
        "max": float(row[1]),
        "currency": row[2] or "MXN",
        "samples": int(row[3] or 0),
        "last_updated": row[4].isoformat() if row[4] else None,
        "seasonal": seasonal,
    }


# ═══════════════════════════════════════════════════════════════════════
# CRM — extracciones, clientes y ventas
# ═══════════════════════════════════════════════════════════════════════
#
# El diseño y el porqué están en docs/crm/schema_v0.sql. Lo único que hay
# que tener presente al leer esto: nada llega a `ventas` sin pasar por
# `extracciones`, y al confirmar se guardan las dos versiones —lo que
# propuso la IA y lo que dejó el usuario— porque esa diferencia es el
# único dato que después permite medir si la IA extrae bien.

_CAMPOS_VENTA = (
    "destino", "fecha_ida", "fecha_vuelta", "adultos", "ninos", "edades_ninos",
    "categoria_hotel", "hotel", "tipo", "ciudad_salida", "precio_venta",
    "costo", "comision", "moneda", "proveedor", "numero_reserva", "estatus",
    "notas", "tipo_documento", "fecha_limite_pago",
)


def _filas_a_dicts(cur):
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _igual(a, b):
    """Compara dos valores tolerando diferencias que no son correcciones:
    None contra cadena vacía, 0 contra vacío, número guardado como texto."""
    vacios = (None, "", 0, 0.0)
    a_vacio = a in vacios or a == []
    b_vacio = b in vacios or b == []
    if a_vacio and b_vacio:
        return True
    if isinstance(a, (list, tuple)) or isinstance(b, (list, tuple)):
        return list(a or []) == list(b or [])
    if isinstance(a, (int, float)) or isinstance(b, (int, float)):
        try:
            return float(a or 0) == float(b or 0)
        except (TypeError, ValueError):
            return str(a) == str(b)
    return str(a or "").strip() == str(b or "").strip()


def crear_extraccion(tenant_id, texto, origen, propuesta, modelo, vendedor_id=None,
                     archivos=None):
    """Guarda lo que la IA propuso, en espera de que un humano lo confirme."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO extracciones
                    (tenant_id, vendedor_id, texto_original, origen, propuesta,
                     modelo, archivos)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (tenant_id, vendedor_id, texto, origen,
                  json.dumps(propuesta, default=str), modelo,
                  json.dumps(archivos or [])))
            nuevo = cur.fetchone()[0]
        conn.commit()
        return nuevo
    finally:
        _pool.putconn(conn)


def get_extraccion(extraccion_id, tenant_id):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM extracciones WHERE id = %s AND tenant_id = %s",
                (extraccion_id, tenant_id))
            filas = _filas_a_dicts(cur)
            return filas[0] if filas else None
    finally:
        _pool.putconn(conn)


def listar_extracciones(tenant_id, estatus="pendiente", limite=50,
                        vendedor_id=None):
    """Las extracciones de la franquicia, o las de un usuario.

    `vendedor_id` no es un lujo: lo pendiente es de quien lo mandó, no de la
    agencia. Sin este filtro, Gisela escribió "Hola" y el bot le contestó con
    la venta que Edgar tenía a medio confirmar —su cliente, su precio— y
    después la liga que ella mandó se sumó a la venta de él. Con tres
    vendedores por franquicia eso pasa a diario.

    El panel sí quiere verlas todas, así que el filtro es opcional.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, origen, modelo, propuesta, confirmado, estatus,
                       sin_cambios, venta_id, created_at, archivos,
                       precio_preguntado, limite_preguntado,
                       ultimo_bot, duplicado_avisado
                FROM extracciones
                WHERE tenant_id = %s AND (%s = '' OR estatus = %s)
                  AND (%s::int IS NULL OR vendedor_id = %s)
                ORDER BY created_at DESC
                LIMIT %s
            """, (tenant_id, estatus, estatus, vendedor_id, vendedor_id, limite))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def _upsert_cliente(cur, tenant_id, nombre, telefono, email=""):
    """Encuentra o crea el cliente. Se identifica por teléfono, que es lo
    único que siempre existe en una conversación de WhatsApp. Sin teléfono
    se crea uno nuevo: preferimos un duplicado visible a mezclar dos
    personas distintas bajo el mismo registro."""
    telefono = (telefono or "").strip()
    nombre = (nombre or "").strip() or "Sin nombre"
    if telefono:
        cur.execute(
            "SELECT id FROM clientes WHERE tenant_id = %s AND telefono = %s",
            (tenant_id, telefono))
        fila = cur.fetchone()
        if fila:
            cur.execute(
                "UPDATE clientes SET nombre = %s, updated_at = NOW() WHERE id = %s",
                (nombre, fila[0]))
            return fila[0]
    cur.execute("""
        INSERT INTO clientes (tenant_id, nombre, telefono, email)
        VALUES (%s, %s, %s, %s) RETURNING id
    """, (tenant_id, nombre, telefono or None, (email or "").strip() or None))
    return cur.fetchone()[0]


def confirmar_extraccion(extraccion_id, tenant_id, confirmado,
                         textos_por_ruta=None):
    """El usuario revisó la propuesta y la dio por buena, con o sin
    correcciones. Crea el cliente y la venta, y deja registrado si hubo que
    corregir algo — esa bandera es la métrica de calidad de la extracción.

    `textos_por_ruta` es {ruta: texto}, calculado por quien llama —este
    módulo no habla con el modelo, a propósito— para que el PDF que
    ORIGINÓ la venta quede con su texto desde el día uno, en vez de
    guardarse mudo como pasaba antes: se podía preguntar sobre un
    documento adjuntado después, pero no sobre el que creó la venta.

    Devuelve {"id", "folio"}. El `id` es la llave de la base; el `folio` es
    el número que cuenta desde 1 para esta franquicia y es el que se le
    enseña al usuario.
    """
    textos_por_ruta = textos_por_ruta or {}
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT propuesta, estatus, archivos, vendedor_id, origen
                FROM extracciones
                WHERE id = %s AND tenant_id = %s
            """, (extraccion_id, tenant_id))
            fila = cur.fetchone()
            if not fila:
                raise ValueError("extraccion no encontrada")
            if fila[1] != "pendiente":
                raise ValueError("la extraccion ya esta " + str(fila[1]))
            propuesta = fila[0] or {}
            archivos, vendedor_id, origen = fila[2], fila[3], fila[4]

            comparables = _CAMPOS_VENTA + ("nombre_cliente", "telefono_cliente")
            sin_cambios = all(
                _igual(propuesta.get(c), confirmado.get(c)) for c in comparables
            )

            cliente_id = _upsert_cliente(
                cur, tenant_id,
                confirmado.get("nombre_cliente"),
                confirmado.get("telefono_cliente"),
            )

            # Candado por franquicia mientras se calcula el folio, para que
            # dos ventas registradas en el mismo instante no se lleven el
            # mismo número. Es un candado de transacción: se libera solo al
            # confirmar, y solo bloquea a esa franquicia — dos agencias
            # registrando a la vez no se estorban.
            cur.execute("SELECT pg_advisory_xact_lock(%s, %s)", (42, tenant_id))
            cur.execute(
                "SELECT coalesce(max(folio), 0) + 1 FROM ventas WHERE tenant_id = %s",
                (tenant_id,))
            folio = cur.fetchone()[0]

            cur.execute("""
                INSERT INTO ventas (
                    tenant_id, vendedor_id, folio, cliente_id, destino,
                    fecha_cierre, fecha_ida, fecha_vuelta, fecha_limite_pago,
                    adultos, ninos, edades_ninos, categoria_hotel, hotel, tipo,
                    ciudad_salida, precio_venta, costo, comision, moneda,
                    proveedor, numero_reserva, estatus, notas
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                ) RETURNING id, folio
            """, (
                # De quién es la venta. Se venía leyendo de la extracción
                # para marcar quién subió los documentos, y se perdía aquí:
                # las ventas nacían sin dueño. Eso dejaba las comisiones
                # todas en "Sin asignar", y `puede_editar` —que compara
                # contra este campo— le habría negado a un empleado editar
                # sus propias ventas en cuanto una franquicia tuviera a
                # alguien que no sea dueño.
                tenant_id, vendedor_id, folio, cliente_id,
                (confirmado.get("destino") or "").strip() or "Sin destino",
                # La fecha de RESERVA: cuándo se vendió, no cuándo viaja ni
                # cuándo el mayorista pague. Es la convención con la que la
                # industria mide la producción del mes, y es la que el
                # equipo siente como suya. Se asume hoy porque el 95% de las
                # veces se registra el mismo día; quien capture tarde la
                # corrige por chat.
                #
                # Hoy en hora de México y no del servidor: Railway corre en
                # UTC y a partir de las 18:00 hora local ya es el día
                # siguiente allá, lo que mandaría ventas al mes que no es.
                _hoy_mx(),
                confirmado.get("fecha_ida") or None,
                confirmado.get("fecha_vuelta") or None,
                confirmado.get("fecha_limite_pago") or None,
                int(confirmado.get("adultos") or 0),
                int(confirmado.get("ninos") or 0),
                confirmado.get("edades_ninos") or [],
                confirmado.get("categoria_hotel") or "",
                confirmado.get("hotel") or "",
                confirmado.get("tipo") or "",
                confirmado.get("ciudad_salida") or "",
                confirmado.get("precio_venta") or None,
                confirmado.get("costo") or None,
                confirmado.get("comision") or None,
                confirmado.get("moneda") or "MXN",
                confirmado.get("proveedor") or "",
                confirmado.get("numero_reserva") or "",
                confirmado.get("estatus") or "cotizada",
                confirmado.get("notas") or "",
            ))
            venta_id, folio = cur.fetchone()

            # Los archivos que originaron la extracción ya tienen dónde
            # colgarse.
            for arch in (archivos or []):
                if not arch.get("path"):
                    continue
                # Qué es cada archivo lo dice el modelo, que lo leyó entero,
                # no el nombre del archivo. La primera versión miraba si el
                # nombre traía la palabra "voucher" — absurdo teniendo a
                # alguien que ya leyó el documento.
                arch["tipo"] = (confirmado.get("tipo_documento")
                                or arch.get("tipo") or "otro")
                cur.execute("""
                    INSERT INTO documentos
                        (venta_id, tipo, nombre_archivo, url, subido_por, texto)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (venta_id, arch.get("tipo") or "otro",
                      arch.get("nombre") or "documento", arch["path"],
                      vendedor_id,
                      (textos_por_ruta.get(arch["path"]) or "")[:200000]
                      or None))

            cur.execute("""
                UPDATE extracciones
                SET confirmado = %s, sin_cambios = %s, estatus = 'confirmada',
                    venta_id = %s, confirmada_at = NOW()
                WHERE id = %s
            """, (json.dumps(confirmado, default=str), sin_cambios,
                  venta_id, extraccion_id))
        conn.commit()
        return {"id": venta_id, "folio": folio}
    except Exception:
        conn.rollback()
        raise
    finally:
        _pool.putconn(conn)


def descartar_extraccion(extraccion_id, tenant_id):
    """El usuario decidio que de ahi no sale una venta."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE extracciones SET estatus = 'descartada'
                WHERE id = %s AND tenant_id = %s AND estatus = 'pendiente'
            """, (extraccion_id, tenant_id))
            cambiadas = cur.rowcount
        conn.commit()
        return cambiadas > 0
    finally:
        _pool.putconn(conn)


def listar_ventas(tenant_id, limite=100):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT v.*, c.nombre AS cliente_nombre,
                       c.telefono AS cliente_telefono,
                       -- LEFT: una venta registrada antes de que existieran
                       -- los usuarios no tiene ninguno, y perderla de la
                       -- lista por eso sería peor que mostrarla sin nombre.
                       COALESCE(ve.nombre, '') AS vendedor_nombre,
                       -- Lo abonado se suma aquí y lo restante lo calcula
                       -- el panel. Guardarlo sería tener un total al lado
                       -- de sus partes, que tarde o temprano no coinciden.
                       COALESCE((SELECT sum(p.monto) FROM pagos p
                                 WHERE p.venta_id = v.id), 0) AS abonado
                FROM ventas v
                JOIN clientes c ON c.id = v.cliente_id
                LEFT JOIN vendedores ve ON ve.id = v.vendedor_id
                WHERE v.tenant_id = %s
                ORDER BY v.created_at DESC
                LIMIT %s
            """, (tenant_id, limite))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def metricas_extraccion(tenant_id):
    """Qué tan bien extrae la IA, según las correcciones de los usuarios.

    Es la única medida honesta que vamos a tener hasta que exista un eval
    formal, y no cuesta trabajo humano extra: sale de confirmar ventas.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT origen,
                       count(*) AS confirmadas,
                       count(*) FILTER (WHERE sin_cambios) AS sin_correccion
                FROM extracciones
                WHERE tenant_id = %s AND estatus = 'confirmada'
                GROUP BY origen
            """, (tenant_id,))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def guardar_borrador(extraccion_id, tenant_id, borrador):
    """Guarda el estado de la venta tras una corrección del usuario.

    Escribe en `confirmado`, NUNCA en `propuesta`. La distinción es la razón
    de ser de esta tabla: `propuesta` es lo que la IA dijo la primera vez y
    tiene que quedar intacto, porque comparar esas dos columnas es lo único
    que después dice si la IA extrae bien. Sobrescribir la propuesta con la
    versión corregida hace que toda extracción parezca perfecta.

    Corregir también reabre la reja del dinero. La reja pregunta una vez por
    el precio y la comisión, y si el usuario insiste se registra sin ellos —
    pero insistir es confirmar otra vez SIN aportar nada nuevo. Gisela
    contestó el precio y dejó la comisión sin responder; al confirmar de
    nuevo el bot registró la venta sin comisión porque "ya había preguntado".
    Ella no estaba insistiendo, estaba avanzando.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE extracciones
                SET confirmado = %s, precio_preguntado = FALSE,
                    limite_preguntado = FALSE
                WHERE id = %s AND tenant_id = %s AND estatus = 'pendiente'
            """, (json.dumps(borrador, default=str), extraccion_id, tenant_id))
            cambiadas = cur.rowcount
        conn.commit()
        return cambiadas > 0
    finally:
        _pool.putconn(conn)


def _normaliza_whatsapp(numero):
    """Se queda con los últimos 10 dígitos del número.

    En México el mismo teléfono llega escrito de tres formas según quién lo
    mande: 5518542255, +525518542255 y +5215518542255 — el famoso "1" que se
    cuela entre la clave de país y el número. Los registros de Twilio de hoy
    traen las dos últimas para la misma persona.

    Comparar el número completo hace que el usuario no se reconozca a sí
    mismo según por dónde entró el mensaje. Los últimos 10 dígitos son el
    número nacional y son estables.

    El riesgo es un choque con un número de otro país que termine igual. Es
    aceptable para un producto que vende a franquicias mexicanas, y de todos
    modos la búsqueda está acotada a una sola franquicia.
    """
    digitos = "".join(c for c in (numero or "") if c.isdigit())
    return digitos[-10:] if len(digitos) >= 10 else digitos


def get_vendedor_por_whatsapp(tenant_id, numero):
    """Identifica al usuario por el número desde el que escribe. Es lo que
    separa 'un cliente pidiendo cotización' de 'el franquiciatario
    registrando una venta' — el mismo número de la agencia recibe a los dos."""
    digitos = _normaliza_whatsapp(numero)
    if not digitos:
        return None
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT * FROM vendedores
                WHERE tenant_id = %s AND activo
                  AND right(regexp_replace(coalesce(whatsapp, ''), '[^0-9]', '', 'g'), 10) = %s
            """, (tenant_id, digitos))
            filas = _filas_a_dicts(cur)
            return filas[0] if filas else None
    finally:
        _pool.putconn(conn)


def crear_vendedor(tenant_id, nombre, whatsapp="", email=""):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            # Se guarda el número tal como venga, no normalizado: para
            # comparar bastan los últimos diez dígitos (lo hace la consulta),
            # pero para MANDARLE un mensaje hace falta el número completo con
            # su clave de país. Normalizar al guardar tiraba justo eso.
            cur.execute("""
                INSERT INTO vendedores (tenant_id, nombre, whatsapp, email)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (tenant_id, whatsapp) DO UPDATE
                    SET nombre = EXCLUDED.nombre, activo = TRUE
                RETURNING id
            """, (tenant_id, nombre, (whatsapp or "").strip() or None,
                  (email or "").strip() or None))
            nuevo = cur.fetchone()[0]
        conn.commit()
        return nuevo
    finally:
        _pool.putconn(conn)


def listar_vendedores(tenant_id):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, nombre, whatsapp, email, activo, created_at
                FROM vendedores WHERE tenant_id = %s ORDER BY id
            """, (tenant_id,))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def get_vendedor(vendedor_id, tenant_id):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM vendedores WHERE id = %s AND tenant_id = %s",
                (vendedor_id, tenant_id))
            filas = _filas_a_dicts(cur)
            return filas[0] if filas else None
    finally:
        _pool.putconn(conn)


# ── Calidad de la extracción, campo por campo ───────────────────────────
#
# La bandera `sin_cambios` sola no alcanza, y la primera venta real lo dejó
# claro: el usuario corrigió cuatro campos, pero tres eran ortografía
# ("Mega Travel" → "MegaTravel", "Ciudad de México" → "CDMX") y solo uno era
# un error de verdad, el precio. Con un booleano esa extracción cuenta igual
# de mal que una donde la IA se hubiera inventado al cliente.
#
# Por eso se separan dos clases de campo:
#
#   FONDO  — cambiarlos cambia lo que dice la venta. Si aquí hay corrección,
#            la IA se equivocó y eso es lo que hay que medir y mejorar.
#   FORMA  — el mismo dato escrito distinto. Son convenciones de la agencia,
#            no fallas. Se cuentan aparte porque una tasa alta aquí dice algo
#            útil (vale la pena enseñarle la convención) pero no es calidad.
#
# Esto se puede calcular hacia atrás sobre todo lo ya guardado, porque desde
# el día uno se guardan las dos versiones.

CAMPOS_FONDO = (
    "nombre_cliente", "telefono_cliente", "destino", "fecha_ida", "fecha_vuelta",
    "adultos", "ninos", "edades_ninos", "precio_venta", "costo", "comision",
    "moneda", "estatus", "hotel",
)

CAMPOS_FORMA = (
    "categoria_hotel", "tipo", "ciudad_salida", "proveedor", "notas",
)


def calidad_extraccion(tenant_id):
    """Qué tan bien extrae la IA, campo por campo, según las correcciones
    reales de los usuarios.

    No cuesta trabajo humano extra: sale de confirmar ventas. Devuelve un
    diccionario con el total de extracciones confirmadas, cuántas llegaron
    limpias en los campos de fondo, y el detalle por campo ordenado por el
    que más se corrige.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT origen, propuesta, confirmado
                FROM extracciones
                WHERE tenant_id = %s AND estatus = 'confirmada'
                  AND confirmado IS NOT NULL
            """, (tenant_id,))
            filas = cur.fetchall()
    finally:
        _pool.putconn(conn)

    # Un registro puede no tener ni una corrección y aun así ser malo: si la
    # venta quedó sin precio, el usuario confirma sin tocar nada y la métrica
    # la cuenta como perfecta. Pasó con una venta real. Por eso se cuentan
    # aparte los campos críticos que quedaron vacíos.
    CRITICOS = ("precio_venta", "destino", "fecha_ida", "nombre_cliente")

    total = len(filas)
    por_campo = {}
    limpias_fondo = 0
    completas = 0
    vacios_criticos = {}
    por_origen = {}

    for origen, propuesta, confirmado in filas:
        propuesta = propuesta or {}
        confirmado = confirmado or {}
        o = por_origen.setdefault(origen or "?", {"total": 0, "limpias_fondo": 0})
        o["total"] += 1
        hubo_error = False
        for campo in CAMPOS_FONDO + CAMPOS_FORMA:
            # Solo cuenta si el campo venía en la propuesta: un campo que la
            # IA nunca vio y el usuario capturó de cero no es un error suyo.
            if campo not in propuesta:
                continue
            reg = por_campo.setdefault(campo, {"revisado": 0, "corregido": 0})
            reg["revisado"] += 1
            if not _igual(propuesta.get(campo), confirmado.get(campo)):
                reg["corregido"] += 1
                if campo in CAMPOS_FONDO:
                    hubo_error = True
        if not hubo_error:
            limpias_fondo += 1
            o["limpias_fondo"] += 1

        faltantes = [c for c in CRITICOS if not confirmado.get(c)]
        for c in faltantes:
            vacios_criticos[c] = vacios_criticos.get(c, 0) + 1
        if not faltantes:
            completas += 1

    detalle = sorted(
        (
            {
                "campo": c,
                "clase": "fondo" if c in CAMPOS_FONDO else "forma",
                "revisado": d["revisado"],
                "corregido": d["corregido"],
                "tasa_error": round(d["corregido"] / d["revisado"], 3) if d["revisado"] else None,
            }
            for c, d in por_campo.items()
        ),
        key=lambda x: (-(x["tasa_error"] or 0), x["campo"]),
    )

    return {
        "confirmadas": total,
        "limpias_en_fondo": limpias_fondo,
        # La medida que importa: en qué porcentaje de ventas la IA no se
        # equivocó en nada que cambie el significado del registro.
        "precision_fondo": round(limpias_fondo / total, 3) if total else None,
        # Cuántas ventas quedaron con todo lo crítico lleno. Es una medida
        # distinta de la precisión: mide si el registro sirve, no si la IA
        # acertó.
        "completas": completas,
        "completitud": round(completas / total, 3) if total else None,
        "vacios_criticos": vacios_criticos,
        "por_origen": por_origen,
        "por_campo": detalle,
    }


def listar_documentos(venta_id, tenant_id):
    """Los archivos de una venta. Se filtra por tenant en el join para que
    nadie pueda pedir los documentos de otra franquicia con un id adivinado."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT d.* FROM documentos d
                JOIN ventas v ON v.id = d.venta_id
                WHERE d.venta_id = %s AND v.tenant_id = %s
                ORDER BY d.created_at DESC
            """, (venta_id, tenant_id))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def guardar_documento(venta_id, tenant_id, nombre, ruta, tipo="otro",
                      subido_por=None, texto=None):
    """Pega un archivo a una venta que YA existe.

    Hasta ahora un archivo solo se guardaba cuando CREABA una venta: el que
    llegaba después —el itinerario, el voucher, el comprobante de pago— no
    tenía dónde colgarse y el bot lo trataba como una venta nueva.

    Devuelve el id del documento, o None si esa venta no es de esta
    franquicia. La comprobación va aquí y no en quien llama: es la frontera
    entre los datos de dos agencias.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM ventas WHERE id = %s AND tenant_id = %s",
                        (venta_id, tenant_id))
            if not cur.fetchone():
                return None
            cur.execute("""
                INSERT INTO documentos
                    (venta_id, tipo, nombre_archivo, url, subido_por, texto)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
            """, (venta_id, tipo, nombre, ruta, subido_por,
                  (texto or "")[:200000] or None))
            doc_id = cur.fetchone()[0]
        conn.commit()
    finally:
        _pool.putconn(conn)
    return doc_id


def texto_de_documentos(venta_id, tenant_id):
    """Lo que dicen los documentos de una venta, para poder contestar sobre
    ellos sin volver a abrir cada archivo."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT d.nombre_archivo, d.tipo, d.texto
                FROM documentos d
                JOIN ventas v ON v.id = d.venta_id
                WHERE d.venta_id = %s AND v.tenant_id = %s
                  AND d.texto IS NOT NULL AND d.texto <> ''
                ORDER BY d.created_at
            """, (venta_id, tenant_id))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def get_documento(documento_id, tenant_id):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT d.* FROM documentos d
                JOIN ventas v ON v.id = d.venta_id
                WHERE d.id = %s AND v.tenant_id = %s
            """, (documento_id, tenant_id))
            filas = _filas_a_dicts(cur)
            return filas[0] if filas else None
    finally:
        _pool.putconn(conn)


def eliminar_documento(documento_id, tenant_id):
    """Quita un documento adjuntado por error —a la venta equivocada, el
    archivo equivocado— de una venta de esta franquicia.

    Devuelve la fila borrada (para que quien llama pueda borrar también el
    archivo del disco con su `url`), o None si no era de este tenant. El
    borrado es real, no un estatus: a diferencia de una venta, un documento
    mal adjuntado no es un hecho de negocio que valga la pena conservar para
    reportes — es un error de captura que se corrige y ya.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                DELETE FROM documentos d
                USING ventas v
                WHERE d.id = %s AND v.id = d.venta_id AND v.tenant_id = %s
                RETURNING d.id, d.venta_id, d.nombre_archivo, d.url, d.tipo
            """, (documento_id, tenant_id))
            fila = cur.fetchone()
            if not fila:
                return None
            resultado = dict(zip(
                ("id", "venta_id", "nombre_archivo", "url", "tipo"), fila))
        conn.commit()
        return resultado
    finally:
        _pool.putconn(conn)


def agregar_archivo_a_extraccion(extraccion_id, tenant_id, archivo):
    """Suma un archivo a una extracción que sigue pendiente.

    Pasa cuando el usuario manda la conversación y después la cotización en
    PDF de la misma venta: no son dos ventas, son dos piezas de una.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE extracciones
                SET archivos = coalesce(archivos, '[]'::jsonb) || %s::jsonb
                WHERE id = %s AND tenant_id = %s AND estatus = 'pendiente'
            """, (json.dumps([archivo]), extraccion_id, tenant_id))
            cambiadas = cur.rowcount
        conn.commit()
        return cambiadas > 0
    finally:
        _pool.putconn(conn)


def marcar_archivo_decidido(extraccion_id, tenant_id, path):
    """Quita la marca de "pendiente de decidir" de un archivo, una vez que el
    usuario dijo si era de la misma venta o de otra."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE extracciones
                SET archivos = (
                    SELECT coalesce(jsonb_agg(
                        CASE WHEN a->>'path' = %s THEN a - 'pendiente' ELSE a END
                    ), '[]'::jsonb)
                    FROM jsonb_array_elements(coalesce(archivos, '[]'::jsonb)) a
                )
                WHERE id = %s AND tenant_id = %s
            """, (path, extraccion_id, tenant_id))
            cambiadas = cur.rowcount
        conn.commit()
        return cambiadas > 0
    finally:
        _pool.putconn(conn)


# ── Juntar los mensajes que llegan en ráfaga ────────────────────────────
#
# Gisela mandó dos PDFs de la misma venta —el voucher del vuelo y el del
# hotel— con dos segundos de diferencia. Cada mensaje entró por su lado, los
# dos preguntaron "¿hay una venta pendiente?" antes de que ninguno alcanzara
# a crear la suya, y el bot acabó pidiendo confirmación de dos ventas que
# eran una. Ninguna de las dos llamadas al modelo vio jamás al otro PDF.
#
# Eso no lo arregla un modelo más listo: no se puede razonar sobre algo que
# no está en el contexto. Lo que lo arregla es esperar un momento y procesar
# todo junto.
#
# La cola vive en la base y no en memoria porque el backend corre con tres
# procesos de gunicorn: dos mensajes seguidos pueden caer en procesos
# distintos, y la base es lo único que los tres comparten. El reclamo del
# lote es un UPDATE atómico, así que aunque tres procesos despierten a la
# vez, solo uno se lleva los mensajes y los demás no hacen nada.


def encolar_mensaje(tenant_id, vendedor_id, texto="", archivo_path=None,
                    archivo_nombre=None, content_type=None):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO mensajes_entrantes
                    (tenant_id, vendedor_id, texto, archivo_path, archivo_nombre,
                     content_type)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
            """, (tenant_id, vendedor_id, texto or "", archivo_path,
                  archivo_nombre, content_type))
            nuevo = cur.fetchone()[0]
        conn.commit()
        return nuevo
    finally:
        _pool.putconn(conn)


def reclamar_lote(tenant_id, vendedor_id):
    """Se lleva todos los mensajes sin procesar de ese usuario.

    Devuelve la lista, o vacío si otro proceso se los llevó primero. El
    `RETURNING` sobre el `UPDATE` es lo que lo hace atómico: dos procesos no
    pueden llevarse la misma fila.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE mensajes_entrantes
                SET procesado_at = NOW()
                WHERE id IN (
                    SELECT id FROM mensajes_entrantes
                    WHERE tenant_id = %s AND vendedor_id = %s
                      AND procesado_at IS NULL
                    ORDER BY created_at
                    FOR UPDATE SKIP LOCKED
                )
                RETURNING id, texto, archivo_path, archivo_nombre, content_type,
                          created_at
            """, (tenant_id, vendedor_id))
            filas = _filas_a_dicts(cur)
        conn.commit()
        return sorted(filas, key=lambda f: f["created_at"])
    finally:
        _pool.putconn(conn)


def limpiar_mensajes_viejos(dias=7):
    """La cola es de paso, no un archivo histórico. El texto de los mensajes
    es dato personal del cliente y no tiene por qué quedarse."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                DELETE FROM mensajes_entrantes
                WHERE procesado_at IS NOT NULL
                  AND procesado_at < NOW() - (%s || ' days')::interval
            """, (str(dias),))
            borradas = cur.rowcount
        conn.commit()
        return borradas
    finally:
        _pool.putconn(conn)


def marcar_bienvenida(vendedor_id, tenant_id):
    """Deja constancia de que ya se le explicó al usuario cómo funciona.

    Devuelve True solo la primera vez. El UPDATE con la condición adentro es
    lo que hace que, si dos mensajes suyos entran a la vez por procesos
    distintos, solo uno mande la bienvenida.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE vendedores SET bienvenida_at = NOW()
                WHERE id = %s AND tenant_id = %s AND bienvenida_at IS NULL
            """, (vendedor_id, tenant_id))
            primera = cur.rowcount > 0
        conn.commit()
        return primera
    finally:
        _pool.putconn(conn)


CACHE_DIAS = 30


def cache_extraccion_get(clave):
    """La propuesta que ya se sacó de este material, si sigue vigente."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT propuesta, modelo FROM cache_extraccion
                WHERE clave = %s AND created_at > now() - make_interval(days => %s)
            """, (clave, CACHE_DIAS))
            fila = cur.fetchone()
            return (fila[0], fila[1]) if fila else None
    finally:
        _pool.putconn(conn)


def cache_extraccion_put(clave, propuesta, modelo):
    """Guarda lo extraído. Si ya estaba, se refresca la fecha."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO cache_extraccion (clave, propuesta, modelo)
                VALUES (%s, %s, %s)
                ON CONFLICT (clave) DO UPDATE
                    SET propuesta = EXCLUDED.propuesta,
                        modelo = EXCLUDED.modelo,
                        created_at = now()
            """, (clave, json.dumps(propuesta, default=str), modelo))
        conn.commit()
    finally:
        _pool.putconn(conn)


def _norm(txt):
    """Compara nombres y lugares como los compararía una persona.

    Sin acentos, sin mayúsculas y sin lo que va después de una coma: "Los
    Cabos, BCS" y "Los Cabos" son el mismo destino, y "JAVIER DUARTE" y
    "Javier Duarte" el mismo cliente.
    """
    import unicodedata
    txt = (txt or "").split(",")[0]
    txt = unicodedata.normalize("NFKD", txt)
    txt = "".join(c for c in txt if not unicodedata.combining(c))
    return " ".join(txt.lower().split())


def venta_duplicada(tenant_id, propuesta):
    """La venta ya registrada que es esta misma, si la hay.

    Se busca por lo que la venta dice, no por de dónde salió. Comparar el
    material no alcanza: el usuario puede re-exportar el chat con dos
    mensajes más, mandar primero el voucher y después dictar la venta, o
    registrar una que su compañera ya registró — material distinto, misma
    venta.

    La huella de una venta es el cliente, el destino y el día de salida: un
    cliente no vuela al mismo lugar el mismo día dos veces. El cliente se
    identifica por teléfono cuando lo hay y por nombre cuando no, igual que
    en `_upsert_cliente`.

    Devuelve {"id", "folio", "created_at"} o None. Nunca decide nada: avisar
    o no es de quien llama.
    """
    fecha = propuesta.get("fecha_ida")
    destino = _norm(propuesta.get("destino"))
    if not fecha or not destino:
        # Sin fecha o sin destino no hay huella suficiente. Preferimos no
        # avisar a avisar mal: un falso duplicado le hace dudar de una venta
        # buena, y eso cuesta más que un registro repetido.
        return None

    nombre = _norm(propuesta.get("nombre_cliente"))
    tel = "".join(ch for ch in (propuesta.get("telefono_cliente") or "") if ch.isdigit())[-10:]

    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT v.id, v.folio, v.created_at, v.destino,
                       c.nombre, c.telefono
                FROM ventas v
                JOIN clientes c ON c.id = v.cliente_id
                WHERE v.tenant_id = %s AND v.fecha_ida = %s
                ORDER BY v.created_at DESC
            """, (tenant_id, fecha))
            for vid, folio, creada, dest, cnombre, ctel in cur.fetchall():
                if _norm(dest) != destino:
                    continue
                otro_tel = "".join(ch for ch in (ctel or "") if ch.isdigit())[-10:]
                mismo = (tel and otro_tel and tel == otro_tel) or                         (not (tel and otro_tel) and nombre and _norm(cnombre) == nombre)
                if mismo:
                    return {"id": vid, "folio": folio, "created_at": creada}
    finally:
        _pool.putconn(conn)
    return None


def marcar_duplicado_avisado(extraccion_id, tenant_id):
    """Ya se avisó que parecía repetida. Si insiste, se registra."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE extracciones SET duplicado_avisado = TRUE
                WHERE id = %s AND tenant_id = %s
            """, (extraccion_id, tenant_id))
        conn.commit()
    finally:
        _pool.putconn(conn)


# Lo que un usuario puede cambiar por WhatsApp. Deliberadamente NO están
# `tenant_id`, `vendedor_id`, `folio` ni `created_at`: son la identidad de la
# venta, no sus datos, y moverlos desde un chat rompe la contabilidad sin que
# nadie se entere.
def _hoy_mx():
    """Hoy donde está la agencia, no donde está el servidor.

    Se toma prestado de `crm.extraction`, que es donde vive la zona y su
    respaldo. Railway corre en UTC: a partir de las 18:00 hora de México ya
    es el día siguiente allá, y una venta registrada el 30 por la noche
    caería en el mes siguiente.
    """
    from crm.extraction import hoy
    return hoy()


CAMPOS_EDITABLES = {
    "destino", "fecha_ida", "fecha_vuelta", "adultos", "ninos",
    "categoria_hotel", "hotel", "tipo", "ciudad_salida",
    "precio_venta", "costo", "comision", "moneda", "proveedor",
    "numero_reserva", "estatus", "notas",
    "motivo_cancelacion", "detalle_cancelacion",
    # Cuándo se reservó. Se pone sola al registrar, pero se edita: alguien
    # que captura el lunes la venta del sábado necesita poder moverla, o su
    # reporte de comisiones pone el dinero en el mes equivocado.
    "fecha_cierre",
    # Hasta cuándo hay que liquidarle al mayorista.
    "fecha_limite_pago",
}


def dar_acceso_al_panel(vendedor_id, tenant_id, email, password,
                        es_plataforma=False):
    """Le da a una persona su propio acceso: correo, contraseña y permisos.

    Un acceso por persona y no uno por agencia. Una contraseña compartida no
    se le puede quitar a uno solo: el día que alguien se va, o se la cambias
    a todos o el que se fue sigue entrando. Y nunca se sabe quién movió qué.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE vendedores
                SET email = %s, password_hash = %s, es_plataforma = %s
                WHERE id = %s AND tenant_id = %s
                RETURNING nombre, email, es_dueno, es_plataforma
            """, (email, generate_password_hash(password), es_plataforma,
                  vendedor_id, tenant_id))
            fila = cur.fetchone()
        conn.commit()
    finally:
        _pool.putconn(conn)
    return fila


def poner_password_staff(vendedor_id, tenant_id, password):
    """Le da acceso al panel a esa persona del staff."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE vendedores SET password_hash = %s
                WHERE id = %s AND tenant_id = %s
            """, (generate_password_hash(password), vendedor_id, tenant_id))
        conn.commit()
    finally:
        _pool.putconn(conn)


def get_staff_por_email(email):
    """La persona del staff que entra con ese correo, si tiene acceso.

    Solo devuelve a quien tenga contraseña puesta: tener correo en la ficha
    no es tener acceso al panel. Y solo si está activa — dar de baja a
    alguien tiene que cerrarle las dos puertas, la de WhatsApp y la del
    panel, no una sola.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT * FROM vendedores
                WHERE lower(email) = lower(%s)
                  AND password_hash IS NOT NULL AND activo
            """, (email,))
            filas = _filas_a_dicts(cur)
            return filas[0] if filas else None
    finally:
        _pool.putconn(conn)


def recordar_conversacion(vendedor_id, tenant_id, pregunta, respuesta):
    """Lo último que se dijeron ese usuario y el bot. UNA sola memoria.

    Antes había dos: `extracciones.ultimo_bot` para el registro y
    `vendedores.ultima_consulta` para las consultas. Dos memorias paralelas
    de la misma conversación pueden contradecirse, y ya nos costó tres bugs
    que una pieza no supiera lo que otra sí. La literatura de seguimiento de
    diálogo pide exactamente lo contrario: un solo estado disponible para
    todos los componentes.

    Cuelga del usuario porque es de la CONVERSACIÓN, no de la venta: sigue
    existiendo cuando no hay ninguna venta pendiente, que es justo cuando
    falló —el "Cotizada" que llegó al enrutador sin contexto.

    Dos frases, no un historial. Alcanzan para sostener el hilo de un turno
    al siguiente; guardar más sería pagar tokens por conversación vieja.
    """
    # Lo que él dijo se recorta y lo que contestó el bot no. Un export de
    # conversación son miles de caracteres: sin el recorte se comería el
    # límite entero y la respuesta del bot —que es justo el contexto que hace
    # falta para leer el mensaje siguiente— quedaría fuera.
    pregunta = (pregunta or "")[:300]
    texto = f"Te dijo: {pregunta}\nTú contestaste: {respuesta}"
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE vendedores SET ultima_conversacion = %s
                WHERE id = %s AND tenant_id = %s
            """, (texto[:3000], vendedor_id, tenant_id))
        conn.commit()
    finally:
        _pool.putconn(conn)


def buscar_ventas(tenant_id, texto="", limite=5):
    """Las ventas que empatan con lo que el usuario dijo.

    Se busca como habla una persona —"la de Javier", "Cancún", "866803"— y
    no por folio, que nadie recuerda. Barre el nombre y el teléfono del
    cliente, el destino, el hotel, el proveedor y el número de reserva.

    Sin texto devuelve las últimas, que es lo que contesta "¿cuál fue mi
    última venta?".

    Las canceladas se incluyen: preguntar por una venta que se canceló es
    justo cuando hace falta verla.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            # Sin acentos de los dos lados: nadie escribe "Cancún" con
            # tilde desde el celular, y buscar su propia venta y que no
            # aparezca es peor que no tener búsqueda. Se hace con `translate`
            # y no con la extensión `unaccent` para no depender de que esté
            # instalada en la base de cada despliegue.
            sin_tildes = ("translate({c}, "
                          "'áéíóúüñÁÉÍÓÚÜÑ', 'aeiouunAEIOUUN')")
            limpio = (texto or "").strip()
            patron = f"%{limpio}%"
            cur.execute(f"""
                SELECT v.*, c.nombre AS cliente_nombre,
                       c.telefono AS cliente_telefono,
                       vd.nombre AS vendedor_nombre,
                       COALESCE((SELECT sum(p.monto) FROM pagos p
                                 WHERE p.venta_id = v.id), 0) AS abonado
                FROM ventas v
                JOIN clientes c ON c.id = v.cliente_id
                LEFT JOIN vendedores vd ON vd.id = v.vendedor_id
                WHERE v.tenant_id = %s
                  AND (%s = '' OR
                       {sin_tildes.format(c='c.nombre')} ILIKE {sin_tildes.format(c='%s')} OR
                       c.telefono ILIKE %s OR
                       {sin_tildes.format(c='v.destino')} ILIKE {sin_tildes.format(c='%s')} OR
                       {sin_tildes.format(c='v.hotel')} ILIKE {sin_tildes.format(c='%s')} OR
                       {sin_tildes.format(c='v.proveedor')} ILIKE {sin_tildes.format(c='%s')} OR
                       v.numero_reserva ILIKE %s OR
                       v.folio::text = %s)
                ORDER BY v.created_at DESC
                LIMIT %s
            """, (tenant_id, limpio, patron, patron, patron, patron, patron,
                  patron, limpio, limite))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def puede_editar(vendedor, venta):
    """Si ese usuario puede tocar esa venta.

    El dueño puede con todas; un usuario solo con las suyas. Ver todas y
    editar solo las propias es lo que pidió Edgar, y se corresponde con cómo
    trabaja una agencia: el equipo se consulta entre sí, pero la venta de
    cada quien es suya hasta que el dueño diga otra cosa.
    """
    if not vendedor:
        return False
    if vendedor.get("es_dueno"):
        return True
    return venta.get("vendedor_id") == vendedor.get("id")


def editar_venta(venta_id, tenant_id, cambios, vendedor_id=None):
    """Cambia campos de una venta ya registrada y deja rastro de cada uno.

    Devuelve la lista de cambios aplicados como (campo, antes, después), o
    None si la venta no existe. Los campos que no están en CAMPOS_EDITABLES
    se ignoran en silencio: son la identidad de la venta, no sus datos.
    """
    limpios = {k: v for k, v in (cambios or {}).items()
               if k in CAMPOS_EDITABLES}
    if not limpios:
        return []

    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM ventas WHERE id = %s AND tenant_id = %s",
                        (venta_id, tenant_id))
            filas = _filas_a_dicts(cur)
            if not filas:
                return None
            antes = filas[0]

            aplicados = []
            for campo, nuevo in limpios.items():
                viejo = antes.get(campo)
                if str(viejo) == str(nuevo):
                    continue
                cur.execute(
                    f"UPDATE ventas SET {campo} = %s, updated_at = now() "
                    "WHERE id = %s AND tenant_id = %s",
                    (nuevo, venta_id, tenant_id))
                cur.execute("""
                    INSERT INTO cambios_venta
                        (venta_id, tenant_id, vendedor_id, campo, antes, despues)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (venta_id, tenant_id, vendedor_id, campo,
                      None if viejo is None else str(viejo), str(nuevo)))
                aplicados.append((campo, viejo, nuevo))
        conn.commit()
        return aplicados
    finally:
        _pool.putconn(conn)


def editar_cliente(venta_id, tenant_id, nombre=None, telefono=None,
                   vendedor_id=None):
    """Cambia el cliente de una venta ya registrada.

    Hacía falta y no estaba: una venta que salió de un voucher sin nombre
    queda con el cliente "Sin nombre", y cuando Gisela quiso ponerle el suyo
    el bot solo pudo anotarlo en las notas —el basurero que este CRM existe
    para evitar— porque el cliente no vive en `ventas` sino en `clientes`.

    El cuidado está en que un cliente puede tener varias ventas. Si tiene
    una sola, se le cambia el nombre y ya. Si tiene varias, renombrarlo
    cambiaría también las otras, así que en vez de eso esta venta se apunta a
    otro cliente: el que ya tenga ese teléfono, o uno nuevo. Cambiarle el
    nombre al cliente de una venta no puede reescribir el histórico de las
    demás sin avisar.

    Devuelve la lista de cambios aplicados, igual que `editar_venta`.
    """
    nombre = (nombre or "").strip()
    telefono = (telefono or "").strip()
    if not nombre and not telefono:
        return []

    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT v.cliente_id, c.nombre, c.telefono
                FROM ventas v JOIN clientes c ON c.id = v.cliente_id
                WHERE v.id = %s AND v.tenant_id = %s
            """, (venta_id, tenant_id))
            fila = cur.fetchone()
            if not fila:
                return None
            cliente_id, antes_nombre, antes_tel = fila

            cur.execute("SELECT count(*) FROM ventas WHERE cliente_id = %s",
                        (cliente_id,))
            compartido = cur.fetchone()[0] > 1

            if compartido:
                nuevo_id = _upsert_cliente(cur, tenant_id,
                                           nombre or antes_nombre,
                                           telefono or antes_tel or "")
                cur.execute("UPDATE ventas SET cliente_id = %s, updated_at = now() "
                            "WHERE id = %s AND tenant_id = %s",
                            (nuevo_id, venta_id, tenant_id))
            else:
                if nombre:
                    cur.execute("UPDATE clientes SET nombre = %s, updated_at = NOW() "
                                "WHERE id = %s", (nombre, cliente_id))
                if telefono:
                    cur.execute("UPDATE clientes SET telefono = %s, updated_at = NOW() "
                                "WHERE id = %s", (telefono, cliente_id))

            aplicados = []
            for campo, viejo, nuevo in (("cliente_nombre", antes_nombre, nombre),
                                        ("cliente_telefono", antes_tel, telefono)):
                if not nuevo or str(viejo) == str(nuevo):
                    continue
                cur.execute("""
                    INSERT INTO cambios_venta
                        (venta_id, tenant_id, vendedor_id, campo, antes, despues)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (venta_id, tenant_id, vendedor_id, campo,
                      None if viejo is None else str(viejo), str(nuevo)))
                aplicados.append((campo, viejo, nuevo))
        conn.commit()
        return aplicados
    finally:
        _pool.putconn(conn)


def cancelar_venta(venta_id, tenant_id, vendedor_id=None, motivo=""):
    """Marca la venta como cancelada. NO la borra, y es a propósito.

    Una venta registrada es el papel donde vive una comisión. Borrarla desde
    un chat no tiene papelera: se va el monto, el cliente y el mes, y nadie
    se entera hasta que no cuadran los números. Cancelada sale de los totales,
    deja rastro y se revierte con un mensaje.
    """
    from crm.vocabulario import MOTIVOS_CANCELACION

    cambios = {"estatus": "cancelada"}
    if motivo in MOTIVOS_CANCELACION:
        cambios["motivo_cancelacion"] = motivo
    elif motivo:
        # Lo que no encaja en una opción se guarda igual, en su campo: es
        # mejor tener el matiz sin poder agruparlo que perderlo.
        cambios["detalle_cancelacion"] = motivo

    aplicados = editar_venta(venta_id, tenant_id, cambios,
                             vendedor_id=vendedor_id)
    if aplicados is None:
        return None

    # El motivo va al historial, NO a las notas. Estaba yendo a `notas`, y
    # además sobrescribiéndolas: la nota de una venta —"5,287 por persona, 8
    # pasajeros, incluye maleta de mano"— se perdió reemplazada por "la
    # usuaria pidió borrarla". Y al reactivar la venta ese texto se
    # quedaba, así que el bot lo veía cada vez y lo mencionaba: se lo dijo a
    # Gisela tres veces seguidas.
    #
    # Las notas son de la venta; por qué se canceló es de la cancelación.
    return aplicados


def historial_venta(venta_id, tenant_id, limite=20):
    """Quién cambió qué y cuándo, lo más reciente primero."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT c.campo, c.antes, c.despues, c.created_at,
                       v.nombre AS vendedor_nombre
                FROM cambios_venta c
                LEFT JOIN vendedores v ON v.id = c.vendedor_id
                WHERE c.venta_id = %s AND c.tenant_id = %s
                ORDER BY c.created_at DESC
                LIMIT %s
            """, (venta_id, tenant_id, limite))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def registrar_paso(traza_id, tenant_id, vendedor_id, tipo, detalle):
    """Un paso de la traza. Ver crm/traza.py."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO traza (traza_id, tenant_id, vendedor_id, tipo, detalle)
                VALUES (%s, %s, %s, %s, %s)
            """, (traza_id, tenant_id, vendedor_id, tipo,
                  json.dumps(detalle, default=str, ensure_ascii=False)))
        conn.commit()
    finally:
        _pool.putconn(conn)


def resumen_rejas(tenant_id=None, dias=30):
    """Cuántas veces cada reja preguntó y cuántas el usuario siguió igual.

    Es la pregunta que decide si una reja se queda: preguntar el precio
    cuida el dato, pero si el usuario insiste nueve de cada diez veces,
    entonces no está cuidando nada — está estorbando.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT detalle->>'cual' AS reja,
                       detalle->>'resultado' AS resultado,
                       count(*) AS veces
                FROM traza
                WHERE tipo = 'reja'
                  AND created_at > now() - make_interval(days => %s)
                  AND (%s::int IS NULL OR tenant_id = %s)
                GROUP BY 1, 2
                ORDER BY 1, 2
            """, (dias, tenant_id, tenant_id))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def leer_traza(traza_id=None, tenant_id=None):
    """Los pasos de un turno, en orden. Sin id, el último turno."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            if not traza_id:
                cur.execute("""
                    SELECT traza_id FROM traza
                    WHERE (%s::int IS NULL OR tenant_id = %s)
                    ORDER BY created_at DESC LIMIT 1
                """, (tenant_id, tenant_id))
                fila = cur.fetchone()
                if not fila:
                    return []
                traza_id = fila[0]
            cur.execute("""
                SELECT t.tipo, t.detalle, t.created_at, v.nombre
                FROM traza t
                LEFT JOIN vendedores v ON v.id = t.vendedor_id
                WHERE t.traza_id = %s
                ORDER BY t.created_at, t.id
            """, (traza_id,))
            pasos = _filas_a_dicts(cur)
            cur.execute("""
                SELECT operacion, modelo, entrada, salida, costo_usd
                FROM gasto_llm WHERE traza_id = %s ORDER BY created_at
            """, (traza_id,))
            return {"traza_id": traza_id, "pasos": pasos,
                    "gasto": _filas_a_dicts(cur)}
    finally:
        _pool.putconn(conn)


def registrar_gasto(tenant_id, vendedor_id, operacion, modelo, entrada,
                    salida, cache_lectura, costo_usd, referencia=None,
                    traza_id=None, prompt_hash=None):
    """Anota lo que costó una llamada al modelo. Ver crm/gasto.py."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO gasto_llm (tenant_id, vendedor_id, operacion,
                    modelo, entrada, salida, cache_lectura, costo_usd,
                    referencia, traza_id, prompt_hash)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (tenant_id, vendedor_id, operacion, modelo, entrada, salida,
                  cache_lectura, costo_usd, referencia, traza_id, prompt_hash))
        conn.commit()
    finally:
        _pool.putconn(conn)


def resumen_gasto(tenant_id=None, dias=30):
    """Cuánto se gastó, partido por día y por operación.

    Es la consulta que contesta las preguntas que importan: cuánto cuesta
    una franquicia al mes, qué parte se va en leer material y qué parte en
    conversar, y si un cambio de prompt movió la aguja.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT date_trunc('day', created_at)::date AS dia,
                       operacion, modelo, prompt_hash,
                       count(*) AS llamadas,
                       sum(entrada) AS entrada,
                       sum(salida) AS salida,
                       sum(costo_usd) AS costo
                FROM gasto_llm
                WHERE created_at > now() - make_interval(days => %s)
                  AND (%s::int IS NULL OR tenant_id = %s)
                GROUP BY 1, 2, 3, 4
                ORDER BY 1 DESC, 8 DESC
            """, (dias, tenant_id, tenant_id))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def marcar_limite_preguntado(extraccion_id, tenant_id):
    """Ya se preguntó hasta cuándo hay que liquidar. No se insiste."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE extracciones SET limite_preguntado = TRUE
                WHERE id = %s AND tenant_id = %s
            """, (extraccion_id, tenant_id))
        conn.commit()
    finally:
        _pool.putconn(conn)


def marcar_precio_preguntado(extraccion_id, tenant_id):
    """Deja constancia de que ya se le preguntó el precio, para no insistir.

    Preguntar una vez es cuidar el dato; preguntar dos es estorbar.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE extracciones SET precio_preguntado = TRUE
                WHERE id = %s AND tenant_id = %s
            """, (extraccion_id, tenant_id))
        conn.commit()
    finally:
        _pool.putconn(conn)


# ── Lo que el panel le enseña al dueño ──────────────────────────────────
#
# Tres consultas y no un ORM: son agregados de lectura que se calculan en la
# base, que es donde están los datos. Traerse mil ventas a Python para
# sumarlas sería pagar por mover bytes.


def listar_clientes(tenant_id, limite=200):
    """Los clientes de la franquicia, con lo que llevan comprado.

    Ordenados por su último viaje y no alfabéticamente: a quien acaba de
    viajar es a quien se le da seguimiento, y el que compró una vez hace dos
    años no tiene por qué estar hasta arriba.

    Las canceladas no cuentan en `vendido`; sí en `viajes`, porque saber que
    a alguien se le cayó una es información y borrarla sería mentir.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT c.id, c.nombre, c.telefono, c.email,
                       count(v.id) AS viajes,
                       count(v.id) FILTER (WHERE v.estatus = 'vendida') AS vendidos,
                       COALESCE(sum(v.precio_venta)
                                FILTER (WHERE v.estatus = 'vendida'), 0) AS vendido,
                       max(v.created_at) AS ultimo
                FROM clientes c
                LEFT JOIN ventas v ON v.cliente_id = c.id
                WHERE c.tenant_id = %s
                GROUP BY c.id, c.nombre, c.telefono, c.email
                ORDER BY max(v.created_at) DESC NULLS LAST, c.nombre
                LIMIT %s
            """, (tenant_id, limite))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def resumen_comisiones(tenant_id, meses=12):
    """Lo ganado por mes y por persona del staff.

    Solo cuenta lo vendido. Una cotización no es una comisión —todavía no
    existe— y una cancelada dejó de serlo; meterlas en el total daría un
    número que se siente bien y no se puede cobrar.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT to_char(date_trunc('month', COALESCE(v.fecha_cierre, v.created_at::date)), 'YYYY-MM') AS mes,
                       COALESCE(s.nombre, 'Sin asignar') AS staff,
                       count(*) AS viajes,
                       COALESCE(sum(v.precio_venta), 0) AS vendido,
                       COALESCE(sum(v.comision), 0) AS comision
                FROM ventas v
                LEFT JOIN vendedores s ON s.id = v.vendedor_id
                WHERE v.tenant_id = %s
                  AND v.estatus = 'vendida'
                  AND COALESCE(v.fecha_cierre, v.created_at::date)
                      >= (date_trunc('month', NOW()) - (%s || ' months')::interval)::date
                GROUP BY 1, 2
                ORDER BY 1 DESC, comision DESC
            """, (tenant_id, meses))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def reporte_conversion(tenant_id):
    """Cuántas se cotizaron, cuántas se cerraron y por qué se cayeron.

    Es la pregunta que un dueño de agencia hace y que hoy no puede contestar
    con nada. El motivo sale de `motivo_cancelacion`, que existe justamente
    para esto: en prosa libre cada quien lo escribe distinto y no hay nada
    que agrupar.

    Lo cancelado por error de captura NO cuenta en ninguna de las tres
    cuentas. Un duplicado no es un cliente que se perdió: nunca fue una
    oportunidad, y meterlo en la división hace que los dedazos se vean como
    ventas caídas. Con diez registros de los cuales uno es duplicado, la
    conversión real es 9 de 9 y no 9 de 10.

    Se devuelven aparte en `errores_captura` para que se puedan ver: saber
    cuántas veces se captura mal es información de operación, solo que no es
    información de ventas.
    """
    from crm.vocabulario import MOTIVO_ERROR_CAPTURA

    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT estatus, count(*) AS n,
                       COALESCE(sum(precio_venta), 0) AS monto
                FROM ventas
                WHERE tenant_id = %s AND motivo_cancelacion <> %s
                GROUP BY estatus
            """, (tenant_id, MOTIVO_ERROR_CAPTURA))
            por_estatus = _filas_a_dicts(cur)

            cur.execute("""
                SELECT COALESCE(NULLIF(motivo_cancelacion, ''), 'Sin motivo') AS motivo,
                       count(*) AS n
                FROM ventas
                WHERE tenant_id = %s AND estatus = 'cancelada'
                  AND motivo_cancelacion <> %s
                GROUP BY 1 ORDER BY n DESC
            """, (tenant_id, MOTIVO_ERROR_CAPTURA))
            motivos = _filas_a_dicts(cur)

            cur.execute("""
                SELECT count(*) FROM ventas
                WHERE tenant_id = %s AND motivo_cancelacion = %s
            """, (tenant_id, MOTIVO_ERROR_CAPTURA))
            errores_captura = cur.fetchone()[0]

            cur.execute("""
                SELECT to_char(date_trunc('month', COALESCE(fecha_cierre, created_at::date)), 'YYYY-MM') AS mes,
                       count(*) FILTER (WHERE estatus = 'vendida') AS vendidas,
                       count(*) FILTER (WHERE estatus = 'cotizada') AS cotizadas,
                       count(*) FILTER (WHERE estatus = 'cancelada') AS canceladas
                FROM ventas
                WHERE tenant_id = %s AND motivo_cancelacion <> %s
                GROUP BY 1 ORDER BY 1 DESC LIMIT 12
            """, (tenant_id, MOTIVO_ERROR_CAPTURA))
            por_mes = _filas_a_dicts(cur)

    finally:
        _pool.putconn(conn)
    return {"por_estatus": por_estatus, "motivos": motivos, "por_mes": por_mes,
            "errores_captura": errores_captura}


# ── Abonos y saldo ──────────────────────────────────────────────────────


def registrar_pago(venta_id, tenant_id, monto, fecha=None, nota="",
                   registrado_por=None):
    """Anota un abono del cliente. Devuelve el saldo después del pago.

    Devolver el saldo y no solo "ok" es lo que le permite al bot contestar
    "listo, le faltan 18,000" en la misma frase, sin una segunda consulta.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM ventas WHERE id = %s AND tenant_id = %s",
                        (venta_id, tenant_id))
            if not cur.fetchone():
                return None
            cur.execute("""
                INSERT INTO pagos (tenant_id, venta_id, monto, fecha, nota,
                                   registrado_por)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (tenant_id, venta_id, monto, fecha or _hoy_mx(), nota or "",
                  registrado_por))
        conn.commit()
    finally:
        _pool.putconn(conn)
    return saldo_de_venta(venta_id, tenant_id)


def saldo_de_venta(venta_id, tenant_id):
    """Cuánto lleva pagado el cliente y cuánto le falta."""
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT v.precio_venta,
                       COALESCE((SELECT sum(p.monto) FROM pagos p
                                 WHERE p.venta_id = v.id), 0) AS abonado,
                       v.fecha_limite_pago
                FROM ventas v WHERE v.id = %s AND v.tenant_id = %s
            """, (venta_id, tenant_id))
            fila = cur.fetchone()
    finally:
        _pool.putconn(conn)
    if not fila:
        return None
    precio, abonado, limite = fila
    # Sin precio no hay saldo que calcular. Devolver 0 diría "ya está
    # pagado", que es lo contrario de lo que pasa: no se sabe.
    restante = None if precio is None else float(precio) - float(abonado)
    return {"precio": None if precio is None else float(precio),
            "abonado": float(abonado),
            "restante": restante,
            "fecha_limite_pago": limite.isoformat() if limite else None}


def pagos_de_venta(venta_id, tenant_id):
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT p.id, p.monto, p.fecha, p.nota,
                       COALESCE(s.nombre, '') AS registrado_por
                FROM pagos p
                LEFT JOIN vendedores s ON s.id = p.registrado_por
                WHERE p.venta_id = %s AND p.tenant_id = %s
                ORDER BY p.fecha, p.id
            """, (venta_id, tenant_id))
            return _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)


def proximos(tenant_id, dias=30):
    """Lo que hay que atender esta semana: pagos que vencen y viajes que salen.

    Es la razón para abrir el panel un martes. "Vendiste 24 mil en
    septiembre" se mira una vez al mes; "a dos les falta dinero y vencen el
    viernes" se mira todos los días.

    Solo cuenta lo vendido: una cotización no tiene nada que vencer, y una
    cancelada ya no sale.
    """
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            # Por liquidar: tiene fecha límite dentro de la ventana y
            # todavía debe algo. El saldo se calcula aquí y no se guarda.
            cur.execute("""
                SELECT v.id, v.folio, c.nombre AS cliente_nombre, v.destino,
                       v.precio_venta, v.moneda, v.fecha_limite_pago,
                       COALESCE((SELECT sum(p.monto) FROM pagos p
                                 WHERE p.venta_id = v.id), 0) AS abonado
                FROM ventas v
                JOIN clientes c ON c.id = v.cliente_id
                WHERE v.tenant_id = %s AND v.estatus = 'vendida'
                  AND v.fecha_limite_pago IS NOT NULL
                  AND v.fecha_limite_pago <= (CURRENT_DATE + %s)
                  AND COALESCE((SELECT sum(p.monto) FROM pagos p
                                WHERE p.venta_id = v.id), 0)
                      < COALESCE(v.precio_venta, 0)
                ORDER BY v.fecha_limite_pago
            """, (tenant_id, dias))
            por_liquidar = _filas_a_dicts(cur)

            # Por salir: vendido que todavía no viaja. Hasta que viaje, la
            # comisión no está ganada de verdad — se puede caer.
            cur.execute("""
                SELECT v.id, v.folio, c.nombre AS cliente_nombre, v.destino,
                       v.fecha_ida, v.precio_venta, v.comision, v.moneda
                FROM ventas v
                JOIN clientes c ON c.id = v.cliente_id
                WHERE v.tenant_id = %s AND v.estatus = 'vendida'
                  AND v.fecha_ida IS NOT NULL AND v.fecha_ida >= CURRENT_DATE
                ORDER BY v.fecha_ida
            """, (tenant_id,))
            por_salir = _filas_a_dicts(cur)
    finally:
        _pool.putconn(conn)
    return {"por_liquidar": por_liquidar, "por_salir": por_salir}
