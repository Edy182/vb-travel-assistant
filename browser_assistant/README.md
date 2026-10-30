# Voyage browser assistant (prototype)

A Chrome extension that runs a HotelDO search **in the agent's own browser, with the agent's own login**, reads the results the portal serves, and turns them into a client-ready quote message with the agent's margin.

Prototype scope: it answers one question — does HotelDO serve real results when the search is driven from a logged-in, human browser? Nothing leaves the computer: there is no Voyage server call, only the portal's own traffic.

## One-tap link (no panel, no server)

`https://<agency>.e-agencias.com/#v=<token>` carries a search in its fragment (the fragment is never sent to the portal). Opened in the agent's logged-in browser, the extension resolves the city, goes to the results, reads the cards and shows them in a panel over the page (`overlay.js`) with the client message and a copy button. If the session has expired, the job waits in storage on the login page and continues on the first portal page after the person signs in. Each search is started by a person tapping a link; nothing is clicked for them.

- `make_link.py` builds a link for a test; the Voyage server will build them later and the bot will send them over WhatsApp.
- The token is untrusted input: `parseJobFragment` rebuilds it field by field (mode, 2-60 char destination, ISO dates up to 60 nights, 1-8 adults, up to 6 child ages) and refuses anything else. A link can only trigger a search on the agent's own account.
- Not verified: that WhatsApp opens the link in Firefox and not in its own viewer; that the portal does not drop the fragment before `job.js` (document_start) stores it; that Android keeps the page alive for the ~10 s the read takes if the person leaves Firefox right away.

## What it does

1. The agent opens their HotelDO portal (`https://<agency>.e-agencias.com`) and logs in, captcha included, by hand.
2. Click the extension icon: a side panel opens. Choose hotel-only or package, destination, dates, travellers.
3. The runner (`runner.js`) asks the content script in the portal tab (`content.js` + `page_scripts.js`, declared in the manifest) to resolve the destination with the portal's own suggestions call, opens the results URL in the **active tab**, and asks it to wait for the cards, scroll the list (fixed 1 s pauses, stops when nothing new loads) and read them. Only content scripts, tab messaging and storage are used: Mozilla does not document `scripting` for Firefox for Android.
4. Pick up to a few options, set the margin, copy the WhatsApp text.

## What it deliberately does not do

- No mouse-move simulation, no randomised delays, no "warm-up" navigation, no captcha handling. The old server-side scraper had a warm-up to look less like a bot; it is not reused here.
- If the portal asks for a verification or shows no results, it stops and says so. A verification is solved by the person, in the tab.
- It runs only on `*.e-agencias.com` and only reads the tab the agent has active.

## Install for a test

`python browser_assistant/build.py` writes `dist/voyage-assistant-chrome.zip` and `dist/voyage-assistant-firefox.zip`.

**Chrome (computer)** — `chrome://extensions` → *Developer mode* → *Load unpacked* → this folder (its `manifest.json` is Chrome's, Manifest V3). The icon opens a side panel that runs the search itself while it stays open.

**Firefox on the computer (quick check of the Firefox build)** — `about:debugging#/runtime/this-firefox` → *Load Temporary Add-on* → pick `dist/voyage-assistant-firefox.zip`. The icon opens a popup; the search runs in the background page and the popup follows it through `storage.local`.

**Firefox for Android (phone)** — Firefox Release does not install unsigned extensions. Sign `dist/voyage-assistant-firefox.zip` on addons.mozilla.org as *unlisted* ("On your own"; free, automatic), download the `.xpi`, open the phone's Firefox → *Settings* → *About Firefox* → tap the logo five times → *Install extension from file* (per Mozilla's "install self-distributed" page; not verified on the current Android release). On the phone: log in to the portal, menu → *Request desktop site*, open the extension from the Add-ons item of the menu.

Then, on any of them: open the portal, log in, leave that tab active, fill the form, *Buscar*. If something looks wrong, *Copiar diagnóstico* copies the raw results (no cookies, no credentials).

Use a dedicated sub-account for the first tests: if the portal flags automation, only that account is affected.

## Tests

