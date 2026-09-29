# -*- coding: utf-8 -*-
"""Tests for provision.py: giving a NEW, EMPTY database the schema and one franchise. Each test works in its own
scratch database (created and dropped here) so the refusal to touch a non-empty database is proved against a real one."""
import os
import subprocess
import sys
import uuid

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from staff_bot_v2 import provision, runner
from staff_bot_v2.webhook import find_salesperson

DSN = os.environ.get("STAFF_BOT_DEV_DATABASE_URL")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
pytestmark = pytest.mark.skipif(not DSN, reason="STAFF_BOT_DEV_DATABASE_URL not configured")


@pytest.fixture()
def scratch_dsn():
    name = f"provision_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    dsn = make_conninfo(DSN, dbname=name)
    yield dsn
    with psycopg.connect(DSN, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _tables(dsn):
    with psycopg.connect(dsn) as conn:
        return {r[0] for r in conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}


def test_an_empty_database_gets_the_whole_schema_and_none_of_the_old_bots_superseded_tables(scratch_dsn):
    provision.initialize_empty_database(scratch_dsn)
    tables = _tables(scratch_dsn)
    assert {"tenants", "vendedores", "operations", "documents", "inbox", "outbox", "pending_questions", "history",
            "pending_bursts"} <= tables
    assert not set(provision.OLD_BOT_TABLES) & tables


@pytest.mark.parametrize("leftover", ["CREATE TABLE something (id int)", "CREATE TABLE tenants (id int)"])
def test_a_database_that_already_has_any_table_is_refused_and_left_exactly_as_it_was(scratch_dsn, leftover):
    with psycopg.connect(scratch_dsn, autocommit=True) as conn:
        conn.execute(leftover)
        conn.execute(f"INSERT INTO {leftover.split()[2]} (id) VALUES (7)")
    before = _tables(scratch_dsn)
    with pytest.raises(provision.ProvisionError, match="already has"):
        provision.initialize_empty_database(scratch_dsn)
    assert _tables(scratch_dsn) == before
    with psycopg.connect(scratch_dsn) as conn:
        assert conn.execute(f"SELECT id FROM {leftover.split()[2]}").fetchall() == [(7,)]


def test_running_it_twice_is_refused_the_second_time(scratch_dsn):
    provision.initialize_empty_database(scratch_dsn)
    with pytest.raises(provision.ProvisionError):
        provision.initialize_empty_database(scratch_dsn)


def test_a_seeded_franchise_can_be_found_by_its_number_and_its_owner_is_the_owner(scratch_dsn):
    provision.initialize_empty_database(scratch_dsn)
    with psycopg.connect(scratch_dsn) as conn:
        tenant, person = provision.seed_franchise(conn, franchise="Polaris Prueba", salesperson="Edgar",
                                                  whatsapp="+52 1 55 1234 5678")
        assert find_salesperson(conn, "whatsapp:+5215512345678") == (tenant, person)
        assert find_salesperson(conn, "5512345678") == (tenant, person)  # however Twilio writes it
        user = runner.load_user(conn, tenant, person)
        assert user["role"] == "owner" and user["name"] == "Edgar"


def test_seeding_never_overwrites_the_same_franchise_or_number_twice(scratch_dsn):
    provision.initialize_empty_database(scratch_dsn)
    with psycopg.connect(scratch_dsn) as conn:
        provision.seed_franchise(conn, franchise="Polaris Prueba", salesperson="Edgar", whatsapp="+5215512345678")
        with pytest.raises(psycopg.errors.UniqueViolation):
            provision.seed_franchise(conn, franchise="Polaris Prueba", salesperson="Gisela", whatsapp="+5215500000000")
        conn.rollback()
        assert conn.execute("SELECT count(*) FROM vendedores WHERE nombre = 'Gisela'").fetchone() == (0,)


@pytest.mark.parametrize("number", ["5512345678", "+52155", "", "abc"])
def test_a_number_without_a_country_code_is_refused(scratch_dsn, number):
    provision.initialize_empty_database(scratch_dsn)
    with psycopg.connect(scratch_dsn) as conn, pytest.raises(provision.ProvisionError, match="phone number"):
        provision.seed_franchise(conn, franchise="X", salesperson="Y", whatsapp=number)


def test_a_deactivated_salesperson_is_not_found_so_their_messages_are_ignored(scratch_dsn):
    provision.initialize_empty_database(scratch_dsn)
    with psycopg.connect(scratch_dsn) as conn:
        tenant, person = provision.seed_franchise(conn, franchise="Polaris Prueba", salesperson="Edgar", whatsapp="+5215512345678")
        conn.execute("UPDATE vendedores SET activo = FALSE WHERE id = %s", (person,))
        conn.commit()
        assert find_salesperson(conn, "+5215512345678") is None


def test_the_service_commands_do_the_same_from_the_command_line(scratch_dsn):
    env = dict(os.environ, DATABASE_URL=scratch_dsn, PYTHONIOENCODING="utf-8")
    run = lambda *args: subprocess.run([sys.executable, "-m", "staff_bot_v2.service", *args], cwd=ROOT, env=env,
                                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    first = run("init-db")
    assert first.returncode == 0 and "schema built" in first.stdout, first.stdout + first.stderr
    seeded = run("seed-franchise", "--franchise", "Polaris Prueba", "--salesperson", "Edgar", "--whatsapp", "+5215512345678")
    assert seeded.returncode == 0 and "owner" in seeded.stdout, seeded.stdout + seeded.stderr
    again = run("init-db")
    assert again.returncode != 0 and "already has" in again.stderr


def test_sample_operations_make_documents_usable_and_are_only_added_when_asked(scratch_dsn):
    from staff_bot_v2.nodes.find_operation import list_candidate_operations
    provision.initialize_empty_database(scratch_dsn)
    with psycopg.connect(scratch_dsn) as conn:
        tenant, person = provision.seed_franchise(conn, franchise="Polaris Prueba", salesperson="Edgar", whatsapp="+5215512345678")
        assert list_candidate_operations(conn, tenant, "itinerario de Julián") == []  # not added by default
        provision.seed_sample_operations(conn, tenant, person)
        found = list_candidate_operations(conn, tenant, "itinerario de Julián")
        assert [o.client for o in found][0] == "Julián Rivas Carmona" and len(found) == 3


def test_the_service_flag_adds_the_samples(scratch_dsn):
    env = dict(os.environ, DATABASE_URL=scratch_dsn, PYTHONIOENCODING="utf-8")
    def run(*args):
        return subprocess.run([sys.executable, "-m", "staff_bot_v2.service", *args], cwd=ROOT, env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert run("init-db").returncode == 0
    done = run("seed-franchise", "--franchise", "Polaris Prueba", "--salesperson", "Edgar", "--whatsapp", "+5215512345678",
               "--sample-operations")
    assert done.returncode == 0 and "3 sample quotes" in done.stdout, done.stdout + done.stderr
    with psycopg.connect(scratch_dsn) as conn:
        assert conn.execute("SELECT count(*) FROM operations").fetchone() == (3,)


# --- copying the real franchises from the old database ---

@pytest.fixture()
def old_and_new(scratch_dsn):
    """An 'old' database with two franchises (one salesperson without a number, one inactive) and a fresh 'new' one."""
    name = f"provision_old_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    old_dsn = make_conninfo(DSN, dbname=name)
    try:
        provision.initialize_empty_database(old_dsn)
        with psycopg.connect(old_dsn) as conn:
            polaris, edgar = provision.seed_franchise(conn, franchise="Polaris", salesperson="Edgar", whatsapp="+5215511110001")
            conn.execute("INSERT INTO vendedores (tenant_id, nombre, whatsapp) VALUES (%s, 'Gisela', '+5215511110002')", (polaris,))
            conn.execute("INSERT INTO vendedores (tenant_id, nombre) VALUES (%s, 'Sin numero')", (polaris,))
            conn.execute("INSERT INTO vendedores (tenant_id, nombre, whatsapp, activo) VALUES (%s, 'Baja', '+5215511110003', FALSE)", (polaris,))
            other, _ = provision.seed_franchise(conn, franchise="Otra Agencia", salesperson="Ana", whatsapp="+5215522220001")
            conn.execute("UPDATE tenants SET travelinn_user = 'secret-user', twilio_auth_token = 'secret-token' WHERE id = %s", (polaris,))
            conn.commit()
        provision.initialize_empty_database(scratch_dsn)
        yield old_dsn, scratch_dsn, polaris, other
    finally:
        with psycopg.connect(DSN, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _rows(dsn, sql):
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql).fetchall()


def test_the_franchises_and_salespeople_are_copied_with_their_ids_and_the_admin_seed_is_replaced(old_and_new):
    old, new, polaris, other = old_and_new
    with psycopg.connect(new) as conn:
        result = provision.copy_franchises(old, conn, owner_whatsapps=("+52 1 55 1111 0001",))
    assert result == {"tenants": 3, "salespeople": 5, "without_whatsapp": 1, "inactive": 1}  # the old one had its own admin too
    assert _rows(new, "SELECT id, slug FROM tenants ORDER BY id") == _rows(old, "SELECT id, slug FROM tenants ORDER BY id")
    assert _rows(new, "SELECT id, nombre, whatsapp, activo FROM vendedores ORDER BY id") == \
        _rows(old, "SELECT id, nombre, whatsapp, activo FROM vendedores ORDER BY id")


def test_only_the_named_numbers_become_owners(old_and_new):
    old, new, *_ = old_and_new
    with psycopg.connect(new) as conn:
        provision.copy_franchises(old, conn, owner_whatsapps=("+5215511110001", "+5215511110002"))
    assert _rows(new, "SELECT nombre FROM vendedores WHERE es_dueno AND nombre IN ('Edgar', 'Gisela', 'Sin numero', 'Baja') ORDER BY nombre") == [("Edgar",), ("Gisela",)]
    assert _rows(new, "SELECT count(*) FROM vendedores WHERE es_dueno AND nombre IN ('Sin numero', 'Baja')") == [(0,)]


def test_scraper_and_twilio_account_credentials_are_not_spread_into_the_new_database(old_and_new):
    old, new, polaris, _ = old_and_new
    with psycopg.connect(new) as conn:
        provision.copy_franchises(old, conn)
    assert _rows(new, f"SELECT travelinn_user, twilio_auth_token FROM tenants WHERE id = {polaris}") == [("", "")]
    assert _rows(old, f"SELECT travelinn_user, twilio_auth_token FROM tenants WHERE id = {polaris}") == [("secret-user", "secret-token")]


def test_the_source_is_never_changed(old_and_new):
    old, new, *_ = old_and_new
    before = (_rows(old, "SELECT * FROM tenants ORDER BY id"), _rows(old, "SELECT * FROM vendedores ORDER BY id"))
    with psycopg.connect(new) as conn:
        provision.copy_franchises(old, conn, owner_whatsapps=("+5215511110001",))
    assert (_rows(old, "SELECT * FROM tenants ORDER BY id"), _rows(old, "SELECT * FROM vendedores ORDER BY id")) == before


def test_new_rows_after_the_copy_do_not_collide_with_the_copied_ids(old_and_new):
    old, new, *_ = old_and_new
    with psycopg.connect(new) as conn:
        provision.copy_franchises(old, conn)
        top = conn.execute("SELECT max(id) FROM tenants").fetchone()[0]
        tenant, person = provision.seed_franchise(conn, franchise="Nueva", salesperson="Luis", whatsapp="+5215533330001")
    assert tenant > top


def test_an_owner_number_that_matches_nobody_stops_everything_and_copies_nothing(old_and_new):
    old, new, *_ = old_and_new
    with psycopg.connect(new) as conn, pytest.raises(provision.ProvisionError, match="matched 0"):
        provision.copy_franchises(old, conn, owner_whatsapps=("+5215599999999",))
    assert _rows(new, "SELECT count(*) FROM vendedores") == [(0,)]


def test_it_refuses_a_target_that_already_has_franchises(old_and_new):
    old, new, *_ = old_and_new
    with psycopg.connect(new) as conn:
        provision.seed_franchise(conn, franchise="Ya existe", salesperson="X", whatsapp="+5215544440001")
        with pytest.raises(provision.ProvisionError, match="already has"):
            provision.copy_franchises(old, conn)


def test_the_command_reads_the_old_url_from_an_environment_variable_and_refuses_the_same_database(old_and_new):
    old, new, *_ = old_and_new
    env = dict(os.environ, DATABASE_URL=new, OLD_URL=old, PYTHONIOENCODING="utf-8")
    run = lambda *args, **over: subprocess.run([sys.executable, "-m", "staff_bot_v2.service", *args], cwd=ROOT,
                                               env={**env, **over}, capture_output=True, text=True, encoding="utf-8", timeout=120)
    same = run("copy-franchises", "--from-env", "DATABASE_URL")
    assert same.returncode != 0 and "same database" in same.stderr
    done = run("copy-franchises", "--from-env", "OLD_URL", "--owner-whatsapp", "+5215511110001")
    assert done.returncode == 0 and "copied 3 franchises and 5 salespeople" in done.stdout, done.stdout + done.stderr


def test_samples_for_an_existing_salesperson_go_to_their_own_franchise_once(scratch_dsn):
    provision.initialize_empty_database(scratch_dsn)
    with psycopg.connect(scratch_dsn) as conn:
        mine, me = provision.seed_franchise(conn, franchise="Mia", salesperson="Edgar", whatsapp="+5215511110001")
        other, _ = provision.seed_franchise(conn, franchise="Otra", salesperson="Ana", whatsapp="+5215522220001")
        assert len(provision.seed_sample_operations_for(conn, "+52 1 55 1111 0001")) == 3
        assert conn.execute("SELECT count(*) FROM operations WHERE tenant_id = %s AND vendedor_id = %s", (mine, me)).fetchone() == (3,)
        assert conn.execute("SELECT count(*) FROM operations WHERE tenant_id = %s", (other,)).fetchone() == (0,)
        with pytest.raises(provision.ProvisionError, match="already has"):
            provision.seed_sample_operations_for(conn, "+5215511110001")
        assert conn.execute("SELECT count(*) FROM operations").fetchone() == (3,)


@pytest.mark.parametrize("number", ["+5215599999999", ""])
def test_samples_need_a_number_that_matches_exactly_one_salesperson(scratch_dsn, number):
    provision.initialize_empty_database(scratch_dsn)
    with psycopg.connect(scratch_dsn) as conn:
        provision.seed_franchise(conn, franchise="Mia", salesperson="Edgar", whatsapp="+5215511110001")
        with pytest.raises(provision.ProvisionError, match="matched"):
            provision.seed_sample_operations_for(conn, number)


def test_samples_never_go_on_top_of_real_operations(scratch_dsn):
    from staff_bot_v2.tests._factories import make_operation
    provision.initialize_empty_database(scratch_dsn)
    with psycopg.connect(scratch_dsn) as conn:
        tenant, me = provision.seed_franchise(conn, franchise="Mia", salesperson="Edgar", whatsapp="+5215511110001")
        make_operation(conn, tenant, "Cliente Real", "Oaxaca", salesperson_id=me)
        with pytest.raises(provision.ProvisionError):
            provision.seed_sample_operations_for(conn, "+5215511110001")
        assert conn.execute("SELECT count(*) FROM clients").fetchone() == (1,)


# --- migrate: the schema of an EXISTING database brought up to date without touching what is there ---

def test_migrate_creates_what_is_missing_and_keeps_every_row(scratch_dsn):
    provision.initialize_empty_database(scratch_dsn)
    with psycopg.connect(scratch_dsn) as conn:
        tenant, person = provision.seed_franchise(conn, franchise="Polaris Prueba", salesperson="Edgar", whatsapp="+5215512345678")
        provision.seed_sample_operations(conn, tenant, person)
        conn.execute("DROP TABLE folio_counters")             # a database deployed before the counter existed
        conn.commit()
        assert "folio_counters" not in _tables(scratch_dsn)
    env = dict(os.environ, DATABASE_URL=scratch_dsn, PYTHONIOENCODING="utf-8")
    run = lambda: subprocess.run([sys.executable, "-m", "staff_bot_v2.service", "migrate"], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    first, again = run(), run()
    assert first.returncode == 0 and "schema up to date" in first.stdout, first.stdout + first.stderr
    assert again.returncode == 0                              # safe to repeat: it runs on every deploy
    assert "folio_counters" in _tables(scratch_dsn)
    with psycopg.connect(scratch_dsn) as conn:
        assert conn.execute("SELECT count(*) FROM operations").fetchone() == (3,)      # nothing was touched
        assert conn.execute("SELECT count(*) FROM tenants WHERE slug = 'polaris-prueba'").fetchone() == (1,)
