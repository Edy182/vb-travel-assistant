# -*- coding: utf-8 -*-
"""The panel's login and the team of each franchise, served by the staff bot (2026-10-06, Edgar: the old server is retired).

Until now the login, the franchises and each person's access lived in the OLD app and its OWN database; this service only read the session cookie that app made. With the old app going away there must be ONE place
for people and franchises: this service's database. What moves here:

- `POST /login`, `GET /logout`, `GET /api/auth/check`: the same two doors as before. The franchise's own (an email and a password per agency: the hash was copied, so it keeps working) and each person's (a salesperson's
  email and password, which were NOT copied: they are set again with `set-panel-access` or from the Equipo page). The answer keeps the shape the panel already reads.
- `GET/POST /api/crm/equipo`, `PATCH /api/crm/equipo/<id>`: who may write to the bot and who may enter the panel. Only an owner of the franchise (`es_dueno`) or the franchise's own door.

**Reversible:** nothing here is used until the panel's login points at this service (`PANEL_AUTH=staffbot` on the panel); the old routes stay where they are.

What it protects. (1) The password check is Werkzeug's, the same as the old app's (copied hashes keep working), and it runs against a dummy hash when the email is unknown, so the time does not say whether an email exists.
(2) After `MAX_FAILS` failures for an email, `LOCK_SECONDS` of 429: per process (the web service runs two), so the real limit is a bit higher; a guess with ONE heuristic name: the lock is per email and not per
address because the panel's server is the one that calls, so an attacker can lock an agency's door for five minutes, which is the price. (3) Every team query filters by the franchise of the SESSION. (4) A number that already belongs
to another person of ANY franchise is refused (the bot ignores a number that matches two people), without saying whose.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import re
import time
from functools import wraps

from flask import jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from staff_bot_v2 import login_throttle, person_numbers
from staff_bot_v2.panel_api import READ_ONLY_ERROR, access, effective_tenant, staff_person

MAX_FAILS = 5
LOCK_SECONDS = 300
MIN_PASSWORD = 8
DUMMY_HASH = generate_password_hash("not-a-real-password")   # compared against when the email is unknown: the same work either way

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def normalize_whatsapp(raw: str | None) -> str | None:
    """The number as the bot sends to it: «+» and the country code. Ten digits are a Mexican mobile (WhatsApp writes it with the 1: +521…); eleven to fifteen already carry their country code. None if it cannot be a
    number. Matching an inbound message uses only the last ten digits, so the prefix matters for SENDING."""
    only = digits(raw)
    if len(only) == 10:
        return "+521" + only
    if 11 <= len(only) <= 15:
        return "+" + only
    return None


def register(app, *, db) -> None:
    """Adds the routes. `db()` is the request's connection. The session secret was already set by `panel_api.register`."""

    # ---- the login ----

    @app.post("/login")
    def panel_login():
        body = request.get_json(silent=True) or request.form
        email = (body.get("email") or "").strip().lower()
        password = body.get("password") or ""
        if not email or not password:
            return jsonify({"success": False, "error": "Invalid credentials"}), 401
        conn = db()
        salt, ip = str(app.secret_key).encode(), login_throttle.client_ip(request)
        with conn.cursor() as cur:
            if login_throttle.is_locked(cur, salt, "email", email, MAX_FAILS, LOCK_SECONDS) or (ip and login_throttle.is_locked(cur, salt, "ip", ip, login_throttle.IP_MAX_FAILS, login_throttle.IP_LOCK_SECONDS)):
                return jsonify({"success": False, "error": "Too many attempts"}), 429   # refused before the password is checked, and nothing is written
        with conn.cursor() as cur:
            cur.execute("SELECT id, name, password_hash, is_admin FROM tenants WHERE lower(email) = %s AND active", (email,))
            door = cur.fetchone()
            person = None
            if not (door and check_password_hash(door[2], password)):
                door = None
                cur.execute("SELECT v.id, v.nombre, v.tenant_id, v.password_hash, v.es_plataforma, v.es_dueno, t.name FROM vendedores v JOIN tenants t ON t.id = v.tenant_id "
                            "WHERE lower(v.email) = %s AND v.password_hash IS NOT NULL AND v.activo AND t.active", (email,))
                person = cur.fetchone()
                if not (person and check_password_hash(person[3], password)):
                    check_password_hash(DUMMY_HASH, password)   # the same work when nothing matched
                    person = None
        if door is None and person is None:
            with conn.cursor() as cur:
                login_throttle.record_failure(cur, salt, "email", email)
                if ip:
                    login_throttle.record_failure(cur, salt, "ip", ip)
            conn.commit()
            return jsonify({"success": False, "error": "Invalid credentials"}), 401
        with conn.cursor() as cur:
            login_throttle.clear(cur, salt, "email", email)   # a good login clears the email's count, NEVER the address's
        conn.commit()
        session.clear()
        session["authenticated"] = True
        if door is not None:
            session.update(tenant_id=door[0], tenant_name=door[1], is_admin=bool(door[3]), vendedor_id=None, vendedor_nombre="", es_dueno=True)
        else:
            session.update(tenant_id=person[2], tenant_name=person[6], is_admin=bool(person[4]), vendedor_id=person[0], vendedor_nombre=person[1], es_dueno=bool(person[5]))
        return jsonify({"success": True, "tenant_name": session["tenant_name"], "is_admin": session["is_admin"]})

    @app.route("/logout", methods=["GET", "POST"])
    def panel_logout():
        session.clear()
        return jsonify({"ok": True})

    @app.get("/api/auth/check")
    def panel_auth_check():
        if not session.get("authenticated") or not session.get("tenant_id"):
            return jsonify({"authenticated": False}), 401
        tenant, viewing = effective_tenant()
        owner = ""
        with db().cursor() as cur:
            cur.execute("SELECT count(*) FROM vendedores WHERE tenant_id = %s AND activo", (tenant,))
            (active,) = cur.fetchone()
            if viewing:   # the session is still the administrator's: the greeting of the page needs the name of the person of the franchise being viewed
                cur.execute("SELECT nombre FROM vendedores WHERE tenant_id = %s AND es_dueno AND activo ORDER BY id LIMIT 1", (tenant,))
                row = cur.fetchone()
                owner = row[0] if row else ""
        mine = access(db(), tenant)                   # read from the database on every call: a switch the owner just changed is seen at once
        return jsonify({"authenticated": True, "tenant_id": session["tenant_id"], "tenant_name": session.get("tenant_name", ""), "is_admin": bool(session.get("is_admin")),
                        "bot_clientes_activo": False, "staff_activos": active, "es_dueno": bool(session.get("es_dueno")), "vendedor_nombre": session.get("vendedor_nombre", ""),
                        "vendedor_id": None if viewing else session.get("vendedor_id"),   # the panel compares it with the registrar of a sale (who may record its commission receipts); nothing of another franchise's person when an administrator is looking
                        "ver_como": {"id": tenant, "nombre": session.get("ver_como_nombre", ""), "dueno": owner} if viewing else None,
                        "restringido": staff_person() is not None,   # staff: the panel shows only their own trips unless the owner allowed more
                        "permisos": {"ver_todo": mine.see_all, "ver_comisiones": mine.see_commissions, "ver_documentos_sensibles": mine.see_sensitive_documents}})

    # ---- the team ----

    def owner_only(view):
        """Only an owner of the franchise (or its own door) manages the team; the franchise comes from the session, never from the request."""
        @wraps(view)
        def guarded(*args, **kwargs):
            if not session.get("authenticated") or not session.get("tenant_id"):
                return jsonify({"error": "Unauthorized"}), 401
            tenant, viewing = effective_tenant()
            if viewing:
                if request.method not in ("GET", "HEAD"):
                    return jsonify({"error": READ_ONLY_ERROR}), 403   # an administrator looking at another franchise's team cannot change it
            elif not session.get("es_dueno"):
                return jsonify({"error": "Forbidden"}), 403
            return view(tenant, *args, **kwargs)
        return guarded

    def member(row) -> dict:
        return {"id": row[0], "nombre": row[1], "whatsapp": row[2] or "", "email": row[3] or "", "es_dueno": bool(row[4]), "activo": bool(row[5]), "acceso_panel": bool(row[6]),
                "permisos": {"ver_todo": bool(row[7]) or bool(row[4]), "ver_comisiones": bool(row[8]) or bool(row[4]), "ver_documentos_sensibles": bool(row[9]) or bool(row[4])}}   # an owner has all three

    columns = "id, nombre, whatsapp, email, es_dueno, activo, (password_hash IS NOT NULL), can_see_all, can_see_commissions, can_see_sensitive_documents"
    PERMISSION_KEYS = {"ver_todo": "can_see_all", "ver_comisiones": "can_see_commissions", "ver_documentos_sensibles": "can_see_sensitive_documents"}

    def taken(cur, number: str, *, but: int | None = None) -> bool:
        """Another ACTIVE person, of any franchise, with that number as primary or as an extra (its last ten digits): the bot would ignore both."""
        return person_numbers.owner_of(cur, number, but_person=but) is not None

    def email_taken(cur, email: str, *, but: int | None = None) -> bool:
        """The email is how a person or an agency enters: it must name exactly one door (a franchise's, or another person's, of ANY franchise)."""
        cur.execute("SELECT 1 FROM tenants WHERE lower(email) = %s UNION ALL SELECT 1 FROM vendedores WHERE lower(email) = %s AND id IS DISTINCT FROM %s", (email, email, but))
        return cur.fetchone() is not None

    def bad_extras(email, password):
        if email and not EMAIL.match(email):
            return "Ese correo no parece un correo."
        if password and len(password) < MIN_PASSWORD:
            return f"La contraseña necesita al menos {MIN_PASSWORD} caracteres."
        if password and not email:
            return "Para darle acceso al panel hace falta su correo."
        return None

    def extension_versions(cur, tenant_id: int) -> dict:
        """Per person, the version of the extension that answered their last job (kept in the job's result since 0.9.29), when, and whether it is the newest signed one (`al_dia`; None when none is published)."""
        from staff_bot_v2 import extension_updates, portal_quotes
        newest = extension_updates.latest_version()
        cur.execute("""SELECT DISTINCT ON (vendedor_id) vendedor_id, result->>'extension', received_at FROM portal_quote_jobs
                       WHERE tenant_id = %s AND coalesce(result->>'extension', '') <> '' AND received_at IS NOT NULL ORDER BY vendedor_id, received_at DESC""", (tenant_id,))
        found = {}
        for person_id, version, seen in cur.fetchall():
            parsed = portal_quotes._version_tuple(version)
            found[person_id] = {"version": version, "visto": seen.isoformat(), "al_dia": None if parsed is None or newest is None else parsed >= newest[0]}
        return found

    @app.get("/api/crm/equipo")
    @owner_only
    def team_list(tenant_id):
        with db().cursor() as cur:
            cur.execute(f"SELECT {columns} FROM vendedores WHERE tenant_id = %s ORDER BY activo DESC, es_dueno DESC, nombre", (tenant_id,))
            people = [member(r) for r in cur.fetchall()]
            versions = extension_versions(cur, tenant_id)
            for person_ in people:
                person_["extension"] = versions.get(person_["id"])   # the version of the extension that last answered for them (None: never used it, or from before the server kept it)
            return jsonify({"equipo": people})

    ADMIN_ONLY = "Por ahora solo el administrador de la plataforma agrega o reactiva personas: pídeselo."
    ADMIN_ONLY_OWNERS = "Por ahora solo el administrador de la plataforma hace o quita dueños: pídeselo."

    def add_person(tenant_id: int, body: dict):
        """Adds a person to a franchise: the platform administrator's, from Administración (`franchise_add_person`)."""
        name = " ".join(str(body.get("nombre") or "").split())
        number = normalize_whatsapp(body.get("whatsapp"))
        email = str(body.get("email") or "").strip().lower() or None
        password = body.get("password") or None
        if len(name) < 2 or len(name) > 80:
            return jsonify({"error": "Escribe su nombre completo."}), 400
        if number is None:
            return jsonify({"error": "Ese número de WhatsApp no parece válido: escríbelo con su clave de país."}), 400
        if (problem := bad_extras(email, password)):
            return jsonify({"error": problem}), 400
        conn = db()
        with conn.cursor() as cur:
            if taken(cur, number):
                return jsonify({"error": "Ese número ya está registrado con otra persona."}), 409
            if email and email_taken(cur, email):
                return jsonify({"error": "Ese correo ya está en uso."}), 409
            cur.execute("INSERT INTO vendedores (tenant_id, nombre, whatsapp, email, password_hash, es_dueno) VALUES (%s, %s, %s, %s, %s, %s) "
                        f"RETURNING {columns}", (tenant_id, name, number, email, generate_password_hash(password) if password else None, body.get("es_dueno") is True))
            row = cur.fetchone()
        conn.commit()
        return jsonify({"persona": member(row)}), 201

    @app.post("/api/crm/equipo")
    @owner_only
    def team_add(tenant_id):
        """An owner does NOT add people for now (it costs messages and a number belongs to one person in the whole system): the administrator does, from Administración."""
        return jsonify({"error": ADMIN_ONLY}), 403

    @app.patch("/api/crm/equipo/<int:person_id>")
    @owner_only
    def team_change(tenant_id, person_id):
        body = request.get_json(silent=True) or {}
        conn = db()
        with conn.cursor() as cur:
            cur.execute("SELECT es_dueno, whatsapp, email, activo FROM vendedores WHERE id = %s AND tenant_id = %s FOR UPDATE", (person_id, tenant_id))
            found = cur.fetchone()
            if found is None:
                return jsonify({"error": "No encontrado"}), 404
            is_owner, number, stored_email, was_active = found
            sets, params = [], []
            if "es_dueno" in body:
                if not session.get("is_admin"):
                    return jsonify({"error": ADMIN_ONLY_OWNERS}), 403   # the owner role is granted like a new access: by the administrator
                if body["es_dueno"] is not True and body["es_dueno"] is not False:
                    return jsonify({"error": "Dato no válido."}), 400
                if is_owner and not body["es_dueno"] and session.get("vendedor_id") == person_id:
                    return jsonify({"error": "No te puedes quitar lo de dueño a ti mismo: pídeselo a otro dueño."}), 409
                if is_owner and not body["es_dueno"]:
                    cur.execute("SELECT count(*) FROM vendedores WHERE tenant_id = %s AND es_dueno AND activo AND id <> %s", (tenant_id, person_id))
                    (others,) = cur.fetchone()
                    if others == 0:
                        return jsonify({"error": "Tiene que quedar al menos un dueño en la franquicia."}), 409
                sets.append("es_dueno = %s")
                params.append(body["es_dueno"])
            if "activo" in body:
                if body["activo"] and not was_active and not session.get("is_admin"):
                    return jsonify({"error": ADMIN_ONLY}), 403   # bringing someone back is adding them again
                if is_owner and not body["activo"] and body.get("es_dueno") is not False:
                    return jsonify({"error": "Un dueño no se desactiva desde aquí: primero quítale lo de dueño."}), 409
                if body["activo"] and number and taken(cur, number, but=person_id):
                    return jsonify({"error": "Ese número ya está activo con otra persona."}), 409
                sets.append("activo = %s")
                params.append(bool(body["activo"]))
            if "permisos" in body:
                given = body["permisos"]
                if not isinstance(given, dict) or not given or any(key not in PERMISSION_KEYS or not isinstance(value, bool) for key, value in given.items()):
                    return jsonify({"error": "Dato no válido."}), 400
                if is_owner:
                    return jsonify({"error": "Un dueño ya ve todo: no se le configura."}), 409
                for key, value in given.items():
                    sets.append(f"{PERMISSION_KEYS[key]} = %s")
                    params.append(value)
            if "nombre" in body:
                name = " ".join(str(body["nombre"] or "").split())
                if len(name) < 2 or len(name) > 80:
                    return jsonify({"error": "Escribe su nombre completo."}), 400
                sets.append("nombre = %s")
                params.append(name)
            email = str(body["email"] or "").strip().lower() or None if "email" in body else stored_email
            password = body.get("password") or None
            if (problem := bad_extras(email if ("email" in body or password) else None, password)):
                return jsonify({"error": problem}), 400
            if "email" in body and email and email != stored_email and email_taken(cur, email, but=person_id):
                return jsonify({"error": "Ese correo ya está en uso."}), 409
            if "email" in body:
                sets.append("email = %s")
                params.append(email)
            if password:
                sets.append("password_hash = %s")
                params.append(generate_password_hash(password))
            if not sets:
                return jsonify({"error": "No hay nada que cambiar."}), 400
            cur.execute(f"UPDATE vendedores SET {', '.join(sets)} WHERE id = %s AND tenant_id = %s RETURNING {columns}", (*params, person_id, tenant_id))
            row = cur.fetchone()
        conn.commit()
        return jsonify({"persona": member(row)})

    # ---- the franchises (the platform administrator only) ----

    def platform_only(view):
        """Franchises are the platform's, not any agency's: only the administrator (the flag the session carries since the login) lists or creates them."""
        @wraps(view)
        def guarded(*args, **kwargs):
            if not session.get("authenticated") or not session.get("tenant_id"):
                return jsonify({"error": "Unauthorized"}), 401
            if not session.get("is_admin"):
                return jsonify({"error": "Forbidden"}), 403
            return view(*args, **kwargs)
        return guarded

    @app.get("/api/crm/franquicias")
    @platform_only
    def franchises_list():
        with db().cursor() as cur:
            cur.execute("SELECT t.id, t.name, t.slug, t.active, count(v.id) FILTER (WHERE v.activo), count(v.id) FILTER (WHERE v.activo AND v.es_dueno) "
                        "FROM tenants t LEFT JOIN vendedores v ON v.tenant_id = t.id GROUP BY t.id ORDER BY t.id")
            rows = cur.fetchall()
            cur.execute("SELECT id, tenant_id, nombre, COALESCE(email, ''), (password_hash IS NOT NULL) FROM vendedores WHERE activo AND es_dueno ORDER BY tenant_id, nombre")
            owners: dict[int, list] = {}
            for person_id, tenant_id, name, email, access in cur.fetchall():
                owners.setdefault(tenant_id, []).append({"id": person_id, "nombre": name, "email": email, "acceso_panel": bool(access)})
        return jsonify({"franquicias": [{"id": r[0], "nombre": r[1], "slug": r[2], "activa": bool(r[3]), "personas": r[4], "duenos": r[5], "lista_duenos": owners.get(r[0], [])} for r in rows]})

    @app.post("/api/crm/franquicias")
    @platform_only
    def franchises_create():
        """A franchise that can log in and its owner (`provision.create_franchise`): the form of the Administration page. The password is only ever sent here, never returned."""
        from staff_bot_v2 import provision
        body = request.get_json(silent=True) or {}
        try:
            tenant_id, owner_id = provision.create_franchise(
                db(), franchise=str(body.get("franquicia") or ""), email=str(body.get("email") or ""), password=str(body.get("password") or ""),
                owner=str(body.get("dueno") or ""), whatsapp=str(body.get("whatsapp") or ""), slug=(str(body["slug"]).strip() or None) if body.get("slug") else None)
        except provision.ProvisionError as error:
            db().rollback()
            text = str(error)
            if "slug" in text:
                return jsonify({"error": "Ese identificador ya existe: escribe otro."}), 409
            if "already in use" in text:
                return jsonify({"error": "Ese correo ya está en uso."}), 409
            if "already belongs" in text:
                return jsonify({"error": "Ese número ya pertenece a otra persona."}), 409
            if "password" in text:
                return jsonify({"error": f"La contraseña necesita al menos {MIN_PASSWORD} caracteres."}), 400
            if "email" in text:
                return jsonify({"error": "Ese correo no parece un correo."}), 400
            if "phone" in text:
                return jsonify({"error": "El número de WhatsApp no parece válido: escríbelo con su clave de país."}), 400
            return jsonify({"error": "Revisa los datos: el nombre de la franquicia y el de la dueña son obligatorios."}), 400
        return jsonify({"id": tenant_id, "dueno_id": owner_id}), 201

    @app.post("/api/crm/ver-como")
    @platform_only
    def view_as_start():
        """«Ver como esta franquicia» (the platform administrator only): the panel then answers about that franchise, READ ONLY (`panel_api.effective_tenant`). No log of who looks and when: Edgar's decision, 2026-10-06
        (the recommendation to keep one stands, and adding it would not change anything else)."""
        body = request.get_json(silent=True) or {}
        try:
            wanted = int(body.get("franquicia"))
        except (TypeError, ValueError):
            return jsonify({"error": "Dato no válido."}), 400
        with db().cursor() as cur:
            cur.execute("SELECT name FROM tenants WHERE id = %s", (wanted,))
            found = cur.fetchone()
        if found is None:
            return jsonify({"error": "No encontrada"}), 404
        session["ver_como"], session["ver_como_nombre"] = wanted, found[0]
        return jsonify({"ok": True, "nombre": found[0]})

    @app.delete("/api/crm/ver-como")
    @platform_only
    def view_as_stop():
        session.pop("ver_como", None)
        session.pop("ver_como_nombre", None)
        return jsonify({"ok": True})

    # ---- passwords ----

    @app.post("/api/crm/mi-contrasena")
    def change_own_password():
        """Whoever is logged in changes THEIR OWN password: a person's, or the franchise's own door's when they came in by it. The current one is asked (a left-open screen is not enough), a wrong one counts toward the same
        lock as a login, and the status of a wrong current password is 400, never 401: the panel sends a 401 to the login page. Not while viewing another franchise."""
        if not session.get("authenticated") or not session.get("tenant_id"):
            return jsonify({"error": "Unauthorized"}), 401
        if effective_tenant()[1]:
            return jsonify({"error": READ_ONLY_ERROR}), 403
        body = request.get_json(silent=True) or {}
        current, new = str(body.get("actual") or ""), str(body.get("nueva") or "")
        if len(new) < MIN_PASSWORD:
            return jsonify({"error": f"La contraseña nueva necesita al menos {MIN_PASSWORD} caracteres."}), 400
        tenant_id, person_id = session["tenant_id"], session.get("vendedor_id")
        key = f"cambio:{tenant_id}:{person_id}"
        conn = db()
        salt = str(app.secret_key).encode()
        with conn.cursor() as cur:
            if login_throttle.is_locked(cur, salt, "cambio", key, MAX_FAILS, LOCK_SECONDS):
                return jsonify({"error": "Demasiados intentos: espera unos minutos."}), 429
        with conn.cursor() as cur:
            if person_id:
                cur.execute("SELECT password_hash FROM vendedores WHERE id = %s AND tenant_id = %s AND activo", (person_id, tenant_id))
            else:
                cur.execute("SELECT password_hash FROM tenants WHERE id = %s AND active", (tenant_id,))
            row = cur.fetchone()
            if not row or not row[0] or not check_password_hash(row[0], current):
                login_throttle.record_failure(cur, salt, "cambio", key)
                conn.commit()
                return jsonify({"error": "La contraseña actual no es correcta."}), 400
            if check_password_hash(row[0], new):
                return jsonify({"error": "La contraseña nueva es igual a la actual."}), 400
            if person_id:
                cur.execute("UPDATE vendedores SET password_hash = %s WHERE id = %s AND tenant_id = %s", (generate_password_hash(new), person_id, tenant_id))
            else:
                cur.execute("UPDATE tenants SET password_hash = %s WHERE id = %s", (generate_password_hash(new), tenant_id))
        with conn.cursor() as cur:
            login_throttle.clear(cur, salt, "cambio", key)
        conn.commit()
        return jsonify({"ok": True})

    @app.post("/api/crm/franquicias/<int:franchise_id>/personas")
    @platform_only
    def franchise_add_person(franchise_id):
        """The platform administrator adds a person (staff, or an owner) to ANY franchise: the only way to add people for now."""
        with db().cursor() as cur:
            cur.execute("SELECT 1 FROM tenants WHERE id = %s", (franchise_id,))
            if cur.fetchone() is None:
                return jsonify({"error": "No encontrada"}), 404
        return add_person(franchise_id, request.get_json(silent=True) or {})

    def franchise_person(cur, franchise_id: int, person_id: int):
        cur.execute("SELECT 1 FROM vendedores WHERE id = %s AND tenant_id = %s", (person_id, franchise_id))
        return cur.fetchone() is not None

    @app.get("/api/crm/franquicias/<int:franchise_id>/personas")
    @platform_only
    def franchise_people(franchise_id):
        """The people of ANY franchise with all their numbers (document 48): what the administrator sees in Administración to add or remove a number, or to deactivate someone."""
        with db().cursor() as cur:
            cur.execute("SELECT id, nombre, es_dueno, activo, COALESCE(email, '') FROM vendedores WHERE tenant_id = %s ORDER BY activo DESC, es_dueno DESC, nombre", (franchise_id,))
            rows = cur.fetchall()
            people = [{"id": i, "nombre": n, "es_dueno": bool(d), "activo": bool(a), "email": e, "numeros": person_numbers.numbers_of(cur, franchise_id, i)} for i, n, d, a, e in rows]
        db().rollback()
        return jsonify({"personas": people})

    def number_problem(error: person_numbers.NumberProblem):
        db().rollback()
        text = str(error)
        return jsonify({"error": text}), (409 if "otra persona" in text or "ya es de" in text or "único" in text or "ya no está" in text else 404)

    @app.post("/api/crm/franquicias/<int:franchise_id>/personas/<int:person_id>/numeros")
    @platform_only
    def franchise_add_number(franchise_id, person_id):
        """Another WhatsApp number for the same person (document 48): the bot answers that number as that person. The platform administrator only; a number belongs to one person in the whole system."""
        number = normalize_whatsapp((request.get_json(silent=True) or {}).get("whatsapp"))
        if number is None:
            return jsonify({"error": "Ese número de WhatsApp no parece válido: escríbelo con su clave de país."}), 400
        conn = db()
        try:
            with conn.cursor() as cur:
                person_numbers.add_number(cur, franchise_id, person_id, number)
                numbers = person_numbers.numbers_of(cur, franchise_id, person_id)
        except person_numbers.NumberProblem as error:
            return number_problem(error)
        conn.commit()
        return jsonify({"numeros": numbers}), 201

    @app.delete("/api/crm/franquicias/<int:franchise_id>/personas/<int:person_id>/numeros/<number_id>")
    @platform_only
    def franchise_remove_number(franchise_id, person_id, number_id):
        """Takes a number away from a person: an extra by its id, or «principal» (the oldest extra then becomes the primary). The last number of a person stays: deactivate the person instead."""
        if number_id != "principal" and not number_id.isdigit():
            return jsonify({"error": "Dato no válido."}), 400
        conn = db()
        try:
            with conn.cursor() as cur:
                person_numbers.remove_number(cur, franchise_id, person_id, None if number_id == "principal" else int(number_id))
                numbers = person_numbers.numbers_of(cur, franchise_id, person_id)
        except person_numbers.NumberProblem as error:
            return number_problem(error)
        conn.commit()
        return jsonify({"numeros": numbers})

    @app.post("/api/crm/franquicias/<int:franchise_id>/personas/<int:person_id>/activo")
    @platform_only
    def franchise_set_active(franchise_id, person_id):
        """Deactivates or reactivates a person of ANY franchise (the bot and the panel stop answering them, or start again). The last active owner of a franchise stays; a person comes back only if none of their numbers
        was taken meanwhile by someone else."""
        body = request.get_json(silent=True) or {}
        if body.get("activo") is not True and body.get("activo") is not False:
            return jsonify({"error": "Dato no válido."}), 400
        conn = db()
        with conn.cursor() as cur:
            cur.execute("SELECT es_dueno, activo FROM vendedores WHERE id = %s AND tenant_id = %s FOR UPDATE", (person_id, franchise_id))
            found = cur.fetchone()
            if found is None:
                return jsonify({"error": "No encontrado"}), 404
            is_owner, was_active = found
            if body["activo"] is False and is_owner and was_active:
                cur.execute("SELECT count(*) FROM vendedores WHERE tenant_id = %s AND es_dueno AND activo AND id <> %s", (franchise_id, person_id))
                if cur.fetchone()[0] == 0:
                    return jsonify({"error": "Tiene que quedar al menos un dueño activo en la franquicia."}), 409
            if body["activo"] is True and not was_active:
                for held in person_numbers.numbers_of(cur, franchise_id, person_id):
                    if person_numbers.owner_of(cur, held["whatsapp"], but_person=person_id) is not None:
                        return jsonify({"error": f"El número {held['whatsapp']} ya está activo con otra persona."}), 409
            cur.execute("UPDATE vendedores SET activo = %s WHERE id = %s AND tenant_id = %s", (body["activo"], person_id, franchise_id))
        conn.commit()
        return jsonify({"ok": True, "activo": body["activo"]})

    @app.patch("/api/crm/franquicias/<int:franchise_id>/personas/<int:person_id>")
    @platform_only
    def franchise_reset_owner_password(franchise_id, person_id):
        """The platform administrator sets a new password for an OWNER of a franchise (the way back when the owners lost theirs; a franchise has no login of its own to fall back on). Gives the email too when the owner has none.
        Never returned; the owner is told it and changes it from «Mi contraseña»."""
        body = request.get_json(silent=True) or {}
        password = str(body.get("password") or "")
        email = str(body.get("email") or "").strip().lower() or None
        if email and not EMAIL.match(email):
            return jsonify({"error": "Ese correo no parece un correo."}), 400
        if len(password) < MIN_PASSWORD:
            return jsonify({"error": f"La contraseña necesita al menos {MIN_PASSWORD} caracteres."}), 400
        conn = db()
        with conn.cursor() as cur:
            cur.execute("SELECT email FROM vendedores WHERE id = %s AND tenant_id = %s AND es_dueno AND activo FOR UPDATE", (person_id, franchise_id))
            found = cur.fetchone()
            if found is None:
                conn.rollback()
                return jsonify({"error": "No encontrado"}), 404
            stored = found[0]
            if not stored and not email:
                conn.rollback()
                return jsonify({"error": "Para darle acceso al panel hace falta su correo."}), 400
            if email and email != stored and email_taken(cur, email, but=person_id):
                conn.rollback()
                return jsonify({"error": "Ese correo ya está en uso."}), 409
            cur.execute("UPDATE vendedores SET password_hash = %s, email = COALESCE(%s, email) WHERE id = %s AND tenant_id = %s", (generate_password_hash(password), email, person_id, franchise_id))
        conn.commit()
        return jsonify({"ok": True})
