# Subgraph: documents (draft, 2026-09-26)

Requests 7 (save a file to a sale or quote) and 8 (ask for a file back). Diagram and
tables: artifact "Documents subgraph". Edgar's confirmation is pending on what's marked as a proposal.

## Structure
- **Save (7):** `validate_file` (allowlist, the file's real signature, 16 MB maximum), `open_link`
  (if it's a link), `compute_fingerprint`, `classify_file` (model), `find_operation`, `check_duplicate`,
  `save_document` and `transcribe_document` (model, in the background).
- **Request (8):** `interpret_request` (model), `find_operation`, `choose_document`, `check_permission`,
  `prepare_delivery` and `record_delivery`.
- Three model nodes. The rest is code, reads or pauses. Saving a document asks for no confirmation;
  delivering it is a read, but leaves a record.

## Decisions
1. **The model doesn't see the content when classifying.** `classify_file` only reads the message and the file
   name, because the content could be an ID document or a passport. If the type is doubtful, it
   asks. WhatsApp fills the message with the file name when nothing is typed.
2. **File without an owner = pending document in the database, with no operation.** The graph state only stores the
   reference. The short reply ("Duarte") connects it without resending.
3. **Delivery by signed link with an expiry** when the file exceeds WhatsApp's limit (16 MB per
   file, one per message). Never permanent links.
4. **Type validation by real signature, allowlist and maximum size.** Support: general guides on secure
   file upload (not a bot-specific source).
5. **ID document and passport:** they're saved, not transcribed, not read in queries, and only requested by the
   owner of that operation or the franchise owner. Every delivery is recorded.
6. **`open_link` only fires for a link that arrives as the salesperson's own message** (decision from
   document 24, untrusted content). A link that appears inside the text of a chat exported by a
   client isn't opened on its own: `read_material` (document 06) stores it as plain text inside the material, and if
   it needs to be looked up the salesperson forwards it themselves as a message. This prevents the bot from following a link
   nobody at the franchise decided to open.

## Deliberately pending: antivirus
Scanning every file with antivirus is what secure-upload guides recommend. **It isn't implemented in
the first version.** Reason: every file is sent by the franchise's own staff, not the public, and
adding the scan adds a new service to maintain. **It gets revisited** when the first of these happens:
a franchise starts receiving files from end clients without going through its staff, or a
real malicious file shows up. No franchise count is set: we found no source backing one,
and the risk depends on who sends the files, not on how many franchises there are. Until
then the mitigation is type and size validation and storing outside any public path.

## Rules from the requests that it applies
- Request 7: saves directly if the message or the name names the operation; if not, it asks "whose is
  it?" and keeps the file; with two matches, it asks which; the PDF's text is saved except
  ID document and passport; links are saved with the page's text; the same file twice
  answers "already had it".
- The document type is mandatory: itinerary, quote, voucher, payment proof,
  ID document, passport or other.
- Request 8: it's sent as a file or a link; if there's none of that type it says so; with several vouchers it asks
  which; for the itinerary it sends the most recent and notes it.
- Deleting documents doesn't go through WhatsApp.