- `node --test browser_assistant/test/lib.test.js` — URL building, margin, message text.
- `node --test browser_assistant/test/runner.test.js` — the runner against a fake WebExtension API (host check, URLs, errors, retries).
- `python -m pytest browser_assistant/test/test_page_scripts.py` — the reader, in headless Chromium, against synthetic pages shaped like the live cards (hotel-only, package, flight header).
- `node --test browser_assistant/test/link.test.js` — the link token: round trip, validation, URLs.
- `python -m pytest browser_assistant/test/test_link_flow.py` — the one-tap link end to end in real Chromium (Chrome build): search, results overlay, a login in the middle, an invalid link.
- `python -m pytest browser_assistant/test/test_extension_loads.py` — the Chrome build loaded for real in Chromium: the manifest injects the content script into a faked portal page and both requests are answered. Not covered: the Firefox build (no Firefox here) and anything on a phone.

## Known limits and open questions

- First real run (2026-10-28, hotel-only, Cancún, 21 results, no verification) showed the old scraper's selectors had drifted; the reader now uses the classes seen on the live cards. It has been checked against two real cards, not against a full list.
- Price on the card (agency mode): "Desde" = base price, "Tu Comisión" = the agency's commission, "Final cliente" = base + commission, for the whole stay and all travellers, taxes included. The panel quotes "Final cliente" by default, or base + the agent's own margin.
- "Desde" means the cheapest room of that hotel: the final price depends on the room the client picks. The message says "Total desde".
- A hotel card with no plan tag leaves the plan empty; whether that means room only is not confirmed.
- Packages (inspected 2026-10-28 on a MEX→Cancún search): the cards use the same price classes but quote **per person** ("Precio final por persona", taxes and charges included), so the reader tags them `price_basis: per_person` and the message says "por persona". The portal's own total for two people differs by a peso from per-person × 2 because of rounding.
- Packages: flight legs are not on the list cards. The portal shows them in a header block for the selected combination (airline in the logo's alt text, times, stops, three baggage lines per leg), also repeated on the hotel's detail page. The reader takes that header block and the message offers it as "referencia del portal". Not verified: whether the flight is the same for every hotel in the list; the panel asks the agent to confirm it applies to the hotel the client picks.
- Seen on 2026-10-28 (Aeroméxico MEX→CUN): both legs include only a backpack/personal item, no carry-on and no checked bag; the message repeats what the portal says.
- Mozilla's validator requires `data_collection_permissions` for new add-ons (since 2025-11-03). The prototype declares `required: ["none"]` because nothing leaves the device. When the server job queue exists the declaration must change to the categories it sends (and the privacy notice with it).
- Firefox for Android is untested: unknown whether the content script, the non-persistent background page and the popup behave as the docs suggest, and whether the mobile portal (even in desktop mode) serves the same markup.
- Hotel-only and packages take one results page; "Ver más" buttons are not clicked.
- Whether HotelDO's protection tolerates this is exactly what the test measures. If it blocks, the next step is to ask HotelDO to authorise the agent or give an API, not to work around the block.
- Next steps if the test works: a job queue so the bot can request a search and the open browser picks it up (needs a server change, to be approved separately), and one extension per portal.

## Signing and updating the Firefox build without doing it by hand (2026-10-28)

`python browser_assistant/sign_firefox.py` builds the Firefox zip, uploads it to addons.mozilla.org as an **unlisted** version (self-distributed, never in the store), waits for Mozilla's signature, downloads the signed `.xpi` into `staff_bot_v2/extension_signed/` and rewrites `extension_signed/updates.json`. Commit those two files and deploy `staff-bot-web`: it serves them at `/extension/updates.json` and `/extension/voyage-assistant-<version>.xpi`, and every Firefox that has the extension installed asks that address (the manifest's `gecko.update_url`) about once a day and updates itself.

- **Credentials:** an API key and secret from https://addons.mozilla.org/en-US/developers/addon/api/key/ , in the environment or in the project's `.env` as `AMO_JWT_ISSUER` and `AMO_JWT_SECRET`. Never printed, never committed.
- **Every version is signed once:** raise `version` in both manifests before signing again (the script says so when Mozilla answers 409).
- **The first signed build that has `update_url` (0.9.2) must be installed by hand once**; from then on the updates arrive by themselves. An installed copy keeps the `update_url` it was installed with.
- **Not verified:** whether Firefox for Android updates an extension installed from a file by the hidden menu (the Extension Workshop page does not say); the signing script itself has been tested only on its pure parts (token, upload body, update manifest) and never against Mozilla, because it needs the API key.
- Chrome has no equivalent here: it is reloaded by hand (the store's unlisted publication would update it by itself: $5 once and a review of a few days).
