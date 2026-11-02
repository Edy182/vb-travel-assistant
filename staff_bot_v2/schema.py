# -*- coding: utf-8 -*-
"""Database schema for staff bot v2 (document 19).

`migrate(conn)` creates whatever is missing and does not touch what already
exists: same pattern as `db.py::init_db` (CREATE TABLE / ADD COLUMN IF NOT
EXISTS), with the same PostgreSQL lock so several processes starting at once
don't step on each other (`db.py` already had that real bug: "Worker failed
to boot" with gunicorn).

Does not create `tenants` or `vendedores` (the old bot's salespeople table):
document 19 says those two only get columns added, because they are franchise
identity and billing, out of the bot's scope (`db.py::init_db` already
creates them). This is the only connection staff_bot_v2 still has to `db.py`
(2026-09-28, "I don't care about the old bot"): it is not compatibility with
the old bot, it is that this table is shared and `db.py` already creates it.
`migrate(conn)` receives its own `psycopg` v3 connection, not one from
`db.py`'s pool (see `staff_bot_v2/dev.py`).

`payments` does not expose its balance as a column: it is computed (document
19, decision 6). `sensitive` in `documents` is a generated column, not one
the code writes (document 09).
"""

READER_ROLE = "staff_bot_reader"  # the role the query subgraph reads with (document 07, decision 3)
MIGRATION_LOCK = 911_002  # different from the 911_001 that db.py already uses, so they don't collide


def migrate(conn) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))

        # Extensions: confirmed available on Railway (document 19, section
        # "Verified on the web"). CREATE EXTENSION requires a privilege; if the
        # database user does not have it, this is the first thing to fail, and
        # it should fail here, not halfway through creating `suppliers`.
        cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        cur.execute("CREATE EXTENSION IF NOT EXISTS unaccent")

        # tenants: only columns get added (document 19, scope). `vendedores`
        # (salespeople) is not touched: the document does not add any to it.
        for column, sql_type in [
            ("zona_horaria", "TEXT NOT NULL DEFAULT 'America/Mexico_City'"),
            ("presupuesto_diario_usd", "NUMERIC(8,2)"),
            ("presupuesto_mensual_usd", "NUMERIC(8,2)"),
            ("dias_seguimiento_cotizacion", "INTEGER NOT NULL DEFAULT 3"),
        ]:
            cur.execute(f"ALTER TABLE tenants ADD COLUMN IF NOT EXISTS {column} {sql_type}")

        _create_directory(cur)
        _create_core(cur)
        _create_conversation_and_control(cur)
        _create_spend(cur)
        _create_reader_role(cur)
        _add_person_numbers(cur)
        _add_tenant_references(cur)
        _add_person_permissions(cur)
        _add_login_failures(cur)


