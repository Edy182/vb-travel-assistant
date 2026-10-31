# 56 — Publishing the extension in a store (so Orion updates it by itself)

**Why (2026-10-31):** Firefox updates the extension from our server (`update_url`), but Orion only compares each extension with the version in the Chrome or the Firefox **web store** (its own help page, «Automatic Extension Updates»); ours is in neither, so Orion's toggle never sees a new version. **Not confirmed:** that Orion for **iPhone** has the automatic-update option at all (users report it does not; the help page describes the desktop menu). The store listing is the only thing that could make it work there; test it with one real update before promising anything.

## What only Edgar can do
1. A Chrome Web Store developer account (one-time USD 5, a Google account, identity check): https://chrome.google.com/webstore/devconsole
2. Upload `browser_assistant/dist/voyage-assistant-chrome.zip` (build it with `python browser_assistant/build.py` on the version to publish) as a new item, **Visibility: Unlisted** (installable by link, not searchable).
3. Fill the form with the text below, submit for review (days). Every later version is a new upload and a new review.
4. Give the store link to the agents who use Orion; installing from it is what lets Orion follow the store's versions.

## Text for the form
**Name:** Voyage Assistant. **Category:** Productivity.
**Single purpose:** On the travel agency's own HotelDO portal, when the agent follows a link from Voyage, the extension runs that search or quotation in the agent's own logged-in browser and sends the result back to Voyage.
**Short description (132 chars max):** Voyage Assistant lets your agency's Voyage bot read HotelDO results in your own logged-in browser and quote on WhatsApp.
**Detailed description:** The agent asks Voyage (on WhatsApp) for a quotation; Voyage sends a one-tap link; the extension opens the agency's HotelDO page in the agent's own browser, reads the options or creates HotelDO's own quotation, and sends the result to Voyage, which answers on WhatsApp. It only acts on the HotelDO portal (`*.e-agencias.com`) and only for a link made by Voyage; it never buys anything, never presses HotelDO's own «Comprar» of the checkout, and never enters the agent's HotelDO password.

**Permission justifications**
- `storage`: keeps the job being followed (its steps and queue) while the portal changes page.
- `clipboardWrite`: copies a message for the agent when a result could not be sent to Voyage.
- `sidePanel`: the panel where the agent sees the state of a search (Chrome).
- Host `https://*.e-agencias.com/*`: HotelDO's portals (each agency has its own subdomain); the pages the extension reads and walks.
- Host `https://staff-bot-web-production.up.railway.app/*`: Voyage's server, where the result is sent (only to the route of the job the link came from, with the link's own token).
- **Remote code:** none. All code is in the package.

**Data use (privacy tab):** collects *website content* (the hotel, flight and price options read from the portal page) and *search terms* (the trip the agent asked for: destination, dates, travellers); used only to answer the agent's own request; not sold, not used for ads or credit decisions; sent only to Voyage's server.

**Privacy policy:** the store requires a public URL. There is none yet: write a one-page policy on the product's site with the paragraph above plus who to contact, before submitting.

## What is different on Chrome/Orion
The Chrome build (Manifest V3) has no audio in its service worker, so the soft tone that keeps a phone's browser awake during a walk (document 55) is Firefox's only. On an iPhone this matters: iOS suspends a background page harder than Android, so the agent may have to keep the screen open while it runs. Not tested.
