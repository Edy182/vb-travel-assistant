# 54. Portal links in the panel (2026-10-25)

**What.** A row of buttons above the supplier directory (`/dashboard/proveedores`): one per web portal the team opens every day (HotelDO, Travel Inn, Xiinbal, Euromundo, Expedia TAAP, Azabache...). Edgar asked for it in his notes of 2026-10-25 and chose, between a fixed list and a list per franchise, **each franchise captures its own**: the addresses are the agency's (HotelDO's carries the agency code), and a fixed list would be wrong for every franchise but one.

**Where.** Table `portal_links` (`tenant_id`, `name`, `url`, `position`), created by `schema.py` like every other table (idempotent, so a worker boot creates it: deploy the worker first). Module `panel_links.py`; routes `GET/POST /api/crm/portales`, `PATCH/DELETE /api/crm/portales/<id>` in `panel_api.py`; component `portales-de-proveedores.tsx`.

**Defaults (Edgar, 2026-10-25: «esos links van a venir por default en cada franquicia»).** A franchise is born with 16 links (`panel_links.DEFAULT_LINKS`, from the spreadsheet of Polaris's team, without «HotelDO + Despegar», «Compranet», «SAF VENTAS», «Magnicharters» and «AOL Xcaret» by his word; EUROMUNDO is the public page `https://www.euromundo.com.mx/`), inserted by `provision.create_franchise` inside the same transaction as the franchise and its owner. Each franchise has its own copy and can change it. The two franchises that existed on 2026-10-25 (ids 1 and 3, both named «Viajes Bumeran Polaris») got the same 18 by a one-off script through `add_link`, and the same day EUROMUNDO was changed and Magnicharters and AOL Xcaret removed in both through `update_link` and `delete_link` (16 each); `seed_franchise` (a test helper) does not add them. HotelDO's default is the generic page: the real portal's address carries the agency's code, so each franchise should replace it.

**Who.** Everyone in the franchise sees the buttons; only an owner (or the franchise's own door) adds, changes or removes (`owners_only`; staff gets 403 even if the page were forced). An administrator viewing another franchise only looks (the existing read-only rule of `needs_session`).

**Not the bot.** The bot does not read or write this table and the read-only role of the query subgraph has no grant on it (tested). No model, no WhatsApp.

## What is checked before an address is stored (`clean_url`)

An address typed by a person ends up as a link other people click, so the server decides, not the form:

- only `http` and `https` (`javascript:`, `data:`, `vbscript:`, `file:` and `ftp:` are refused);
- a host with a dot (a bare word like «Compranet», which was in Edgar's own spreadsheet without an address, is not a page);
- no spaces or control characters, no user or password inside the address (it would be shown to the whole team);
- at most 500 characters; a missing scheme is added (`www.salonnefertaritravel.com/#/login` becomes `https://...`);
- names: 1 to 60 characters, unique per franchise whatever the case (two names may share an address: «HOTEL DO» and «HotelDO + Despegar» are the same page);
- at most 60 links per franchise.

The panel opens them in a new tab with `rel="noopener noreferrer"`.

## Declared limits

- No reordering: the list is in the order the links were added (Edgar's spreadsheet order is kept by adding in that order).
- No bulk import yet: 21 links by hand are tedious; the first franchise's list can be loaded once by the owner of the database, with Edgar's approval (it is a write to production).
- The addresses are not checked for being alive (a portal that is down, or that needs the person's session, still opens whatever the portal shows).
- A deleted link is gone (no history): it is a convenience list, not a business fact.