def _create_directory(cur) -> None:
    # Suppliers and contacts: soft delete (`deleted_at`), not DELETE, because
    # an already-registered operation keeps the supplier's name even after it
    # gets deleted later (document 12).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS suppliers (
            id                  SERIAL PRIMARY KEY,
            tenant_id           INTEGER NOT NULL REFERENCES tenants(id),
            name                TEXT NOT NULL,
            normalized_name     TEXT NOT NULL,
            version             INTEGER NOT NULL DEFAULT 1,
            deleted_at          TIMESTAMPTZ,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_suppliers_active_name
        ON suppliers (tenant_id, normalized_name) WHERE deleted_at IS NULL
    """)
    # Trigram index for "find_similar" (document 12, decision 2): pg_trgm
    # allows searching by similarity, not just exact match.
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_suppliers_trgm
        ON suppliers USING GIN (normalized_name gin_trgm_ops)
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS supplier_contacts (
            id              SERIAL PRIMARY KEY,
            tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
            supplier_id     INTEGER NOT NULL REFERENCES suppliers(id),
            name            TEXT NOT NULL,
            phone_e164      TEXT,
            email           TEXT,
            deleted_at      TIMESTAMPTZ,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT supplier_contacts_contact_method
                CHECK (phone_e164 IS NOT NULL OR email IS NOT NULL)
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_supplier_contacts_active_phone
        ON supplier_contacts (supplier_id, phone_e164)
        WHERE deleted_at IS NULL AND phone_e164 IS NOT NULL
    """)
    # The franchise's portal links (panel_links.py): the supplier portals the team opens, as buttons in the panel. Not a reader table: the bot does not read them.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS portal_links (
            id          SERIAL PRIMARY KEY,
            tenant_id   INTEGER NOT NULL REFERENCES tenants(id),
            name        TEXT NOT NULL,
            url         TEXT NOT NULL,
            position    INTEGER NOT NULL DEFAULT 0,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_portal_links_name ON portal_links (tenant_id, lower(name))")
    # The searches a person asks the bot to run in their own signed-in portal (portal_quotes.py, document 55). Not a reader table: the model never sees it.
    # `token_hash` is the SHA-256 of a single-use secret that only lets the person's browser post the result of THIS job.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS portal_quote_jobs (
            id           SERIAL PRIMARY KEY,
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id  INTEGER NOT NULL REFERENCES vendedores(id),
            portal       TEXT NOT NULL,
            request      JSONB NOT NULL,
            token_hash   TEXT NOT NULL,
            status       TEXT NOT NULL DEFAULT 'link_sent' CHECK (status IN ('link_sent', 'received', 'failed', 'expired')),
            result       JSONB,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at   TIMESTAMPTZ NOT NULL,
            received_at  TIMESTAMPTZ
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_portal_quote_jobs_person ON portal_quote_jobs (tenant_id, vendedor_id, status)")
    # The person's signed-in portal session, ENCRYPTED (portal_session.py): one per person and portal, three days. The blob is a Fernet token; nothing else of it is kept.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS portal_sessions (
            id           SERIAL PRIMARY KEY,
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id  INTEGER NOT NULL REFERENCES vendedores(id),
            portal_host  TEXT NOT NULL,
            blob         TEXT NOT NULL,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at   TIMESTAMPTZ NOT NULL,
            UNIQUE (tenant_id, vendedor_id, portal_host)
        )
    """)
    # A code a portal e-mails to the owner when it sees a login from a new place (Travel Inn), asked from the person on WhatsApp and typed by the server's browser (portal_verification.py). Short-lived; the code is
    # deleted from the row by the same module once it has been used or has expired.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS portal_verifications (
            id           SERIAL PRIMARY KEY,
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id  INTEGER NOT NULL REFERENCES vendedores(id),
            portal       TEXT NOT NULL,
            code         TEXT,
            status       TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'received', 'expired')),
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at   TIMESTAMPTZ NOT NULL
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_portal_verifications_person ON portal_verifications (tenant_id, vendedor_id, status)")


def _create_core(cur) -> None:
    cur.execute("""
        CREATE TABLE IF NOT EXISTS clients (
            id              SERIAL PRIMARY KEY,
            tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
            name            TEXT NOT NULL,
            phone_e164      TEXT,
            email           TEXT,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_clients_phone
        ON clients (tenant_id, phone_e164) WHERE phone_e164 IS NOT NULL
    """)

    # operations: a quote and a sale are THE SAME record (document 02); `type`
    # and `status` kept separate instead of the free-text `estatus` that the
    # old bot mixed together (document 19, decision revisited 2).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS operations (
            id                  SERIAL PRIMARY KEY,
            tenant_id           INTEGER NOT NULL REFERENCES tenants(id),
            folio_number        INTEGER,
            type                TEXT NOT NULL CHECK (type IN ('quote', 'sale')),
            status              TEXT NOT NULL DEFAULT 'active'
                                    CHECK (status IN ('active', 'cancelled', 'lost')),
            client_id           INTEGER NOT NULL REFERENCES clients(id),
            vendedor_id         INTEGER REFERENCES vendedores(id),
            destination         TEXT NOT NULL DEFAULT '',
            departure_city      TEXT DEFAULT '',
            hotel               TEXT DEFAULT '',
            hotel_category      TEXT DEFAULT '',
            quote_date          DATE,
            sale_date           DATE,  -- BOOKING date; drives the reports (document 19)
            departure_date      DATE,
            return_date         DATE,
            payment_due_date    DATE,
            adults              INTEGER NOT NULL DEFAULT 0,
            children            INTEGER NOT NULL DEFAULT 0,
            children_ages       INTEGER[] NOT NULL DEFAULT '{}',
            quoted_price        NUMERIC(12,2),
            sale_price          NUMERIC(12,2),
            cost                NUMERIC(12,2),
            commission          NUMERIC(12,2),
            currency            TEXT NOT NULL DEFAULT 'MXN',
            supplier_id         INTEGER REFERENCES suppliers(id),
            contact_id          INTEGER REFERENCES supplier_contacts(id),
            supplier_name       TEXT DEFAULT '',  -- copy taken at the time of registration
            contact_name        TEXT DEFAULT '',  -- (document 12: survives if the supplier gets deleted)
            booking_number      TEXT DEFAULT '',
            notes               TEXT DEFAULT '',
            closure_reason      TEXT CHECK (closure_reason IN (
                'Desistió', 'Sin respuesta', 'Sin disponibilidad', 'Falta de pago',
                'Mejor precio afuera', 'Pospuesto', 'Error de captura', 'Compró por su cuenta', 'Otro'
            )),
            closure_detail      TEXT DEFAULT '',
            version             INTEGER NOT NULL DEFAULT 1,
            created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

            -- A sale requires commission, supplier and a due date; a quote does
            -- not (document 02, rule REG-02). Possible because only confirmed
            -- records land here: an incomplete draft lives in `drafts`, not here.
            -- (This is the first definition; `migrate` replaces it below with the
            -- one that excuses a sale registered as already settled.)
            CONSTRAINT operations_sale_required_fields CHECK (
                type = 'quote'
                OR (commission IS NOT NULL AND supplier_id IS NOT NULL AND payment_due_date IS NOT NULL)
            ),
            CONSTRAINT operations_return_not_before_departure CHECK (
                return_date IS NULL OR departure_date IS NULL OR return_date >= departure_date
            ),
            -- "lost" only for a quote, "cancelled" only for a sale.
            CONSTRAINT operations_status_matches_type CHECK (
                (status <> 'lost' OR type = 'quote')
                AND (status <> 'cancelled' OR type = 'sale')
            )
        )
    """)
    # 2026-10-05 (Edgar): a sale of a trip that already happened and is already paid, registered as such, may lack commission, supplier and due date (the person does not remember them). It is MARKED, so the table still
    # requires all three of every other sale (this closes the hole of the first relaxation of this day, which let any sale lack the due date). Existing rows that lack one of them are marked (they could only be paid sales).
    cur.execute("ALTER TABLE operations ADD COLUMN IF NOT EXISTS settled_on_registration BOOLEAN NOT NULL DEFAULT FALSE")
    cur.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'operations_sale_required_fields' AND conrelid = 'operations'::regclass
                       AND pg_get_constraintdef(oid) NOT LIKE '%settled_on_registration%') THEN
                ALTER TABLE operations DROP CONSTRAINT operations_sale_required_fields;
                UPDATE operations SET settled_on_registration = TRUE WHERE type = 'sale' AND (commission IS NULL OR supplier_id IS NULL OR payment_due_date IS NULL);
                ALTER TABLE operations ADD CONSTRAINT operations_sale_required_fields CHECK (
                    type = 'quote' OR settled_on_registration OR (commission IS NOT NULL AND supplier_id IS NOT NULL AND payment_due_date IS NOT NULL));
            END IF;
        END $$
    """)
    # 2026-10-06 (Edgar): a new closure reason, «Compró por su cuenta». A database created before has the list without it: the constraint is replaced once (the definition tells whether it already has it).
    cur.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'operations_closure_reason_check' AND conrelid = 'operations'::regclass
                       AND pg_get_constraintdef(oid) NOT LIKE '%Compró por su cuenta%') THEN
                ALTER TABLE operations DROP CONSTRAINT operations_closure_reason_check;
                ALTER TABLE operations ADD CONSTRAINT operations_closure_reason_check CHECK (closure_reason IN (
                    'Desistió', 'Sin respuesta', 'Sin disponibilidad', 'Falta de pago', 'Mejor precio afuera', 'Pospuesto', 'Error de captura', 'Compró por su cuenta', 'Otro'));
            END IF;
        END $$
    """)
    # 2026-10-12 (Edgar): quotes that are options of the same trip (document 06). The first quote is the root of the group; the others point to it. Nothing writes it unless QUOTE_ALTERNATIVES is on. The new closure reason is
    # written only by the system when an option is chosen (the constraint is replaced once; the definition tells whether it already has it).
    cur.execute("ALTER TABLE operations ADD COLUMN IF NOT EXISTS alternative_of INTEGER REFERENCES operations(id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_operations_alternative_of ON operations (alternative_of) WHERE alternative_of IS NOT NULL")
    cur.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'operations_closure_reason_check' AND conrelid = 'operations'::regclass
                       AND pg_get_constraintdef(oid) NOT LIKE '%Eligió otra opción%') THEN
                ALTER TABLE operations DROP CONSTRAINT operations_closure_reason_check;
                ALTER TABLE operations ADD CONSTRAINT operations_closure_reason_check CHECK (closure_reason IN (
                    'Desistió', 'Sin respuesta', 'Sin disponibilidad', 'Falta de pago', 'Mejor precio afuera', 'Pospuesto', 'Error de captura', 'Compró por su cuenta', 'Eligió otra opción', 'Otro'));
            END IF;
        END $$
    """)
    # 2026-10-05 (Edgar): a sale of a trip that already happened may know only the MONTH it was sold. The date is kept as the first day of that month (a date column always has a day, and every report that filters
    # by range keeps working: the sale falls inside its month) and this says it is not a real day. The practice: a full date plus a precision column, shown by its precision (document 06).
    cur.execute("ALTER TABLE operations ADD COLUMN IF NOT EXISTS sale_date_precision TEXT NOT NULL DEFAULT 'day' CHECK (sale_date_precision IN ('day', 'month'))")
    # The currency of the COMMISSION when it is not the sale's (a sale in USD whose commission is paid in pesos). NULL = the sale's own currency, which is what every earlier row means.
    cur.execute("ALTER TABLE operations ADD COLUMN IF NOT EXISTS commission_currency TEXT CHECK (commission_currency IN ('MXN', 'USD', 'EUR'))")
    # The estimated exchange rates the panel shows next to amounts in dollars (`rates.py`): one per currency and day, kept forever (the rate of a past day never changes). Global: no franchise owns a rate.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS exchange_rates (
            currency      TEXT NOT NULL CHECK (currency IN ('USD', 'EUR')),
            rate_date     DATE NOT NULL,
            mxn_per_unit  NUMERIC(14, 6) NOT NULL CHECK (mxn_per_unit > 0),
            fetched_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (currency, rate_date)
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_operations_folio
        ON operations (tenant_id, folio_number) WHERE folio_number IS NOT NULL
    """)
    # One counter row per franchise: the folio is taken with `UPDATE ... RETURNING` inside the transaction that writes the operation. It serialises
    # registrations per franchise, is rolled back with the transaction (no gaps) and never goes down (a deleted operation can't have its folio reused).
    # It is the community recommendation for per-tenant gapless numbers; `max(folio) + 1` is unsafe under concurrency without a lock and reuses numbers.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS folio_counters (
            tenant_id    INTEGER PRIMARY KEY REFERENCES tenants(id),
            last_number  INTEGER NOT NULL DEFAULT 0 CHECK (last_number >= 0)
        )
    """)
    for idx, cols in [
        ("idx_operations_tenant", "tenant_id"),
        ("idx_operations_client", "client_id"),
        ("idx_operations_salesperson", "vendedor_id"),
        ("idx_operations_sale_date", "sale_date"),  # for booking-based reports
    ]:
        cur.execute(f"CREATE INDEX IF NOT EXISTS {idx} ON operations ({cols})")

    # drafts: what the bot builds before confirming. NOT a half-finished
    # operation (document 19, decision revisited 1): a real operation never
    # has missing data, which is why the constraints above CAN require it.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS drafts (
            id                      SERIAL PRIMARY KEY,
            tenant_id               INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id             INTEGER NOT NULL REFERENCES vendedores(id),
            goal                    TEXT NOT NULL CHECK (goal IN ('quote', 'sale', 'conversion')),
            operation_id            INTEGER REFERENCES operations(id),  -- if it's a conversion
            payload                 JSONB NOT NULL DEFAULT '{}',
            doubts                  JSONB NOT NULL DEFAULT '{}',
            material                JSONB NOT NULL DEFAULT '{}',
            status                  TEXT NOT NULL DEFAULT 'open'
                                        CHECK (status IN ('open', 'confirmed', 'discarded', 'expired')),
            resulting_operation_id  INTEGER REFERENCES operations(id),
            confirmed_payload       JSONB,
            model                   TEXT DEFAULT '',
            prompt_hash             TEXT,
            expires_at              TIMESTAMPTZ,
            confirmed_at            TIMESTAMPTZ,
            created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at              TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_drafts_open
        ON drafts (tenant_id, vendedor_id) WHERE status = 'open'
    """)
    # The turn that created a draft (the first message's sid): a turn that runs AGAIN (the process died, the lease requeued it) finds its draft instead of making another.
    cur.execute("ALTER TABLE drafts ADD COLUMN IF NOT EXISTS source_turn TEXT")
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_drafts_source_turn
        ON drafts (tenant_id, vendedor_id, source_turn) WHERE source_turn IS NOT NULL
    """)

    # payments: never edited, only corrected (document 10). The balance is NOT
    # a column: it is computed by summing `active_payments` (document 19,
    # decision 6).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS payments (
            id              SERIAL PRIMARY KEY,
            tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
            operation_id    INTEGER NOT NULL REFERENCES operations(id),
            amount          NUMERIC(12,2) NOT NULL CHECK (amount > 0),
            currency        TEXT NOT NULL DEFAULT 'MXN',
            original_amount NUMERIC(12,2),
            original_currency TEXT,
            date            DATE NOT NULL,
            status          TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'corrected')),
            corrects_payment_id INTEGER REFERENCES payments(id),
            note            TEXT DEFAULT '',
            recorded_by     INTEGER REFERENCES vendedores(id),
            idempotency_key TEXT,  -- the sid of the message that caused it
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_idempotency_key
        ON payments (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_payments_operation ON payments (operation_id)")
    # View, not a column: anything that sums payments must read from here,
    # never from `payments` directly, or it would count a corrected payment
    # together with its replacement (document 19, "What it costs to change":
    # regression point found).
    cur.execute("CREATE OR REPLACE VIEW active_payments AS SELECT * FROM payments WHERE status = 'active'")

    # commission_receipts: what a wholesaler already paid the agency for a sale (document 52). Append-only like the payments: a mistaken receipt is voided, never edited, and everything that sums
    # receipts reads `active_commission_receipts`. What is still to collect is NOT a column: the sale's commission minus the active receipts.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS commission_receipts (
            id              SERIAL PRIMARY KEY,
            tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
            operation_id    INTEGER NOT NULL REFERENCES operations(id),
            amount          NUMERIC(12,2) NOT NULL CHECK (amount > 0),
            currency        TEXT NOT NULL DEFAULT 'MXN',
            received_on     DATE,   -- the day it was collected; EMPTY when the person does not remember it (nothing sums by it, and an invented day would be a wrong fact)
            status          TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'voided')),
            note            TEXT DEFAULT '',
            recorded_by     INTEGER REFERENCES vendedores(id),
            idempotency_key TEXT,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            voided_at       TIMESTAMPTZ
        )
    """)
    cur.execute("ALTER TABLE commission_receipts ALTER COLUMN received_on DROP NOT NULL")   # 2026-10-22: the table was born with it NOT NULL; a database that already has it is relaxed (safe to repeat)
    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_commission_receipts_idempotency_key ON commission_receipts (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_commission_receipts_operation ON commission_receipts (operation_id)")
    cur.execute("CREATE OR REPLACE VIEW active_commission_receipts AS SELECT * FROM commission_receipts WHERE status = 'active'")

    # documents: `operation_id` allows null (unlike the old bot) so a file
    # with no owner yet can exist (document 09, decision 2).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS documents (
            id              SERIAL PRIMARY KEY,
            tenant_id       INTEGER NOT NULL REFERENCES tenants(id),
            operation_id    INTEGER REFERENCES operations(id),
            draft_id        INTEGER REFERENCES drafts(id),
            payment_id      INTEGER REFERENCES payments(id),
            status          TEXT NOT NULL DEFAULT 'attached' CHECK (status IN ('pending', 'attached')),
            type            TEXT NOT NULL DEFAULT 'other' CHECK (type IN (
                'itinerary', 'quote', 'voucher', 'payment_proof',
                'id_document', 'passport', 'other'
            )),
            file_name       TEXT NOT NULL,
            url             TEXT,  -- a web link to another site (a wholesaler's page); NULL for a stored file
            storage_key     TEXT,  -- the file's key in the bucket (storage.py); NULL for a web link
            mime            TEXT,
            size_bytes      INTEGER,
            fingerprint     TEXT,  -- SHA-256 of the content, for "already had it"
            text            TEXT,
            sensitive       BOOLEAN GENERATED ALWAYS AS (type IN ('id_document', 'passport')) STORED,
            uploaded_by     INTEGER REFERENCES vendedores(id),
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT documents_pending_has_no_owner CHECK (operation_id IS NOT NULL OR status = 'pending'),
            -- exactly ONE location: a web link or a stored file, never neither and never both
            CONSTRAINT documents_one_location CHECK (num_nonnulls(url, storage_key) = 1)
        )
    """)
    # For a database created before `storage_key` existed (CREATE TABLE IF NOT EXISTS leaves it alone).
    cur.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS storage_key TEXT")
    cur.execute("ALTER TABLE documents ADD COLUMN IF NOT EXISTS text_cut BOOLEAN NOT NULL DEFAULT FALSE")   # `read_document` stored only the first part of a long file (document 07)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_fingerprint
        ON documents (operation_id, fingerprint) WHERE fingerprint IS NOT NULL AND operation_id IS NOT NULL
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_documents_operation ON documents (operation_id)")
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_documents_pending
        ON documents (tenant_id) WHERE status = 'pending'
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS passengers (
            id           SERIAL PRIMARY KEY,
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            operation_id INTEGER NOT NULL REFERENCES operations(id),
            name         TEXT NOT NULL,
            type         TEXT NOT NULL DEFAULT 'adult' CHECK (type IN ('adult', 'child')),
            age          INTEGER,
            is_primary   BOOLEAN NOT NULL DEFAULT FALSE,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS flights (
            id           SERIAL PRIMARY KEY,
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            operation_id INTEGER NOT NULL REFERENCES operations(id),
            leg          TEXT NOT NULL DEFAULT 'other' CHECK (leg IN ('outbound', 'return', 'other')),
            airline      TEXT DEFAULT '',
            number       TEXT DEFAULT '',
            origin       TEXT DEFAULT '',
            destination  TEXT DEFAULT '',
            departs_at   TIMESTAMPTZ,
            arrives_at   TIMESTAMPTZ,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS services (
            id           SERIAL PRIMARY KEY,
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            operation_id INTEGER NOT NULL REFERENCES operations(id),
            type         TEXT NOT NULL DEFAULT 'other' CHECK (type IN ('hotel', 'transfer', 'tour', 'other')),
            name         TEXT DEFAULT '',
            from_date    DATE,
            to_date      DATE,
            supplier_id  INTEGER REFERENCES suppliers(id),
            notes        TEXT DEFAULT '',
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    for table in ("passengers", "flights", "services"):
        cur.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_operation ON {table} (operation_id)")


def _create_conversation_and_control(cur) -> None:
    # pending_bursts: was NOT in the original document 19. Added while
    # designing inbound message handling (slice 0): one row per salesperson
    # with a SINGLE `expires_at`, pushed forward by every new message
    # (ON CONFLICT ... UPDATE), instead of the fixed window the old bot used
    # (sleep a fixed time from the first message). Pattern verified against a
    # third-party article about debounce with Postgres (no Redis); the unique
    # index is what guarantees only one pending window per salesperson at a
    # time.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS pending_bursts (
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id  INTEGER NOT NULL REFERENCES vendedores(id),
            expires_at   TIMESTAMPTZ NOT NULL,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, vendedor_id)
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pending_bursts_expired ON pending_bursts (expires_at)")

    # notifications: requested reminders and automatic notices, a single table
    # (documents 11 and 17). `expires_local` is wall-clock time WITHOUT a zone
    # on purpose (document 19, "Local future time"): a future UTC instant
    # shifts if daylight-saving rules change.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id           SERIAL PRIMARY KEY,
            tenant_id    INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id  INTEGER NOT NULL REFERENCES vendedores(id),
            type         TEXT NOT NULL CHECK (type IN (
                'requested_reminder', 'payment_due_soon', 'payment_overdue',
                'upcoming_trip', 'quote_followup', 'draft_no_response'
            )),
            text         TEXT DEFAULT '',
            operation_id INTEGER REFERENCES operations(id),
            draft_id     INTEGER REFERENCES drafts(id),
            expires_at   TIMESTAMPTZ NOT NULL,
            expires_local TIMESTAMP,
            timezone     TEXT DEFAULT 'America/Mexico_City',
            stage        INTEGER NOT NULL DEFAULT 0,
            status       TEXT NOT NULL DEFAULT 'pending' CHECK (status IN (
                'pending', 'claimed', 'sent', 'done', 'dismissed', 'postponed'
            )),
            claimed_at   TIMESTAMPTZ,
            sent_at      TIMESTAMPTZ,
            attempts     INTEGER NOT NULL DEFAULT 0,
            idempotency_key TEXT,
            created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    # 2026-10-25 (Edgar): the check-in notice, one day before each flight (document 17). A database created before has the list without it: the constraint is replaced once (its definition tells whether it already has it).
    cur.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'notifications_type_check' AND conrelid = 'notifications'::regclass
                       AND pg_get_constraintdef(oid) NOT LIKE '%checkin%') THEN
                ALTER TABLE notifications DROP CONSTRAINT notifications_type_check;
                ALTER TABLE notifications ADD CONSTRAINT notifications_type_check CHECK (type IN (
                    'requested_reminder', 'payment_due_soon', 'payment_overdue', 'upcoming_trip', 'quote_followup', 'draft_no_response', 'checkin'));
            END IF;
        END $$
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_idempotency_key
        ON notifications (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_notifications_pending
        ON notifications (expires_at) WHERE status = 'pending'
    """)
    # 2026-10-12 (Edgar): an OWNER sets a reminder for someone of their team. `vendedor_id` stays the person who RECEIVES it (the reminder is theirs: REC-05); `created_by` is the owner who set it (NULL = their own).
    cur.execute("ALTER TABLE notifications ADD COLUMN IF NOT EXISTS created_by INTEGER REFERENCES vendedores(id)")

    # 2026-10-13 (Edgar; document 06, «the monitor and privacy»): who opened whose conversation in the monitor. An audit trail: no foreign keys on purpose (a person or a franchise that is deleted must not erase or block the record of
    # who looked), and the administrator's name is kept as it was.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS monitor_access_log (
            id            SERIAL PRIMARY KEY,
            opened_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
            admin_id      INTEGER,
            admin_name    TEXT NOT NULL DEFAULT '',
            tenant_id     INTEGER NOT NULL,
            vendedor_id   INTEGER NOT NULL,
            person_name   TEXT NOT NULL DEFAULT ''
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS ix_monitor_access_log_opened ON monitor_access_log (opened_at DESC)")

    # proposals: the confirm-before-writing piece (document 14). The row's id
    # goes into the button's identifier (c:<id>:ok).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS proposals (
            id             SERIAL PRIMARY KEY,
            tenant_id      INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id    INTEGER NOT NULL REFERENCES vendedores(id),
            action         TEXT NOT NULL,
            data           JSONB NOT NULL DEFAULT '{}',
            before         JSONB,
            version_read   INTEGER,
            fingerprint    TEXT,
            status         TEXT NOT NULL DEFAULT 'pending'
                               CHECK (status IN ('pending', 'executed', 'discarded', 'expired')),
            expires_at     TIMESTAMPTZ NOT NULL,
            result         JSONB,
            executed_at    TIMESTAMPTZ,
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)

    cur.execute("ALTER TABLE proposals ADD COLUMN IF NOT EXISTS draft_id INTEGER REFERENCES drafts(id)")  # the draft a proposal came from

    # pending_questions: the ask-for-data piece (document 15).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS pending_questions (
            id             SERIAL PRIMARY KEY,
            tenant_id      INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id    INTEGER NOT NULL REFERENCES vendedores(id),
            draft_id       INTEGER REFERENCES drafts(id),
            operation_id   INTEGER REFERENCES operations(id),
            data           JSONB NOT NULL DEFAULT '{}',
            options        JSONB,
            attempts       INTEGER NOT NULL DEFAULT 0,
            expires_at     TIMESTAMPTZ,
            status         TEXT NOT NULL DEFAULT 'open'
                               CHECK (status IN ('open', 'waiting', 'resolved', 'discarded')),
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_pending_questions_open
        ON pending_questions (tenant_id, vendedor_id) WHERE status IN ('open', 'waiting')
    """)

    # inbox / outbox: two separate queues, same shape (document 19, decision
    # revisited 5). `sid` on the inbox and `idempotency_key` on the outbox are
    # the real idempotency, with a unique constraint, not just the intent to
    # avoid duplicates (constitution, principle 4).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS inbox (
            id             SERIAL PRIMARY KEY,
            tenant_id      INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id    INTEGER REFERENCES vendedores(id),
            sid            TEXT,
            source         TEXT NOT NULL DEFAULT 'text' CHECK (source IN ('text', 'audio')),
            text           TEXT DEFAULT '',
            stt_confidence NUMERIC(4,3),
            attachment     JSONB,
            status         TEXT NOT NULL DEFAULT 'pending',
            attempts       INTEGER NOT NULL DEFAULT 0,
            error          TEXT,
            claimed_at     TIMESTAMPTZ,  -- taken by a process (a lease); `processed_at` is set only when the turn ended
            processed_at   TIMESTAMPTZ,
            failed_at      TIMESTAMPTZ,
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    # For a database created before the lease existed (CREATE TABLE IF NOT EXISTS leaves it alone).
    cur.execute("ALTER TABLE inbox ADD COLUMN IF NOT EXISTS claimed_at TIMESTAMPTZ")
    cur.execute("UPDATE inbox SET status = 'processed' WHERE processed_at IS NOT NULL AND status = 'pending'")   # the column said «pending» for every message ever handled: it tells the truth from now on (idempotent)
    cur.execute("UPDATE inbox SET status = 'failed' WHERE failed_at IS NOT NULL AND status = 'pending'")
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_inbox_sid
        ON inbox (tenant_id, sid) WHERE sid IS NOT NULL
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_inbox_unprocessed
        ON inbox (tenant_id, vendedor_id, created_at) WHERE processed_at IS NULL
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS outbox (
            id             SERIAL PRIMARY KEY,
            tenant_id      INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id    INTEGER NOT NULL REFERENCES vendedores(id),
            destination    TEXT NOT NULL,  -- phone number, international format
            type           TEXT NOT NULL CHECK (type IN ('text', 'buttons', 'list', 'attachment', 'template')),
            body           JSONB NOT NULL DEFAULT '{}',
            template       TEXT,
            variables      JSONB,
            sort_order     INTEGER NOT NULL DEFAULT 0,
            idempotency_key TEXT,  -- source entry + sort_order: unique per tenant
            status         TEXT NOT NULL DEFAULT 'pending'
                               CHECK (status IN ('pending', 'sending', 'sent', 'failed')),
            attempts       INTEGER NOT NULL DEFAULT 0,
            -- NULL = ready to send now. Backed off (2s, 4s...) after a
            -- failure, so it is not retried in the same instant
            -- (staff_bot_v2/outbound.py, added while building slice 0 task 5,
            -- not in the original document 19 -- same pattern as
            -- `pending_bursts`).
            available_at   TIMESTAMPTZ,
            claimed_at     TIMESTAMPTZ,
            sent_at        TIMESTAMPTZ,
            provider_sid   TEXT,
            error          TEXT,
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    # The operation the message was ABOUT (NULL = about none). The operation "in focus" for a follow-up
    # ("su teléfono", "mándame su cotización") is derived from the bot's last message, not kept in a
    # field nobody can check against what the person actually read (document 20, section 1).
    # Nullable and without a foreign key: old rows stay valid, and an operation deleted later does not block the queue.
    cur.execute("ALTER TABLE outbox ADD COLUMN IF NOT EXISTS operation_id INTEGER")
    cur.execute("ALTER TABLE outbox ADD COLUMN IF NOT EXISTS delivery_status TEXT")      # what Twilio reported after accepting it: queued, sent, delivered, read, undelivered, failed (document 27, addendum 2026-10-21)
    cur.execute("ALTER TABLE outbox ADD COLUMN IF NOT EXISTS delivery_error INTEGER")    # its error code when it did not arrive (63016: the 24-hour window was closed)
    cur.execute("ALTER TABLE outbox ADD COLUMN IF NOT EXISTS delivery_at TIMESTAMPTZ")
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_outbox_idempotency_key
        ON outbox (tenant_id, idempotency_key) WHERE idempotency_key IS NOT NULL
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_outbox_pending
        ON outbox (tenant_id, vendedor_id) WHERE status = 'pending'
    """)

    # history: a single table for every entity, with the state of the intent
    # before writing and the result after (document 14).
    cur.execute("""
        CREATE TABLE IF NOT EXISTS history (
            id            BIGSERIAL PRIMARY KEY,
            tenant_id     INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id   INTEGER REFERENCES vendedores(id),
            entity        TEXT NOT NULL,  -- operation, payment, supplier, contact, notification, ...
            entity_id     INTEGER NOT NULL,
            action        TEXT NOT NULL,  -- includes 'followup' for replies to notifications
            field         TEXT,
            before        TEXT,
            after         TEXT,
            proposal_id   INTEGER REFERENCES proposals(id),
            status        TEXT NOT NULL DEFAULT 'ok' CHECK (status IN ('intent', 'ok', 'failure')),
            created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_history_entity
        ON history (entity, entity_id, created_at DESC)
    """)


