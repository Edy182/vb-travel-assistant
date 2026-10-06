# Panel login, franchises and the team, from the staff bot (2026-10-06)

**Decision (Edgar):** the old app and its database are retired. There must be ONE place for franchises and people: the staff bot's database. Until now the login, the franchises and each person's panel access lived in the old app; the staff bot only read
the session cookie it made, and a franchise or a person created there did not exist for the bot (it holds its own copy of `tenants` and `vendedores`, made once with `copy-franchises`). Creating a franchise would have meant writing
in both databases with the same ids. With the old app out, that stops being needed.

## What is built (this change)

- **`panel_auth.py`** (the staff bot's web service): `POST /login`, `GET /logout`, `GET /api/auth/check` (the same two doors and the same answer shape the panel already reads), and the team: `GET/POST /api/crm/equipo`, `PATCH /api/crm/equipo/<id>`
  (only an owner of the franchise, or the franchise's own door). A new person's number is saved for sending (`+521` and ten digits, or `+` and the digits given), found by the bot by its last ten digits, and refused if ANY active person of ANY franchise has it.
  Deactivating closes both doors (WhatsApp and panel); an owner is not deactivated from here. **Owner or plain staff (2026-10-06, Edgar):** a person is added as an owner (`es_dueno`: sees and edits everything and manages the team) or as staff (the default); an owner can be made or unmade from the page; one active owner always remains, nobody unmakes themselves, and an owner is deactivated only after losing the role. Giving the role asks to confirm.
- **The panel:** a page **Equipo** (owners only, in the menu) to add, deactivate and reactivate people; `useSesion` knows `es_dueno`.
- **`provision`** (run on the worker with `python -m staff_bot_v2.service ...`): `create-franchise` (a franchise that can log in plus its owner: this is how a franchise is born now) and `set-panel-access` (a person's own login, and `--platform` for the
  administrator). The password comes from `PANEL_PASSWORD` in the environment, never from the command line. The person logins of the old database were NOT copied, so they come back this way.

## Switching over, in order (nothing changes until the last step)

1. Deploy the staff bot and the panel (both are additive).
2. On the worker, give each person who uses the panel their login: `PANEL_PASSWORD=... python -m staff_bot_v2.service set-panel-access --whatsapp ... --email ... [--platform]`. The franchises' own doors keep working (their hashes were copied).
3. On the panel (Vercel) set `PANEL_AUTH=staffbot` (`STAFF_BOT_URL` is already set). From then the login, the check and the logout go to the staff bot.
4. Log in, check, and only then retire the old server and remove the old pages (Pendientes, Historial, Métricas, Errores, Transcripciones, the supplier search).

**Rollback:** remove `PANEL_AUTH`; the old login is where it was. A cookie made by either service is read by both (the same signing secret).

## Best practice, and where it is not met

Checked against the [OWASP Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html) (page opened 2026-10-06): the answer to a failed login is generic («Invalid credentials»: the same for a wrong password, an unknown email and a
deactivated person); the failure counter belongs to the ACCOUNT (the email), not to the address; the processing is the same whatever the user (a dummy hash is checked when the email is unknown); the lock is a threshold, a window and a duration
(`MAX_FAILS` 5, `LOCK_SECONDS` 300). **Not met, on record:** (1) OWASP calls a password under 15 characters weak without a second factor; the minimum here is 8 (`MIN_PASSWORD`), the same order as before: a decision for Edgar. (2) The lock is per process (the web
service runs two) and lost on a restart, so the real limit is a bit higher. (3) A lock per email lets someone lock an agency's door for five minutes by failing five times: the price of not locking by address, because the panel's server is the one that calls.
(4) No second factor. (5) The panel's cookie lifetime and flags are the old app's (`SameSite=Lax`).

## Limits

A person cannot belong to two franchises (a number must match one person, or the bot ignores it). The group of franchises (the «agency» that gathers several) and the combined view are NOT built: each partner is a franchise of their own, with total
separation, and the group would only label them. Franchise creation is by command (`create-franchise`), not by a form in the panel: that is the next step, on top of this.

## Retired from the panel (2026-10-06, Edgar: the old bot for clients and its server are not used)

**Removed:** the pages Pendientes, Historial, Métricas, Errores and Transcripciones, the old quote cards and form, the HotelDO refresh button, the sound notifications (they polled the old server) and the «Chat web» section of the menu; the Monitor keeps only its Staff Bot view; the Administration page no longer manages the old server's franchises (Twilio and supplier credentials): it lists the franchises of this database and creates one with its owner (`GET/POST /api/crm/franquicias`, platform administrator only, `provision.create_franchise`). All of it stays in the git history.
**Reconnecting the bot for clients** needs the old server and its database, which are NOT deleted: the server is paused (not removed) and the database kept, backed up, for some weeks before it is dropped. Which WhatsApp number that bot used must be checked before it is turned on again so that it does not clash with the staff's.
**Not done:** switching off the old server and deleting its database (after the new login has been used for some days); deactivating a franchise from the panel (the bot does not look at `tenants.active`, so it would only close the panel: it needs its own design).

## «Ver como esta franquicia» (2026-10-06, Edgar: the two developers may see a franchise's board; no log)

The platform administrator has a «Ver como» button per franchise in Administración: from then the panel answers about THAT franchise (`panel_api.effective_tenant`), **read only** (every non-GET of the panel and of the team returns 403 while viewing), with a banner and an «Salir» button; a new login starts clean. `POST/DELETE /api/crm/ver-como`, administrator only. **No record of who looked and when (Edgar's decision); the recommendation to keep one stands** (the franchise could then be told when its board was looked at), and adding it later changes nothing else. **Say it to the partner before it is used:** the reason to separate franchises was that partners do not want to see each other's sales, and this lets the platform's two administrators see hers; it should be in the agreement and in the privacy notice (an observation, not legal advice). The Monitor (what a franchise's people write to the bot) was already visible to the administrator.

## Passwords (2026-10-06, Edgar: each person picks their own; no email codes yet)

**Built.** (1) **Mi contraseña** (`POST /api/crm/mi-contrasena`, a page and a menu item for everyone): the current one is asked, the new one needs 8 characters and must differ; a wrong current one counts toward the same lock as a login (and answers 400, never 401, because the panel sends a 401 to the login). It changes the person's own password, or the franchise's own door's when they came in by it; not while viewing another franchise. (2) **The owner sets a person's password** from Equipo («Contraseña», the PATCH that already existed; it asks the person's email if they have none): the owner tells it privately and the person changes it in «Mi contraseña». (3) **The platform administrator sets a franchise door's password** from Administración (`PATCH /api/crm/franquicias/<id>`): the way back when an owner lost every password.
**Declared deviations from what was said:** the person is NOT forced to change the temporary password on entering (that needs a column and a gate in the panel's shell; it is asked in the text and not enforced), and a changed password does not close the sessions already open (the cookie cannot be revoked from the server: it lasts until it expires). **Not built, on purpose:** «olvidé mi contraseña» by email (needs a mail service, a verified domain and a review of the codes; a code by WhatsApp is the better fit when there are many franchises: it needs a Meta-approved template). The minimum stays at 8 characters (OWASP says 15 without a second factor: Edgar's decision, still open).
