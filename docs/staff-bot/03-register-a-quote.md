# Request 1: register a quote

DRAFT taken from today's code. Edgar corrects; anything marked ¿? needs a decision from him.

## What it is
Someone on staff sends material about something not yet sold and the bot registers it
to follow up on it. Today the bot doesn't distinguish quote from sale as requests: it's a
sale with the status "cotizada".

## What can be sent
PDF, screenshot, link, exported chat (.txt or .zip) or dictated text. **Updated 2026-10-02 (document 34):** Twilio does not deliver `.zip` or `.txt` over WhatsApp, so an exported chat reaches the bot only through a one-hour upload link; PDFs and images are turned into text before reading. Several consecutive messages
get joined into a single burst (12 s wait with files, 4 s with text). Not audio.

## What data the bot tries to extract (twenty fields, almost all can stay empty)
- Client: name, phone.
- Trip: destination, departure date, return date, adults, children and their ages, hotel, hotel
  category, what's included, departure city.
- Money: price, cost, commission, currency.
- Supplier, booking number, document type, status, notes, payment due date.
Underlying rule: if a piece of data doesn't appear, it's left empty; it's never invented.

## What it requires today before registering
It asks once, in a single sentence, and if the user says "register it as is" it registers it without that:
primary passenger with first and last name, whether it's a quote or a sale, price and commission. The payment due
date is only asked if it's already a sale and the departure date is known.
- ¿? For a quote, is commission still requested, or is the minimum client and destination?
- ¿? What's the minimum without which it isn't worth registering?

## Rules that already exist
- Repeat notice: same client (by phone or by name), same destination and same departure
  date. It warns once.
- The user always sees "This is what I understood… shall I register it like this?" and can confirm, correct or discard.
- With no client or destination there's nothing to register.

## What has gone wrong (real history)
- Inventing data: that's why fields stay empty.
- Primary passenger with only a first name: the sale ends up orphaned, never found again.
- Two pieces of the same sale arriving together ended up as two sales: hence the burst.
- Links to JavaScript-built portals that open but bring no data.
- Hotel confused with destination.
- An itinerary from an already-closed sale was read as a new quote (fixed on 25-Sep).
- Very long chats: trimmed to the last 150 thousand characters.

## Questions for Edgar
1. What's the minimum for a quote?
2. Does a quote need followup (an expiry date, an automatic reminder)? Ties into request 10 (reminders).
3. What has happened to you with this that isn't on the list above?
