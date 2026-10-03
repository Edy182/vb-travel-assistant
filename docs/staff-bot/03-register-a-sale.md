# Request 2: register a sale

DRAFT taken from today's code. Edgar corrects; anything marked ¿? needs a decision from him.

## What it is
Someone on staff sends material about a trip that was already sold (or dictates the data) and the bot registers
it. There's money and a wholesaler deadline involved.

## What can be sent
PDF, screenshot, link, exported chat (.txt or .zip) or dictated text. **Updated 2026-10-02 (document 34):** Twilio does not deliver `.zip` or `.txt` over WhatsApp, so an exported chat reaches the bot only through a one-hour upload link; PDFs and images are turned into text before reading. Several consecutive messages get joined
into a burst. Not audio.

## What's required today, on three levels

**Truly required (without this it isn't registered):** client or destination. Without either one the bot
says it couldn't find which sale it's about.

**Asked once (the user can say "register it as is" and it's registered without that):**
- Primary passenger with first and last name.
- Whether it's already sold or it's a quote.
- Price.
- Commission.
- Payment due date, only if the sale is already a sale and the departure date is known.

**Optional (saved if it appears, not asked):** the client's phone, destination when there's a client,
departure and return dates, adults, children and ages, hotel and category, what's included, departure city,
cost, currency, supplier, booking number, notes.

## What the system sets on its own when registering
- Sequential folio per tenant.
- Booking date: today's date in Mexico time (not when they travel nor when it's paid).
- Sale owner: whoever registered it.
- Client: looked up by phone and, if there's none, by name; created if it doesn't exist.
- Currency: pesos if not stated. Status: "cotizada" if not stated. Destination: "Sin destino" if left empty.
- The files that originated the sale are saved as documents, with their text so they can be queried.

## Rules that already exist
- Repeat notice: same client, same destination and same departure date. It warns once.
- The user always sees "This is what I understood… shall I register it like this?" and can confirm, correct or discard.
- Only the tenant's owner can change others' sales; each person changes their own.
- Money already paid isn't captured here: payments are recorded separately, afterward.

## What has gone wrong (real history)
- Inventing data: that's why fields stay empty.
- Primary passenger with only a first name: the sale ends up orphaned and is never found again.
- Registering without money: five out of six cases were registered with an empty price when there was no gate.
- Forgotten payment due date: if it passes, the wholesaler cancels the booking and the sale is lost.
- A sale split in two because its pieces arrived separately.
- Links to JavaScript-built portals that open but bring no data.
- Hotel confused with destination.
- An itinerary from an already-closed sale read as a new sale (fixed on 25-Sep).

## Things that don't exist today and that the new design would have to decide
- Passengers and flights as structured data (today they live inside the notes).
- Supplier linked to the supplier directory and to its contact person (today it's free text).
- The quoted price kept separate from the sold price, if it changes when converting a quote.

## Questions for Edgar
1. Should price, commission and primary passenger with last name stay as "asked once," or should some
   be truly required (without them it isn't registered)?
2. Should the payment due date be required on a sale?
3. Should the supplier be required, now that there's going to be a directory?
4. What other piece of data has to exist on a sale that doesn't appear above?
5. What has happened to you with this that isn't on the "what has gone wrong" list?
