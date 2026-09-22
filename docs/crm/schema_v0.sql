-- ─────────────────────────────────────────────────────────────────────────
-- Voyage CRM — esquema v0 (BORRADOR para revisión de Edgar)
-- 2026-09-22
-- ─────────────────────────────────────────────────────────────────────────
--
-- Esto es una propuesta, no código final. Está armado a partir de lo que el
-- repo ya sabe del negocio: los campos que el bot de WhatsApp recoge hoy
-- (chat.py, bloque ###QUOTE_REQUEST###) y la tabla `tenants` que ya existe
-- en db.py. Todo lo que tuve que inventar está marcado con -- INVENTADO.
--
-- La forma de revisarlo es leer los comentarios y decir qué está mal. No
-- hace falta que propongas nada: corregir es más fácil que inventar.
--
-- Las tablas que YA EXISTEN en producción (tenants, conversations,
-- error_log, price_history) no se tocan aquí.


-- ═══════════════════════════════════════════════════════════════════════
-- VENDEDORES
-- ═══════════════════════════════════════════════════════════════════════
-- Hoy `tenants` mezcla dos cosas: la agencia y la cuenta que entra al panel.
-- Para el CRM eso ya no alcanza, porque una venta se le atribuye a una
-- persona, no a la agencia. Si la franquicia tiene tres vendedores, cada uno
-- necesita identidad propia — sobre todo porque el flujo de WhatsApp depende
-- de reconocer desde qué número llega el export.
--
-- DECISIÓN 2026-09-22: en las franquicias que conocemos la dueña vende, y la
-- primera del piloto es así. La tabla se queda, pero APAGADA: al dar de alta
-- una franquicia se crea sola una fila de vendedor con los datos de la dueña,
-- y no hay pantalla para administrarlos hasta que exista una franquicia con
-- dos. Se queda —en vez de guardar el vendedor dentro de `tenants`— porque el
-- día que haya un segundo vendedor habría que adivinar quién vendió cada
-- venta anterior, y eso no se puede reconstruir.

CREATE TABLE vendedores (
    id              SERIAL PRIMARY KEY,
    tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
    nombre          TEXT NOT NULL,
    email           TEXT,
    -- El WhatsApp personal desde el que manda los exports. Es la llave que
    -- permite saber de quién es la venta sin que tenga que identificarse.
    whatsapp        TEXT,
    activo          BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, whatsapp)
);


-- ═══════════════════════════════════════════════════════════════════════
-- CLIENTES
-- ═══════════════════════════════════════════════════════════════════════
-- El viajero. Se identifica por teléfono porque es lo único que siempre
-- existe en una conversación de WhatsApp — el correo muchas veces no.

CREATE TABLE clientes (
    id              SERIAL PRIMARY KEY,
    tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
    nombre          TEXT NOT NULL,
    telefono        TEXT,
    email           TEXT,
    notas           TEXT DEFAULT '',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- Un cliente pertenece a una agencia, no al sistema. Dos franquicias
    -- pueden tener al mismo señor como cliente y son registros distintos.
    UNIQUE (tenant_id, telefono)
);


-- ═══════════════════════════════════════════════════════════════════════
-- VENTAS
-- ═══════════════════════════════════════════════════════════════════════
-- La tabla central. Los campos del viaje son exactamente los que el bot ya
-- recoge hoy, para que la extracción desde un export de WhatsApp caiga
-- directo aquí sin traducción.

