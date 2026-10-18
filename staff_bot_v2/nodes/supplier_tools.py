# -*- coding: utf-8 -*-
"""The supplier directory's data layer (document 12, request 11): no model, no graph. What `supplier_flow` calls to read and write suppliers and their contact people.

- **Phones are stored in E.164, Mexico as the default region** (`normalize_phone`, with Google's `phonenumbers`: `parse` with a default region, then `is_valid_number`, then
  `format_number(..., E164)`: https://github.com/daviddrysdale/python-phonenumbers). A number that is not valid is NOT stored: the person is asked. One habit is handled by us: the
  old mobile prefix (`+52 1 55...`, no longer valid since 2019) is dropped when what remains is a valid number.
- **Deleting marks, it never removes** (decision 5): `deleted_at`. Uniqueness is the database's, with a PARTIAL unique index on the active rows (`idx_suppliers_active_name`,
  `idx_supplier_contacts_active_phone`), never a check in code: a check in code races, and a plain unique index would forbid re-adding a name that was deleted (the article this follows:
  https://dev.to/mrakdon/why-soft-delete-can-backfire-on-data-consistency-4epl). Every read here filters `deleted_at IS NULL`.
- **Every write is one transaction** with its history row, the row locked and, for a delete, the version compared (the same guarantees as the other subgraphs). `commit=False` is for the
  shared confirmation, which commits together with marking the proposal executed.
- **Operations keep the names** (decision 5): they hold `supplier_name` and `contact_name` copies, so soft-deleting never changes what a registered sale says.

Nothing in this file imports `langgraph` or `langchain`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import phonenumbers
import psycopg

from staff_bot_v2.nodes.resolve_supplier import directory_entry, normalize_supplier_name
from staff_bot_v2.operation_data import proper_name

DEFAULT_REGION = "MX"
EMAIL_SHAPE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_NAME = 120


class SupplierConflict(Exception):
    """What was asked can no longer be written (it moved, was deleted, would duplicate another). The message is the reason in the person's words; nothing was written."""


def normalize_phone(raw: str | None) -> str | None:
    """The number in E.164, or None if it is not a valid one (never a guess)."""
    if not raw or not raw.strip():
        return None
    try:
        number = phonenumbers.parse(raw.strip(), DEFAULT_REGION)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(number):
        national = str(number.national_number)
        if number.country_code == 52 and len(national) == 11 and national.startswith("1"):   # +52 1 55 1234 5678: the mobile prefix Mexico dropped in 2019
            number = phonenumbers.parse(national[1:], DEFAULT_REGION)
            if phonenumbers.is_valid_number(number):
                return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
        return None
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def valid_email(raw: str | None) -> str | None:
    """The address as typed (lower case) if it has the shape of one; it is not checked to exist."""
    value = (raw or "").strip().lower()
    return value if EMAIL_SHAPE.match(value) else None


@dataclass(frozen=True)
class ContactRow:
    id: int
    name: str
    phone: str | None
    email: str | None


@dataclass(frozen=True)
class SupplierRow:
    id: int
    name: str
    version: int
    contacts: tuple[ContactRow, ...] = ()


@dataclass(frozen=True)
class NewContact:
    name: str
    phone: str | None = None   # already E.164
    email: str | None = None


@dataclass
class Saved:
    """What a write did, for the sentence that reports it."""
    supplier_id: int
    supplier: str
    added: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)   # a contact whose phone is already on the supplier


def _history(cur, tenant_id: int, salesperson_id: int, entity: str, entity_id: int, action: str, *, field_name: str | None = None, before: str | None = None, after: str | None = None,
             proposal_id: int | None = None) -> None:
    cur.execute("INSERT INTO history (tenant_id, vendedor_id, entity, entity_id, action, field, before, after, proposal_id, status) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'ok')",
                (tenant_id, salesperson_id, entity, entity_id, action, field_name, before, after, proposal_id))


def load_supplier(conn, tenant_id: int, supplier_id: int) -> SupplierRow | None:
    """An ACTIVE supplier of the franchise with its active contacts, or None."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, name, version FROM suppliers WHERE id = %s AND tenant_id = %s AND deleted_at IS NULL", (supplier_id, tenant_id))
        row = cur.fetchone()
        if row is None:
            return None
        cur.execute("SELECT id, name, phone_e164, email FROM supplier_contacts WHERE supplier_id = %s AND tenant_id = %s AND deleted_at IS NULL ORDER BY id", (supplier_id, tenant_id))
        contacts = tuple(ContactRow(*c) for c in cur.fetchall())
    return SupplierRow(row[0], row[1], row[2], contacts)


def find_contacts(supplier: SupplierRow, name: str | None) -> list[ContactRow]:
    """The supplier's contacts that the name points to: the exact (normalized) one if there is one, else those that contain it (or are contained, "Pedro" for "Pedro Ruiz")."""
    wanted = normalize_supplier_name(name)
    if not wanted:
        return []
    exact = [c for c in supplier.contacts if normalize_supplier_name(c.name) == wanted]
    if exact:
        return exact
    return [c for c in supplier.contacts if wanted in normalize_supplier_name(c.name) or normalize_supplier_name(c.name) in wanted]