def _create_spend(cur) -> None:
    # llm_traces: document 21, slice 0, task 6. One row per call to the model
    # that went through staff_bot_v2/llm.py -- `spend.py` reads from here to
    # add up today's and this month's spend per tenant. Was not in the
    # original document 19 (same as `pending_bursts` and `available_at`):
    # added while building task 6, once `llm.py` (task 8) already returned
    # cost/tokens/latency and there was nowhere to store them.
    cur.execute("""
        CREATE TABLE IF NOT EXISTS llm_traces (
            id             BIGSERIAL PRIMARY KEY,
            tenant_id      INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id    INTEGER REFERENCES vendedores(id),
            node           TEXT NOT NULL,  -- which node made the call, e.g. 'classify_request'
            provider       TEXT NOT NULL,
            model          TEXT NOT NULL,
            input_tokens   INTEGER NOT NULL,
            output_tokens  INTEGER NOT NULL,
            cost_usd       NUMERIC(10,6) NOT NULL,
            latency_seconds NUMERIC(8,3) NOT NULL,
            attempts       INTEGER NOT NULL DEFAULT 1,
            created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("""
        CREATE INDEX IF NOT EXISTS idx_llm_traces_tenant_date
        ON llm_traces (tenant_id, created_at)
    """)
    # 2026-10-07: the fingerprint of the system prompt of each call (`prompts.version_of`), to compare cost and quality across prompt changes (document 40). NULL for the calls made before.
    cur.execute("ALTER TABLE llm_traces ADD COLUMN IF NOT EXISTS prompt_version TEXT")
    cur.execute("ALTER TABLE llm_traces ADD COLUMN IF NOT EXISTS cache_read_tokens INTEGER NOT NULL DEFAULT 0")
    cur.execute("ALTER TABLE llm_traces ADD COLUMN IF NOT EXISTS cache_write_tokens INTEGER NOT NULL DEFAULT 0")


# Tables the query tools read, and every one of them has a `tenant_id` the policy compares.
READER_TABLES = ("operations", "clients", "suppliers", "supplier_contacts", "payments", "flights", "passengers", "services", "vendedores")


def _create_reader_role(cur) -> None:
    """The read-only role of the query subgraph (document 07, decision 3; document 19, adjustment 4) and its row-level security.

    The practice (PostgreSQL docs on row security; the multi-tenant guides): the application's own role is the table owner and BYPASSES row security, so the reads go through
    a separate NOLOGIN role (`SET LOCAL ROLE`, see `nodes/query_tools.as_reader`) that has SELECT on the few tables the tools read and nothing else, and whose policy compares
    `tenant_id` with `app.tenant_id`, set per transaction with `set_config(..., true)` (the pooled-connection safe form). The code-level filter stays: this is the second wall.
    Nothing changes for the owner role: row security is ENABLED but not FORCED, so the owner (and every existing query) still sees every row.

    It runs in a savepoint: a database user that may not create roles (a managed Postgres without CREATEROLE) must not stop the bot from booting. Then the tools fall back to a
    read-only transaction plus the code filter, and say so in the log (`as_reader`)."""
    cur.execute("SAVEPOINT reader_role")
    try:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (READER_ROLE,))
        if cur.fetchone() is None:
            cur.execute(f"CREATE ROLE {READER_ROLE} NOLOGIN NOINHERIT NOBYPASSRLS")
        cur.execute(f"GRANT {READER_ROLE} TO CURRENT_USER")
        cur.execute(f"GRANT USAGE ON SCHEMA public TO {READER_ROLE}")
        for table in READER_TABLES:
            if table == "vendedores":
                cur.execute(f"GRANT SELECT (id, tenant_id, nombre) ON vendedores TO {READER_ROLE}")  # never the email or the phone
            else:
                cur.execute(f"GRANT SELECT ON {table} TO {READER_ROLE}")
            cur.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
            cur.execute(f"DROP POLICY IF EXISTS reader_tenant ON {table}")
            cur.execute(f"CREATE POLICY reader_tenant ON {table} FOR SELECT TO {READER_ROLE} "
                        f"USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::int)")
        # A view runs with its OWNER's rights unless it is `security_invoker`: without this the reader would see every franchise's payments through it (PostgreSQL 15+).
        cur.execute("ALTER VIEW active_payments SET (security_invoker = true)")
        cur.execute(f"GRANT SELECT ON active_payments TO {READER_ROLE}")
        cur.execute("RELEASE SAVEPOINT reader_role")
    except Exception as error:  # noqa: BLE001 - any refusal of the database: boot anyway, degrade to the code-level filter
        cur.execute("ROLLBACK TO SAVEPOINT reader_role")
        import logging
        logging.getLogger(__name__).warning("reader role not created (%s): query reads fall back to a read-only transaction", error)


# ---- what each person may see (2026-10-08, document 44) ----

def _add_person_numbers(cur) -> None:
    """Document 48: extra WhatsApp numbers for one person, and the number each person last wrote from. The primary number stays in `vendedores.whatsapp`. The unique index keeps an extra number from being
    held by two people (the last ten digits, like every other number check); the uniqueness between a primary and an extra is checked by `person_numbers.owner_of`."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS vendedor_numeros (
            id          SERIAL PRIMARY KEY,
            tenant_id   INTEGER NOT NULL REFERENCES tenants(id),
            vendedor_id INTEGER NOT NULL REFERENCES vendedores(id),
            whatsapp    TEXT NOT NULL,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            deleted_at  TIMESTAMPTZ
        )
    """)
    cur.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_vendedor_numeros_active_number
        ON vendedor_numeros ((right(regexp_replace(whatsapp, '\\D', '', 'g'), 10))) WHERE deleted_at IS NULL
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS reply_numbers (
            vendedor_id INTEGER PRIMARY KEY REFERENCES vendedores(id),
            tenant_id   INTEGER NOT NULL REFERENCES tenants(id),
            whatsapp    TEXT NOT NULL,
            updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)


def _add_login_failures(cur) -> None:
    """The failed-login counter of the panel (`login_throttle.py`, security audit 2026-10-23). `key` is an HMAC, never the email or the address. No franchise column: a login happens before anyone is known."""
    cur.execute("""
        CREATE TABLE IF NOT EXISTS login_failures (
            id         BIGSERIAL PRIMARY KEY,
            kind       TEXT NOT NULL,
            key        TEXT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS idx_login_failures_key ON login_failures (kind, key, created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_login_failures_age ON login_failures (created_at)")


def _add_person_permissions(cur) -> None:
    """Three switches per person, all OFF unless the franchise owner turns them on (`staff_bot_v2/permissions.py`). The table `vendedores` comes from `db.py`; only columns are added here."""
    for column in ("can_see_all", "can_see_commissions", "can_see_sensitive_documents"):
        cur.execute(f"ALTER TABLE vendedores ADD COLUMN IF NOT EXISTS {column} BOOLEAN NOT NULL DEFAULT FALSE")


# ---- the franchise travels with every reference (2026-10-08, document 42) ----
# Every row that points at another row of a franchise table (`payments.operation_id` -> `operations.id`) also carries its own `tenant_id`, and until now the database did not check that both are the
# same franchise: a tool handed another franchise's id could store the pointer and read the other row back through a join (two such defects were found by the isolation audit). The composite
# foreign key `(tenant_id, column) -> parent (tenant_id, id)` makes the database itself refuse it. A NULL reference is not checked (the default MATCH SIMPLE), as before. The plain foreign keys stay.
# `tests/test_tenant_references.py` compares this list with the database's own foreign keys, so a new reference between franchise tables fails there until it is listed.
TENANT_REFERENCES = (  # (child table, column, parent table)
    ("documents", "draft_id", "drafts"),
    ("notifications", "draft_id", "drafts"),
    ("pending_questions", "draft_id", "drafts"),
    ("proposals", "draft_id", "drafts"),
    ("operations", "client_id", "clients"),
    ("documents", "operation_id", "operations"),
    ("drafts", "operation_id", "operations"),
    ("drafts", "resulting_operation_id", "operations"),
    ("flights", "operation_id", "operations"),
    ("notifications", "operation_id", "operations"),
    ("outbox", "operation_id", "operations"),
    ("passengers", "operation_id", "operations"),
    ("payments", "operation_id", "operations"),
    ("commission_receipts", "operation_id", "operations"),   # 2026-10-21: added without its key in the commission-receipts PR (#637), caught by the references test
    ("pending_questions", "operation_id", "operations"),
    ("services", "operation_id", "operations"),
    ("documents", "payment_id", "payments"),
    ("payments", "corrects_payment_id", "payments"),
    ("history", "proposal_id", "proposals"),
    ("operations", "contact_id", "supplier_contacts"),
    ("operations", "alternative_of", "operations"),   # 2026-10-13: the root quote of an alternative (added without its key in the quote-alternatives PR)
    ("operations", "supplier_id", "suppliers"),
    ("services", "supplier_id", "suppliers"),
    ("supplier_contacts", "supplier_id", "suppliers"),
    ("documents", "uploaded_by", "vendedores"),
    ("drafts", "vendedor_id", "vendedores"),
    ("gasto_llm", "vendedor_id", "vendedores"),
    ("history", "vendedor_id", "vendedores"),
    ("inbox", "vendedor_id", "vendedores"),
    ("llm_traces", "vendedor_id", "vendedores"),
    ("notifications", "vendedor_id", "vendedores"),
    ("notifications", "created_by", "vendedores"),   # 2026-10-13: the owner who set a reminder for someone (added without its key in the owner-reminders PR)
    ("operations", "vendedor_id", "vendedores"),
    ("outbox", "vendedor_id", "vendedores"),
    ("payments", "recorded_by", "vendedores"),
    ("commission_receipts", "recorded_by", "vendedores"),
    ("pending_bursts", "vendedor_id", "vendedores"),
    ("pending_questions", "vendedor_id", "vendedores"),
    ("proposals", "vendedor_id", "vendedores"),
    ("traza", "vendedor_id", "vendedores"),
    ("vendedor_numeros", "vendedor_id", "vendedores"),
    ("reply_numbers", "vendedor_id", "vendedores"),
    ("portal_quote_jobs", "vendedor_id", "vendedores"),
)


def _add_tenant_references(cur) -> None:
    """Idempotent and it NEVER stops the service from booting. Each key is added NOT VALID (it protects every row written from now on without scanning the old ones) and then validated; if an old row
    already points at another franchise the validation fails, is logged, and the key keeps protecting new rows; `service check-references` lists what to fix. A missing table or column is logged and skipped."""
    import logging
    log = logging.getLogger(__name__)
    for parent in sorted({p for _, _, p in TENANT_REFERENCES}):
        cur.execute("SAVEPOINT tenant_reference")
        try:
            cur.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS ux_{parent}_tenant_id ON {parent} (tenant_id, id)")
            cur.execute("RELEASE SAVEPOINT tenant_reference")
        except Exception as error:  # noqa: BLE001
            cur.execute("ROLLBACK TO SAVEPOINT tenant_reference")
            log.warning("unique index (tenant_id, id) on %s not created (%s)", parent, error)
    for child, column, parent in TENANT_REFERENCES:
        name = f"fk_tenant_{child}_{column}"
        cur.execute("SAVEPOINT tenant_reference")
        try:
            cur.execute("SELECT convalidated FROM pg_constraint WHERE conname = %s AND conrelid = %s::regclass", (name, child))
            found = cur.fetchone()
            if found is None:
                cur.execute(f"ALTER TABLE {child} ADD CONSTRAINT {name} FOREIGN KEY (tenant_id, {column}) REFERENCES {parent} (tenant_id, id) NOT VALID")
            cur.execute("RELEASE SAVEPOINT tenant_reference")
        except Exception as error:  # noqa: BLE001 - never block the boot
            cur.execute("ROLLBACK TO SAVEPOINT tenant_reference")
            log.warning("composite key %s not created (%s)", name, error)
            continue
        if found is not None and found[0]:
            continue                                                    # already validated on an earlier boot
        cur.execute("SAVEPOINT tenant_reference")
        try:
            cur.execute(f"ALTER TABLE {child} VALIDATE CONSTRAINT {name}")
            cur.execute("RELEASE SAVEPOINT tenant_reference")
        except Exception as error:  # noqa: BLE001 - the key stays and protects new rows; the old ones must be fixed by hand
            cur.execute("ROLLBACK TO SAVEPOINT tenant_reference")
            log.warning("composite key %s exists but old rows do not satisfy it (%s): run `service check-references`", name, error)


def tenant_reference_violations(conn) -> list[tuple[str, str, int]]:
    """(child, column, how many rows) for every reference whose two rows belong to different franchises. Read-only; empty means the composite keys can all be validated."""
    found = []
    with conn.cursor() as cur:
        for child, column, parent in TENANT_REFERENCES:
            cur.execute(f"SELECT count(*) FROM {child} c JOIN {parent} p ON p.id = c.{column} WHERE p.tenant_id <> c.tenant_id")
            count = cur.fetchone()[0]
            if count:
                found.append((child, column, count))
    conn.rollback()
    return found