CREATE TABLE ventas (
    id                  SERIAL PRIMARY KEY,
    tenant_id           INTEGER NOT NULL REFERENCES tenants(id),
    vendedor_id         INTEGER REFERENCES vendedores(id),
    cliente_id          INTEGER NOT NULL REFERENCES clientes(id),

    -- ── El viaje (espejo del ###QUOTE_REQUEST### de chat.py) ──
    destino             TEXT NOT NULL,
    fecha_ida           DATE,
    fecha_vuelta        DATE,
    adultos             INTEGER NOT NULL DEFAULT 0,
    ninos               INTEGER NOT NULL DEFAULT 0,
    edades_ninos        INTEGER[] DEFAULT '{}',
    categoria_hotel     TEXT DEFAULT '',
    hotel               TEXT DEFAULT '',
    tipo                TEXT DEFAULT '',   -- todo incluido / solo hotel / hotel + vuelo
    ciudad_salida       TEXT DEFAULT '',

    -- ── El dinero ──
    -- CONFIRMADO 2026-09-22: sí se registran los tres números.
    --   precio_venta → lo que pagó el cliente
    --   costo        → lo que costó el viaje con el proveedor
    --   comision     → lo que se queda la agencia
    -- `comision` es columna propia y no `precio_venta - costo` a propósito:
    -- los mayoristas la reportan como número aparte (el agente de HotelDO ya
    -- extrae `agency_commission_mxn`), así que no siempre coincide con la
    -- resta. Calcularla borraría ese dato.
    -- No cuelga de ningún vendedor: es el desglose del dinero de la venta.
    precio_venta        NUMERIC(12,2),
    costo               NUMERIC(12,2),
    comision            NUMERIC(12,2),
    moneda              TEXT NOT NULL DEFAULT 'MXN',
    -- INVENTADO: el proveedor con el que se compró (TravelInn, HotelDO,
    -- Xiinbal, Barceló, directo con el hotel...). Texto libre por ahora.
    proveedor           TEXT DEFAULT '',

    -- ── Estado ──
    -- CONFIRMADO 2026-09-22 por Edgar: este catálogo queda como está.
    estatus             TEXT NOT NULL DEFAULT 'cotizada',
        -- cotizada  → se le pasó precio al cliente, no ha pagado
        -- vendida   → el cliente ya apartó o pagó
        -- viajando  → ya salió de viaje
        -- cerrada   → viaje terminado
        -- cancelada → se cayó
    fecha_cierre        DATE,

    notas               TEXT DEFAULT '',
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_ventas_tenant     ON ventas(tenant_id);
CREATE INDEX idx_ventas_vendedor   ON ventas(vendedor_id);
CREATE INDEX idx_ventas_cliente    ON ventas(cliente_id);
CREATE INDEX idx_ventas_fecha_ida  ON ventas(fecha_ida);


-- ═══════════════════════════════════════════════════════════════════════
-- DOCUMENTOS
-- ═══════════════════════════════════════════════════════════════════════
-- Vouchers, itinerarios, pases de abordar, comprobantes de pago. Lo que el
-- vendedor le reenvía al cliente cuando lo pide. Se guarda la URL, no el
-- archivo.
--
-- DECISIÓN 2026-09-22: se eliminó la tabla `itinerarios`. Los itinerarios son
-- PDFs, y el caso de uso real es "el cliente pide su itinerario y el vendedor
-- se lo manda" — para eso basta encontrar el archivo, no saber a qué hora sale
-- el vuelo. Extraer su contenido sería construir un pipeline entero para una
-- pregunta que nadie ha hecho. La búsqueda va por la venta: cliente, destino y
-- fechas. Si algún día se quiere que el bot conteste "¿a qué hora sale mi
-- vuelo?", se le agrega extracción encima sin mover nada de esto.

CREATE TABLE documentos (
    id              SERIAL PRIMARY KEY,
    venta_id        INTEGER NOT NULL REFERENCES ventas(id) ON DELETE CASCADE,
    tipo            TEXT NOT NULL DEFAULT 'otro',
        -- itinerario / voucher / comprobante_pago / pase_abordar / otro
    nombre_archivo  TEXT NOT NULL,
    url             TEXT NOT NULL,
    subido_por      INTEGER REFERENCES vendedores(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_documentos_venta ON documentos(venta_id);


-- ═══════════════════════════════════════════════════════════════════════
-- EXTRACCIONES
-- ═══════════════════════════════════════════════════════════════════════
-- Esta tabla hace dos trabajos a la vez, y es la razón por la que no tienes
-- que sentarte a etiquetar nada.
--
-- Trabajo 1, operativo: guarda lo que la IA sacó de un export de WhatsApp
-- mientras el vendedor lo confirma o lo corrige. Nada llega a `ventas` sin
-- pasar por aquí.
--
-- Trabajo 2, el que importa a mediano plazo: al guardar juntos el texto
-- original, lo que la IA propuso y lo que el vendedor dejó, cada corrección
-- se convierte en un caso de prueba con su respuesta correcta anotada por un
-- humano. En un mes de uso real tienes el dataset de evaluación construido
-- sin que nadie haya hecho trabajo extra.

CREATE TABLE extracciones (
    id              SERIAL PRIMARY KEY,
    tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
    vendedor_id     INTEGER REFERENCES vendedores(id),

    -- El texto tal como llegó. Es dato personal del cliente: ver la nota de
    -- retención al final del archivo.
    texto_original  TEXT NOT NULL,
    -- De dónde salió ese texto: 'export' (el vendedor reenvió el .txt de la
    -- conversación), 'audio' (mandó una nota de voz dictando la venta, útil
    -- cuando vendió por teléfono) o 'manual'. Se guarda porque a la hora de
    -- medir calidad importa distinguir si la IA falla con audios o con
    -- exports: son problemas distintos y se arreglan distinto.
    origen          TEXT NOT NULL DEFAULT 'export',

    -- Lo que el modelo propuso, sin tocar.
    propuesta       JSONB NOT NULL,
    modelo          TEXT NOT NULL DEFAULT '',   -- qué modelo la produjo

    -- Lo que quedó tras la corrección del vendedor. NULL mientras no confirma.
    confirmado      JSONB,
    -- TRUE si el vendedor no le movió nada. Esta columna sola ya es la
    -- métrica de calidad: el porcentaje de extracciones aceptadas sin editar.
    sin_cambios     BOOLEAN,

    estatus         TEXT NOT NULL DEFAULT 'pendiente',
        -- pendiente / confirmada / descartada
    venta_id        INTEGER REFERENCES ventas(id),   -- la venta que generó

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    confirmada_at   TIMESTAMPTZ
);

CREATE INDEX idx_extracciones_tenant  ON extracciones(tenant_id);
CREATE INDEX idx_extracciones_estatus ON extracciones(estatus);


-- ═══════════════════════════════════════════════════════════════════════
-- LO QUE DEJÉ FUERA A PROPÓSITO
-- ═══════════════════════════════════════════════════════════════════════
--
-- 1. PAGOS Y ANTICIPOS. En agencias mexicanas es normal que el cliente
--    aparte con un anticipo y liquide semanas después. Si ustedes manejan
--    eso, `ventas` se queda corta y hace falta una tabla `pagos`. No la
--    metí porque no sé si lo registran.
--
-- 2. REPARTO DE LA COMISIÓN ENTRE PERSONAS. La comisión de la venta ya se
--    guarda, pero no cómo se reparte si algún día hay varios vendedores
--    cobrando porcentaje. Eso se decide cuando exista el caso.
--
-- 3. PERMISOS ENTRE VENDEDORES. Asumí que cualquiera de la agencia ve todas
--    las ventas de la agencia. Si un vendedor no debe ver las de otro, eso
--    cambia las consultas de todo el panel y conviene decidirlo ahora.
--
-- (La retención de conversaciones ya quedó decidida — ver la sección
--  siguiente.)


-- ═══════════════════════════════════════════════════════════════════════
-- RETENCIÓN DE DATOS PERSONALES
-- ═══════════════════════════════════════════════════════════════════════
-- Decidido el 2026-09-22. `extracciones.texto_original` guarda conversaciones
-- completas de clientes finales: nombres, teléfonos, a veces datos de viaje.
-- Eso es dato personal bajo la LFPDPPP y no puede quedarse ahí para siempre.
--
-- La regla tiene dos plazos y una sutileza.
--
-- A los 30 días se BORRA por completo el texto de las extracciones que el
--   vendedor descartó y nunca se volvieron venta. No sirven para operar ni
--   para medir.
--
-- A los 90 días, las extracciones confirmadas NO se borran: se ANONIMIZA el
--   texto, sustituyendo teléfonos, correos y nombres propios por marcadores.
--   Noventa días alcanzan para aclarar cualquier disputa sobre por qué una
--   venta quedó registrada de cierta forma. Después de eso la fila deja de
--   ser dato personal identificable, pero sigue sirviendo como caso de
--   evaluación — que es justo lo que no se quiere perder.
--
-- El aviso de privacidad tiene que decir esto en palabras de cliente.
--
-- Mecanismo: un endpoint protegido en Flask y GitHub Actions llamándolo una
-- vez al día. No se revive un servicio en Railway para esto.