def usage_count(conn, tenant_id: int, *, supplier_id: int | None = None, contact_id: int | None = None) -> int:
    """How many operations (of any status) are filed under the supplier or the contact: what a delete tells the person (rule 5)."""
    column, value = ("supplier_id", supplier_id) if supplier_id is not None else ("contact_id", contact_id)
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM operations WHERE tenant_id = %s AND {column} = %s", (tenant_id, value))
        return cur.fetchone()[0]


def _insert_contacts(cur, tenant_id: int, salesperson_id: int, supplier_id: int, contacts: list[NewContact], saved: Saved, proposal_id: int | None = None) -> None:
    for contact in contacts:
        written = (proper_name(contact.name) or "")[:MAX_NAME]
        if contact.phone:   # the same phone twice on one supplier is the same person: said, not duplicated
            cur.execute("SELECT 1 FROM supplier_contacts WHERE tenant_id = %s AND supplier_id = %s AND phone_e164 = %s AND deleted_at IS NULL", (tenant_id, supplier_id, contact.phone))
            if cur.fetchone():
                saved.skipped.append(written)
                continue
        cur.execute("INSERT INTO supplier_contacts (tenant_id, supplier_id, name, phone_e164, email) VALUES (%s, %s, %s, %s, %s) RETURNING id",
                    (tenant_id, supplier_id, written, contact.phone, contact.email))
        contact_id = cur.fetchone()[0]
        _history(cur, tenant_id, salesperson_id, "contact", contact_id, "contact_added", after=written, proposal_id=proposal_id)
        saved.added.append(written)


def create_supplier(conn, tenant_id: int, salesperson_id: int, name: str, contacts: list[NewContact], *, commit: bool = True) -> Saved:
    """A new supplier, with the contacts that came with it (rule 3: it may have none). The unique name is the database's: a duplicate raises `SupplierConflict`."""
    clean = (proper_name(name) or "")[:MAX_NAME]
    try:
        with conn.cursor() as cur:
            if directory_entry(cur, tenant_id, clean) is not None:   # «HotelDO» is «Hotel Do»: the compact key, not only the exact normalized name
                raise SupplierConflict("ya hay un proveedor con ese nombre")
            cur.execute("INSERT INTO suppliers (tenant_id, name, normalized_name) VALUES (%s, %s, %s) RETURNING id", (tenant_id, clean, normalize_supplier_name(clean)))
            supplier_id = cur.fetchone()[0]
            _history(cur, tenant_id, salesperson_id, "supplier", supplier_id, "supplier_added", after=clean)
            saved = Saved(supplier_id, clean)
            _insert_contacts(cur, tenant_id, salesperson_id, supplier_id, contacts, saved)
        if commit:
            conn.commit()
    except psycopg.errors.UniqueViolation as error:
        conn.rollback()
        raise SupplierConflict("ya hay un proveedor con ese nombre") from error
    except Exception:
        conn.rollback()
        raise
    return saved


def add_contacts(conn, tenant_id: int, salesperson_id: int, supplier_id: int, contacts: list[NewContact], *, commit: bool = True) -> Saved:
    """Contacts onto an existing supplier (the row locked, so a delete that races does not leave a contact on a deleted supplier)."""
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name FROM suppliers WHERE id = %s AND tenant_id = %s AND deleted_at IS NULL FOR UPDATE", (supplier_id, tenant_id))
            row = cur.fetchone()
            if row is None:
                raise SupplierConflict("ese proveedor ya no está en el directorio")
            saved = Saved(supplier_id, row[0])
            _insert_contacts(cur, tenant_id, salesperson_id, supplier_id, contacts, saved)
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return saved


def rename_supplier(conn, tenant_id: int, salesperson_id: int, supplier_id: int, new_name: str, *, commit: bool = True) -> tuple[str, str]:
    """(before, after). Operations already registered keep the old name (decision 7). The new name must not be another active supplier's: the database says so."""
    clean = (proper_name(new_name) or "")[:MAX_NAME]
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT name FROM suppliers WHERE id = %s AND tenant_id = %s AND deleted_at IS NULL FOR UPDATE", (supplier_id, tenant_id))
            row = cur.fetchone()
            if row is None:
                raise SupplierConflict("ese proveedor ya no está en el directorio")
            other = directory_entry(cur, tenant_id, clean)
            if other is not None and other[0] != supplier_id:
                raise SupplierConflict("ya hay otro proveedor con ese nombre")
            cur.execute("UPDATE suppliers SET name = %s, normalized_name = %s, version = version + 1, updated_at = now() WHERE id = %s AND tenant_id = %s",
                        (clean, normalize_supplier_name(clean), supplier_id, tenant_id))
            _history(cur, tenant_id, salesperson_id, "supplier", supplier_id, "supplier_renamed", field_name="name", before=row[0], after=clean)
        if commit:
            conn.commit()
    except psycopg.errors.UniqueViolation as error:
        conn.rollback()
        raise SupplierConflict("ya hay otro proveedor con ese nombre") from error
    except Exception:
        conn.rollback()
        raise
    return row[0], clean


CONTACT_FIELDS = {"name": "name", "phone": "phone_e164", "email": "email"}


def change_contact(conn, tenant_id: int, salesperson_id: int, contact_id: int, field_name: str, value: str, *, commit: bool = True) -> tuple[str, str | None, str]:
    """(the contact's name, what it was, what it is). `value` is already normalized (E.164 phone, an email with its shape, a name). A contact always keeps a name; the check that it keeps a
    phone or an email is the table's."""
    column = CONTACT_FIELDS[field_name]
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT name, {column}, supplier_id FROM supplier_contacts WHERE id = %s AND tenant_id = %s AND deleted_at IS NULL FOR UPDATE", (contact_id, tenant_id))
            row = cur.fetchone()
            if row is None:
                raise SupplierConflict("ese contacto ya no está en el directorio")
            cur.execute(f"UPDATE supplier_contacts SET {column} = %s, updated_at = now() WHERE id = %s AND tenant_id = %s", (value, contact_id, tenant_id))
            _history(cur, tenant_id, salesperson_id, "contact", contact_id, "contact_changed", field_name=field_name, before=row[1], after=value)
        if commit:
            conn.commit()
    except psycopg.errors.UniqueViolation as error:
        conn.rollback()
        raise SupplierConflict("ese teléfono ya está en otro contacto de ese proveedor") from error
    except Exception:
        conn.rollback()
        raise
    return row[0], row[1], value


@dataclass(frozen=True)
class Deleted:
    supplier_id: int
    supplier: str
    contact: str | None
    operations: int          # how many operations mention it (they keep the names)


def delete_supplier(conn, tenant_id: int, salesperson_id: int, is_owner: bool, *, supplier_id: int, contact_id: int | None = None, version_read: int | None = None,
                    proposal_id: int | None = None, commit: bool = True) -> Deleted:
    """Rule 5, decision 5: marks the supplier (or just one contact) as deleted. The row is locked and the version compared: a supplier that changed since the question is not deleted.
    Deleting a supplier hides its contacts with it (they are read through the supplier); the operations keep the names."""
    try:
        with conn.cursor() as cur:
            if not is_owner:
                raise SupplierConflict("borrar del directorio lo hace el dueño de la franquicia")
            cur.execute("SELECT name, version FROM suppliers WHERE id = %s AND tenant_id = %s AND deleted_at IS NULL FOR UPDATE", (supplier_id, tenant_id))
            row = cur.fetchone()
            if row is None:
                raise SupplierConflict("ese proveedor ya no está en el directorio")
            if version_read is not None and row[1] != version_read:
                raise SupplierConflict("ese proveedor cambió mientras confirmabas")
            if contact_id is None:
                cur.execute("UPDATE suppliers SET deleted_at = now(), version = version + 1, updated_at = now() WHERE id = %s AND tenant_id = %s", (supplier_id, tenant_id))
                _history(cur, tenant_id, salesperson_id, "supplier", supplier_id, "supplier_deleted", before=row[0], proposal_id=proposal_id)
                result = Deleted(supplier_id, row[0], None, usage_count_in(cur, tenant_id, supplier_id=supplier_id))
            else:
                cur.execute("SELECT name FROM supplier_contacts WHERE id = %s AND supplier_id = %s AND tenant_id = %s AND deleted_at IS NULL FOR UPDATE", (contact_id, supplier_id, tenant_id))
                contact = cur.fetchone()
                if contact is None:
                    raise SupplierConflict("ese contacto ya no está en el directorio")
                cur.execute("UPDATE supplier_contacts SET deleted_at = now(), updated_at = now() WHERE id = %s AND tenant_id = %s", (contact_id, tenant_id))
                cur.execute("UPDATE suppliers SET version = version + 1, updated_at = now() WHERE id = %s AND tenant_id = %s", (supplier_id, tenant_id))
                _history(cur, tenant_id, salesperson_id, "contact", contact_id, "contact_deleted", before=contact[0], proposal_id=proposal_id)
                result = Deleted(supplier_id, row[0], contact[0], usage_count_in(cur, tenant_id, contact_id=contact_id))
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    return result


def usage_count_in(cur, tenant_id: int, *, supplier_id: int | None = None, contact_id: int | None = None) -> int:
    column, value = ("supplier_id", supplier_id) if supplier_id is not None else ("contact_id", contact_id)
    cur.execute(f"SELECT count(*) FROM operations WHERE tenant_id = %s AND {column} = %s", (tenant_id, value))
    return cur.fetchone()[0]


__all__ = ["CONTACT_FIELDS", "ContactRow", "Deleted", "NewContact", "Saved", "SupplierConflict", "SupplierRow", "add_contacts", "change_contact", "create_supplier", "delete_supplier",
           "find_contacts", "load_supplier", "normalize_phone", "rename_supplier", "usage_count", "valid_email"]
