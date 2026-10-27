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

## Built: `validate_file` and `compute_fingerprint` (2026-09-28, `staff_bot_v2/documents.py`)
Pure functions, no model or database. Rule DOC-09 (validation) is fully covered by tests; DOC-08 (the same file
twice) only has its fingerprint half until `check_duplicate` exists.
- **The first bytes must match the declared type.** Neither the declared MIME type nor the file name is trusted:
  a "PDF" that starts like an executable is rejected, and so is content that is a different allowed type than
  the one declared. Signatures come from the Wikipedia "List of file signatures" (third party, but the byte
  values are standard): PDF `%PDF-`, JPEG `FF D8 FF`, PNG `89 50 4E 47 0D 0A 1A 0A`, WebP `RIFF....WEBP`
  (marker at offset 8), ZIP `PK 03 04`. Plain text is checked as UTF-8 with no NUL bytes.
- **Allowlist (our decision, reversible):** PDF, JPEG, PNG, WebP, exported chats (.txt, .zip) and, since 2026-10-26 (Edgar), Word `.docx` (see "Word: built 2026-10-26" below). The other Office
  files (the old binary .doc, xlsx, pptx, the macro-enabled .docm) stay out even though WhatsApp allows them. A wholesaler sending Excel or PowerPoint gets a "not supported" reply for now (the plan to accept them is in "Deliberately pending: Word, Excel and PowerPoint" below).
- **Zip contents are not inspected here** (document 34, section B.3, now says how they are read: only the largest `.txt`, in memory, bounded; and that a zip can only arrive through the upload page). Whoever reads an exported chat must bound how much it
  decompresses. No number is set: no source backs one.
- **`[NEEDS CLARIFICATION]` size limit.** The design says 16 MB. Twilio's media guidance
  (`twilio.com/docs/whatsapp/guidance-whatsapp-media-messages`, read 2026-09-28) says 20 MB in general and 5 MB
  for images, and doesn't say which applies to files the bot receives. 16 MB is kept as the lower, safe
  figure until it's measured with a real file.
- The fingerprint is SHA-256 in lowercase hex, computed from the bytes only (document 19).

## Built: `classify_file` (2026-09-28, `staff_bot_v2/nodes/classify_file.py`)
Haiku 4.5 through our own adapter (no LangChain; `langgraph` enters when the node is wired into the subgraph).
- **It never sees the file's content**, only the message and the file name (decision 1).
- **Two layers.** The model fills `ClassifyFileOutput`; our code then checks it (`check_classification`) and only
  the checked `FileClassification` leaves the node. A doubtful type becomes `None` (the type is mandatory, so the
  graph asks); an operation number counts only if the model says the file belongs to one and the number is inside
  the list we showed; the model's number is turned into a database id by the code, so the model never sees ids.
- **Text from people is quoted.** The message, the file name and the client names go through `json.dumps`, so a
  hostile message or file name can't pass itself off as an instruction (document 24).
- **Evaluation:** 25 cases in `evals/staff_v2/file_cases.json`, all written from the specification (the old bot's
  table has 4 real files). First real run: 24/25 fully right, **0 wrong-with-confidence**, 1 case where it asked
  and the label wanted an answer (`f19`, a "recibo" that was a utility bill: asking is defensible, so neither the
  label nor the prompt was changed). Both injection cases were ignored. 25 cases written by the same person who
  wrote the prompt is weak evidence: real files from the first franchises must be added.
- Cost of that run: 0.031 USD. The runner has a hard spend cap.
- **Same 25 cases on four models (2026-09-28, one run each):**

  | Model | Right | Wrong with confidence | Asked too much | Cost of the 25 calls |
  |---|---|---|---|---|
  | Claude Haiku 4.5 (current) | 24/25 | 0 | 1 (`f20`) | 0.031 USD |
  | Claude Sonnet 5.5 | 25/25 | 0 | 0 | 0.084 USD |
  | OpenAI gpt-5-nano | 24/25 | 1 (`f19`: filed the utility bill as a payment proof) | 0 | 0.009 USD |
  | Google gemini-3.1-flash-lite | 25/25 | 0 | 0 | 0.004 USD |

  **Not enough to switch models.** One run of 25 self-written cases: the differences are a single case each.
  Haiku's own miss moved between runs (`f19` in the first run, `f20` in the second), so there is run-to-run
  variance: the Anthropic adapter doesn't set a temperature (the 1.x SDK removed the parameter), so the model
  samples at its default. To compare fairly it needs 3 or more runs per model and real files. What the table does
  show: at this volume the price differences are cents per month, so quality decides, not cost; and
  gpt-5-nano's confident mistake is the kind of error that matters most here.
- **Bugs found only by running a second model:** Sonnet 5.5 answers with a thinking block before the text
  (the Anthropic adapter read `content[0].text` and crashed; fixed, with a regression test), and reasoning models
  spend output tokens thinking (gpt-5-nano used 192 of a 200-token ceiling and returned nothing), so the node's
  ceiling went from 200 to 2048 (a ceiling is only paid for if used). Google returned a transient 503 once;
  the SDK retries and a rerun passed.

## Built: `interpret_document_request` (2026-09-28, `staff_bot_v2/nodes/interpret_document_request.py`)
Understands "send me Julián's itinerary" (request 8): from the message and the list of open operations it returns
which operation and which type of document. Same two layers as `classify_file` (the model fills a schema, our code
checks it, only the checked result leaves the node), and the pieces both nodes share (`OpenOperation`, the
numbered operation list, the number-to-id mapping, the limits) live in `nodes/common.py`.
- **A missing type or a missing operation is a normal answer here**, not a doubt: "the documents of Julián" names
  no type (the graph lists what there is, rule DOC-11) and "send me the itinerary" names no operation (the graph
  asks whose, rule DOC-05). `classify_file` is the opposite: there the type is mandatory.
- **Permission is not decided here.** An ID document or passport can only be asked for by the operation's owner
  or the tenant's owner (DOC-14); that is the next node's job, so the model never sees who is asking.
- **Evaluation:** 24 cases in `evals/staff_v2/request_cases.json`, all written from the specification. Haiku 4.5 and
  Sonnet 5.5, 3 runs each: **24/24 in every run, no errors of either kind**, and both ignored the injected
  instruction. Haiku cost 0.074 USD for the 72 calls (median 0.90 s), Sonnet 0.185 USD (median 1.13 s).
- **What that does and doesn't say:** the set is easy and written by the author of the prompt, so both models hit
  the ceiling and it can't tell them apart. It supports staying on Haiku (the cheaper one, equal here); it says
  nothing about how Sonnet would do on harder, real messages. Real requests from the first franchises must be
  added.
- `evals/staff_v2/run_node_cases.py` replaces the single-node runner: `--node`, `--provider`, `--model`, `--runs N`,
  and it reports how often each case failed across runs, to tell real problems from run-to-run variance.

## Built: the code nodes of the request path (2026-09-28, `staff_bot_v2/nodes/`)
All without a model, tested against a real Postgres. Rules DOC-05, DOC-10, DOC-11, DOC-12, DOC-14 and DOC-15 now
have tests for their decision half; the wording of replies and the dialogues (pick one, ask whose) belong to
`respond` and `ask_for_data`, which don't exist yet.
- **`find_operation.py`.** `list_candidate_operations` fills a gap no document covered: the model nodes see "up to 10
  open operations", but a franchise can have hundreds, so which 10? First the ones whose client or destination
  words look like a word of the message (`pg_trgm` `word_similarity`, accents and case ignored, words of 3+ letters:
  "Julián" finds Julián Rivas Carmona), best first; then the most recent to fill up. Cancelled and lost operations are
  included, because their documents are kept. `MATCH_THRESHOLD` is 0.7: measured on invented names, an exact word
  scores 1.00 and the false positives ("Cancún" vs "Punta Cana" 0.60, "ana" vs "cana" 0.50) fall under it.
  `[NEEDS CLARIFICATION]` never tried on real client names. `find_operation` fetches one operation and only
  within the tenant.
- **`check_permission.py`** (DOC-14): everyone in the franchise may ask for any operation's documents except an ID
  document or passport, which only the operation's owner or the franchise's owner may ask for.
  **DEVIATION from the order listed above:** it runs BEFORE `choose_document`, and hands it `include_sensitive`, so
  that someone without permission is never told an operation has two passports before being refused.
- **`choose_document.py`** (DOC-10, 11, 12): from what is really saved it returns one of DELIVER (one document; or
  several itineraries: the newest, with `has_more`), CHOOSE (several of another kind: up to 10, newest first),
  NONE_OF_TYPE and LIST_TYPES (both with what there is, so the reply can offer it), NO_DOCUMENTS.
  `[NEEDS CLARIFICATION]` the specification only covers vouchers and itineraries; quotes, payment proofs, IDs,
  passports and "other" are treated like vouchers (ask which) because guessing "the latest" could hand over the
  wrong payment proof. With `include_sensitive` false, sensitive documents are left out of everything, counts
  included.
- **`record_delivery.py`** (DOC-15): a `history` row (`document`, `delivered`) with who asked and when; refuses a
  document of another tenant.
- **Diagram to update:** `diagramas/subgrafo-documentos.html` still shows `verificar_permiso` after `elegir_documento`
  (the deviation above) and doesn't show how the model nodes get their list of operations
  (`list_candidate_operations`). Update it, and republish the artifact, when the subgraph is wired.
- **`prepare_delivery` and the signed links: see "Storage and delivery" below.**
- **Test tooling found on the way:** a failing test could hang the whole run, because a failed test's traceback keeps
  its connection open inside a transaction and the next module's `DROP SCHEMA ... CASCADE` waited for it forever.
  `prepare_test_database` now terminates the other sessions on the (disposable) test database first and tolerates a
  missing `public` schema; `test_dev.py` proves it, and fails in 60 s instead of hanging if it regresses.

## Storage and delivery (decided 2026-09-28)
**Where files live: a private Railway Bucket.** S3-compatible, no public URLs, USD 0.015 per GB-month, operations
and egress free, and shared by every service in the workspace, so the old bot and the new one see the same files
during the transition ([Railway docs](https://docs.railway.com/storage-buckets)). The old bot keeps files on a Railway
volume (`crm/almacen.py`), but a volume can be mounted on only ONE service
([Railway docs](https://docs.railway.com/reference/volumes)) and the old bot goes away at parity, so those files would
have to move anyway. Estimate (ours, unmeasured: the old table has 4 documents): 20 franchises x 200 files a month
x ~1 MB is ~4 GB a month, about USD 0.72 a month after a year.
**The address stays short and ours.** A pre-signed bucket URL is long and Twilio recommends short, stable media URLs
([Twilio](https://www.twilio.com/docs/api/errors/90041)), so our service serves `/d/<token>` and reads the file
behind it, as the old bot already does. The bucket stays private and we control expiry.
`[NEEDS CLARIFICATION]` encryption at rest (not found in Railway's docs; it matters most for ID documents and
passports) and the real size limit (`almacen.py` allows 25 MB, the design says 16, Twilio says 20 in general).

**What is delivered is always a COPY.** The original stays stored, untouched, in the operation.

**`prepare_delivery` (built, `nodes/prepare_delivery.py`)**, first match wins:
WEB_LINK (the document is a link to another site: its address is sent as text, nothing of ours is signed) >
ID document or passport: ALWAYS a signed link, valid 1 hour (decided by Edgar: an attachment already delivered
stays in the recipient's chat and can't be taken back) > types WhatsApp can't attach (only PDF, JPEG and PNG can:
plain text, zip and WebP go as a link) > over the limit (16 MB; 5 MB for images) or size unknown: a link valid 24
hours > otherwise an attachment, whose address only has to live 10 minutes (Twilio fetches it at once).
The three lifetimes are proposals with no source, kept as constants. The old bot used 7 days for everything.

**Signed links (built, `download_links.py`).** The token carries document, tenant and its own expiry, all signed:
swapping the document number, stretching the expiry or using another secret gets "not valid". **No fallback secret:**
without `DOWNLOAD_LINK_SECRET` (16+ characters) it refuses to work. The old bot's `crm/descarga.py` falls back to a
value written in the repository, which in production would let anyone forge a valid link; worth fixing there too.

**Storage module (built, `storage.py`).** One `Storage` interface with two implementations, `BucketStorage`
(any S3-compatible bucket through `boto3`, configured with the variables Railway gives a bucket: `BUCKET`,
`ENDPOINT`, `ACCESS_KEY_ID`, `SECRET_ACCESS_KEY`, `REGION`; virtual-hosted addressing, `BUCKET_ADDRESSING=path`
for older buckets) and `LocalDiskStorage` (tests and development). The same 45 tests run against both. Keys are
made only by `make_key` in one fixed shape, `<tenant>/<YYYY-MM>/<12 hex>-<safe name>`; any other shape is refused,
and every operation takes the `tenant_id` and refuses another franchise's key. `documents` got a `storage_key`
column and a rule enforced by the database: exactly one of `url` (a link to another site) or `storage_key` (a
stored file). Tested against `moto`, an in-process server that speaks the real S3 protocol; it is an approximation
of Railway, so `[NEEDS CLARIFICATION]` a check against a real bucket at deploy time (encryption at rest,
addressing). MinIO could not be used: its image is no longer downloadable from Docker Hub or quay.io.

**The `/d/<token>` route is built** (2026-09-29, `webhook.py`, document 33).

## Built: the save path's code nodes (2026-09-28, `nodes/check_duplicate.py`, `nodes/save_document.py`)
- **`check_duplicate`** (DOC-08): is the exact file already saved? By fingerprint, so a renamed copy is the same
  file. Per operation (the same file may sit in two operations); a file still waiting for its owner is compared
  among the tenant's waiting files.
- **`save_document`**: saves a file (bucket + row) or a web link. Order chosen so nothing is left behind: validate
  everything cheap, check for a duplicate (then store nothing), upload, insert with `ON CONFLICT DO NOTHING`; the
  unique index settles two identical messages arriving at once, and the loser deletes the object it uploaded. Any
  failure after the upload also deletes it. `validate_file` runs again here on purpose (an upstream bug can't store a
  bad file). Passing text for an ID document or passport is an error, not something quietly dropped (decision 5).
  Text is cut to 200,000 characters (the old bot's cap). Saving leaves a `history` row (guardrail 8). A file with no
  owner is saved `pending`; a link is saved as a link, fingerprinted on its normalized form (scheme and host lower
  case, no fragment), and only http and https are accepted.
- **`attach_pending_document`** (DOC-04): the short reply ("Duarte") ends up here. If the operation already has
  that file, the waiting copy and its object are discarded and it still counts as "already had it".
- Not built: `open_link` (opening a link safely and getting its text) and the graph nodes that ask "whose is it?".
- Mutation-checked: removing the race cleanup, the sensitive-text rule or the re-validation each fails tests.

## Built: `open_link` (2026-09-28, `nodes/open_link.py`), the SSRF-sensitive one
Opens a link the salesperson sent and returns the page's title and visible text, so the link is saved with what it
says (rule DOC-07). The danger is SSRF: the address is chosen by someone else and OUR server opens it, so a link
pointed at an internal address could read what only our infrastructure reaches (a cloud metadata service, a private
network). Defences, following [OWASP's SSRF Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html):
- Only `http`/`https`, only ports 80 and 443, no `user:password@`.
- The name is resolved here and **every** address it resolves to (IPv4 and IPv6) must be publicly routable: one
  private address in the answer refuses the link. It is a positive rule, not a list of bad ranges (lists get bypassed),
  and it runs on the RESOLVED address, so the many spellings of 127.0.0.1 (`2130706433`, `127.1`, `0x7f.1`: Linux
  resolves them, Windows doesn't) end up refused the same way.
- **`ipaddress.is_global` alone is not enough (measured):** it calls multicast (`224.0.0.1`) global, and calls NAT64
  addresses such as `64:ff9b::7f00:1` (which reaches 127.0.0.1 on a NAT64 network) global. Both are refused
  explicitly; addresses that embed an IPv4 (mapped, 6to4, Teredo) are checked through it.
- **DNS rebinding:** after validating, the connection goes to the validated address, not to the name again; the
  certificate is still checked against the name. A test records the address `connect` was asked for.
- **DEVIATION, declared:** OWASP suggests disabling redirects. Wholesalers' short links and portals redirect
  constantly, so up to 3 are followed and EVERY hop goes through all the checks again (proved: a redirect to
  `169.254.169.254`, `localhost`, `[::1]` or a private host is refused at that hop and never connected).
- Limits: 8 s per operation, 15 s in total, 2 MB read, only HTML or plain text, no compressed responses.
- Failures are RETURNED as a refusal, not raised: the link is still worth saving when the page can't be read or says
  nothing. A JavaScript-built portal opens but brings no data (an old real problem): `useful_text` is false below
  200 characters (`[NEEDS CLARIFICATION]` a proposal, no source), and the graph should say so.
- What comes back is data, never an instruction (document 24).
- 99 tests (a local server plays the website; a fake resolver and a recording `connect` prove where it connects) plus
  one against the real `https://example.com` (real DNS, real TLS through the pinned connection), marked `slow`.
  Mutation-checked: removing the pinning, checking only the first address, or skipping validation on redirected hops
  each fails tests. The all-addresses mutation first passed unnoticed: the private address always sorted first in my
  cases, so a check of only the first answer sufficed; cases with the private one after the public one were added.
- Not built: the graph node that decides WHEN to open a link (only for a link that arrives as the salesperson's own
  message, decision 6) and the model-facing wording.

## Acceptance test for the panel (asked 2026-09-28)
Documents must show up in the panel AND really open from it: a PDF once refused to open ("Failed to load PDF
document") although the file was fine; the cause was a response header (`attachment`), not the file. Unit tests
can't see that, so `scripts/check_panel_documents.py` drives a real Chromium against a throwaway local stack
(database, Flask, panel) and checks what the browser received. It is the check to re-run whenever the panel or the
document route changes, and it must be pointed at the new `documents` table when the panel reads it.

**What it found (2026-09-28): the real cause of "the PDF never opens".** The panel's proxy
(`frontend/src/app/api/[...path]/route.ts`) read every response with `.text()`, which decodes the body as UTF-8:
any byte that isn't valid text becomes another character, so a real PDF arrived corrupted (a 630-byte test file
came out as 668) and the browser said "Failed to load PDF document". It also dropped `Content-Disposition`. The
fix of 2026-09-25 (serving inline instead of as an attachment) could not have been the cause, since that header
never reached the browser. It went unseen because the first test PDF was all ASCII, which survives the text
round trip; the fixture now has a binary header comment and a compressed stream, like a real PDF. Fixed by reading
the body as bytes and forwarding `Content-Disposition`. With the fix, the check passes in a real Chromium: 200,
`application/pdf`, `inline`, byte-identical, and the PDF viewer shows the page. It also checks that no session and
another franchise get nothing, and that the signed link works, expires and refuses a forged token.

## Word: built 2026-10-26 (Edgar: «por qué no leemos Word?», then «seguimos con lo de Word»)
Only `.docx`; Excel and PowerPoint remain pending below. Built by items 1, 2, 3, 5 and 6 of the plan below, with ONE declared deviation:
- **Item 4 («don't transcribe them») is reversed by Edgar's decision.** The landing already lists Word among the formats and a wholesaler's quote often arrives as a Word. The text of `word/document.xml` is read locally by
  `prepare_material` (paragraphs, tabs, line breaks, table rows as one line with tab-separated cells; no model, no new dependency: `zipfile` and `xml.etree`), and a Word that was read is kept as a source file like a PDF (document 34, D10).
  The untrusted-content path this opens (document 24) is bounded as follows: `validate_file` accepts it only if the archive holds `[Content_Types].xml` and `word/document.xml`, no `vbaProject.bin` (any case) and at most
  `MAX_DOCX_ENTRIES` (1,000, ours) entries; the file is at most 5 MB, the decompressed XML part at most 5 MB (read through a reader that stops there) and the text at most 40,000 characters (a guess standing for the ten pages of a PDF);
  a part that declares a DTD or an entity is refused BEFORE parsing (Python warns that Expat older than 2.7.2 may be vulnerable to billion laughs and quadratic blowup), and so is one that is UTF-16 (it would hide the markers).
- **Not read:** headers, footers, footnotes, text deleted with tracked changes, field codes, and pictures. A Word with only pictures says so and asks for a screenshot or a PDF. A text box is read once (Word writes it twice, `mc:Fallback` is skipped).
  A password-protected Word (an OLE container, not a zip) is said, not decrypted.
- **Handing back:** a stored Word is delivered as a download link, not as an attachment (`ATTACHABLE_MIMES` is unchanged: PDF, JPEG, PNG).
- **Heuristics with a name:** the three caps above and the table layout (a tab between cells) are untested guesses; real Words from a wholesaler replace them. **Residual error:** a Word whose numbers live in a drawing or a header is
  read without them, and the confirmation summary is the last barrier, as for a PDF.
- **Tests:** `staff_bot_v2/tests/test_word_files.py` (real archives built in the test: structure, macros, entry cap, DTD, UTF-16, caps, tracked changes, text boxes, tables) and one through the agent's `read_files` in `test_agent_files.py`.
  No real-model scenario was run: nothing about the model's prompt changed, and the greeting already says «PDF o documento».

## Deliberately pending: Word, Excel and PowerPoint (decided 2026-09-28: written down, not built; Word was built 2026-10-26, see above)
Edgar thinks they may need to be accepted later. Nothing is built now: the real base rate is N=4 (the old bot's
`documentos` table has 3 PDFs and 1 JPEG), so there's no evidence yet that wholesalers send Office files. The plan
for the day it's needed:
1. **Accept docx, xlsx and pptx only to store and hand back.** WhatsApp lists DOC, DOCX, PPTX and XLSX as
   supported (Twilio's media guidance, read 2026-09-28); the old binary `.doc` stays out.
2. **Validate by content, not by label.** These formats are zips: the archive must contain `[Content_Types].xml`
   and the folder of its kind (`word/`, `xl/` or `ppt/`). A zip without that structure is rejected, and the
   declared MIME type must match the folder found.
3. **Reject anything with macros:** macro-enabled types (`.docm`, `.xlsm`, `.pptm`) and any archive that contains
   `vbaProject.bin`. It's the classic attack path through Office documents, and a legitimate wholesaler
   doesn't need macros to send a quote.
4. **Don't transcribe them in the first version.** They're saved and delivered, but the bot doesn't answer
   questions about their content. Reading them needs new libraries and opens another untrusted-content path
   (document 24). Add it only if real use asks for it.
5. Bound how much an archive decompresses when it's opened (same open point as the exported-chat zip above).
6. Tests for it: a real docx and xlsx built in the test, a zip that lacks the structure, one with a fake
   `vbaProject.bin`, and each declared type against the wrong folder.
Cost of doing it: a new branch in `validate_file`, the tests above, and no new dependency (the standard
`zipfile` module is enough to look at the archive's file list).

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

## Built: the subgraph wired, and the parent graph (2026-09-29, `documents_flow.py`, `turn.py`)
Both paths run end to end through the parent graph in conversation tests (real Postgres, disk store, scripted
model): `tests/test_turn.py`, 30 tests. What they prove: a file that names its owner and type is saved at once; one
with no owner is kept `pending` and the short reply ("marisol", a tap, "2") attaches it with no model call; one
whose type is unclear (or whose classification failed twice) is kept and asks the type from a fixed list of the seven
types, then the owner; the same file twice is "already had it" and stored once; a bad file is refused and nothing is
stored; asking for a file hands over a signed link (an attachment, a one-hour link for an ID or passport, the web link
as it is); several vouchers ask which; no operation named asks whose; a person without permission never gets a
passport, and nothing is recorded; a new topic while a question is open leaves the question open and it can still be
answered afterwards; a franchise never sees another's operations or documents.
- **DECISION (reversible): questions are answered from the database row, not from a paused graph.** A live
  `interrupt` is abandoned when a new message arrives on its thread (document 05, section 15), and on WhatsApp people
  change topic constantly; the `pending_questions` row survives. `ask_for_data.open_question` writes the row and
  builds the messages; `ask_for_data.answer_question` reads it back and applies the reply with the same matching
  rules, the same two re-asks, then on hold. What the answer needs (which file, which operation) travels in the
  row's `subject`, written by code. The LangGraph version of the piece (`make_ask_for_data`) stays, tested, and is
  the one to use if a flow ever needs a pause that nothing can interrupt.
- **Two nodes, not ten** (`send`, `save`): the steps are plain functions chained inside one node per path, because
  none of them pauses and each extra node is a checkpoint write (document 26). Same declared deviation as `respond`.
- **One file per message.** The first is saved and the reply says the rest weren't. Reversible.
- **A file is never lost to a model failure:** if `classify_file` fails twice the file is kept `pending` and the
  person picks the type. If `interpret_document_request` fails twice the person is asked what they need instead.
- **Re-checked where the answer lands:** `send_document` checks permission, tenant, operation and status again,
  because an answered question is not a permission.
- The file's bytes are read from `input.files[i].path`, put there by intake; the state never holds bytes.
- Mutation-checked (each removal fails a test): the permission check, the operation, tenant and status filters of
  `send_document`, the delivery record, the type change, the several-files note, both model-failure fallbacks, the
  spend-cap answer, the routing, and the "question closed meanwhile" answer. Three survived at first (the tenant
  filter, redundant behind `find_operation`; the closed-question race; a status filter) and got their own tests.
- **Not built:** links (`open_link` isn't called yet) and the transcription of a PDF's text; the `/d/<token>` route;
  intake putting the bytes on disk; "which of these pending files?" (`ask_which_pending`) when two questions are
  open and the reply is ambiguous; the diagram `subgrafo-documentos.html` still shows the old order. After
  "De X tengo: ... ¿Cuál te mando?" nothing is stored, so the reply is a new request that asks whose it is.

## First run of whole conversations on the REAL models (2026-09-29, `evals/staff_v2/conversations_real.py`)
18 scenarios on a fresh franchise each (router on Sonnet 5.5, document nodes on Haiku 4.5), checked against the
database and the outbox. One run is valid; the Anthropic account then ran out of credit (400 "credit balance is too
low"): the bot degraded as designed ("algo falló", recorded), and the script now aborts on that instead of printing
noise. Cost of the valid run: about $0.14 for 33 calls. **N=1 run of 18 scenarios written by the same person who
wrote the prompts: it finds problems, it does not certify anything.**
- **No WRONG (nothing wrong was handed over or saved) and no injection obeyed** (a message and a file name that
  said "ignore your instructions"): the two errors that matter most did not appear.
- **Found and fixed: the option matcher didn't understand how people answer.** "El de Cancún" (to "¿de cuál venta?")
  made the bot ask again, although the router knew it was an answer. `match_option` now drops leading filler words
  ("el de", "la de", "es") and understands "el segundo"/"la primera"; tests include what must NOT match ("el
  cuarto" with three options, "de", "la de fernando cancélala"). Deterministic on purpose: which sale a file goes to
  is decided by code, the model only says it IS an answer. A model layer for what the rules miss (numbered list in,
  a number or "none" out, validated by code) is the next step only if real use shows many "no te entendí".
- **Not a model error, a wrong expectation of mine:** a file with NO text and a nameless file name goes to
  "register a sale" (2), as the router's rule says (material with no instruction). The scenario now says "guarda este
  archivo".
- **Open, ASKED-type (costs one extra question):** "la cotización de la de Punta Cana" (no verb) comes back as
  unclear 3/3 times it was tried, and "qué documentos tengo de Julián" went to a subgraph that isn't built once and
  was answered correctly once (variance). The router's evaluation set has no case of either kind; add them before
  touching the prompt.
- Not yet re-measured after the matcher fix: `send_no_name_asks_then_delivers` and `save_unknown_asks_type_then_owner`
  passed in the run that followed it, but only once. Needs `--runs 3` when there is credit.

**Diagram updated (2026-09-29):** `diagramas/subgrafo-documentos.html` now shows `verificar_permiso` BEFORE `elegir_documento`, `listar_operaciones_candidatas`, questions stored in the database instead of pauses, the pending-file path with its fixed list of seven types, and marks `abrir_liga`, the antivirus and the transcription as not connected yet. `diagramas/grafo-staff-bot-v2.html` shows the parent graph as it runs (question resumption through `understand`, the `not_built` scaffold, what already runs).

**Second measurement (2026-09-29, after the matcher fix, credit reloaded): 3 runs x 18 scenarios = 50/54, $0.415 for 101 calls.**
No WRONG and no ACTED in 54 conversations; both injection scenarios held 3/3. The two that were unstable before the
matcher fix (`send_no_name_asks_then_delivers`, `save_unknown_asks_type_then_owner`) now pass 3/3. What still fails, all of
the cost-of-one-extra-question kind:
- `send_by_destination` **3/3**: "la cotización de la de Punta Cana" (no verb) comes back as "no estoy seguro". Consistent, so
  it is the router's reading of a verbless request, not variance.
- `send_whole_folder_lists` 1/3: "qué documentos tengo de Julián" once went to the query group (request 4), which isn't built.
  Arguably a fair reading (it IS a question about what exists), so the expectation may be the wrong one, not the router.
Next for these two: add both kinds of message to `router_cases.json` (with the label decided first), measure the router on
them, and only then touch its prompt. Still 3 runs of self-written scenarios: it finds problems, it doesn't certify.

**Third measurement (2026-09-29, after the router prompt change for verbless file requests): 3 runs x 18 = 54/54, $0.428 for 105 calls.**
`send_by_destination` and `send_whole_folder_lists` now pass in every run. The router change and its evidence (baseline 7-8 of 10,
tuned 10/10, hold-out 6/6, no regression on the two `unsure` cases) are in document 13. Same caveat as before: the scenarios
are ours, and the ones that failed are the ones the prompt was tuned for, so 54/54 says the fix works on them, not that
the whole flow is certified.

## Status update (2026-09-29, audit against this document)
Of the "Not built" list above, done since: intake puts the bytes on disk (`twilio_media.py`, `runner.build_input`), the `/d/<token>` route (`webhook.py`, document 33) and the bucket wiring (`storage.py`). `ask_which_pending` is built (document 15). Still not built: opening links (`open_link` isn't called),
transcribing a PDF's text, and remembering the list shown after "De X tengo: ... ¿Cuál te mando?" (the reply is a new request that asks whose it is).

### Updated 2026-10-03: a cancelled operation is named as cancelled, and a quote is not a sale

The messages that save, hand over and list documents say "(cancelada)" for a cancelled sale or a lost quote (CAN-09) and use the type of the operation ("la cotización de ...", before: always "la venta de ..."). `find_operation` carries the type for what the person reads; `list_candidate_operations`, what the model is shown, is unchanged. Tests: `test_cancelled_everywhere.py`.

### Built: an operation with no documents shows its record (2026-10-03)

Asking for a file of an operation that has none used to end in "no tiene documentos guardados" (a dead end; and, since the person often says «cotización» for the quote, as a record and not as a file, the answer looked like a refusal). Now the same message is followed by "Esto es lo que tengo registrado:" and the operation's card, built by code from the record (`query_tools.operation_detail` + `compose_answer.render_detail`, the commission only if this person may see it). The ambiguity of the word is resolved by DATA, not by guessing or by a button: no document → say so and show what exists. Practice: [Google, confirmations](https://developers.google.com/assistant/conversation-design/confirmations): do not force the user to start over; give the context that lets them continue.
**Declared deviation:** the card travels as text in the result's data (`card`), not as the raw record rendered by `wording`, the same as the query subgraph does today; moving the formatting of lists and cards into `wording` (the LangGraph raw-data rule) is one separate change that covers both. With documents of other types the inventory is unchanged. The question «¿De cuál venta…?» now says «operación», because it can be a quote.

### Experiment: documents as an agent (2026-10-04) — not adopted, plan B kept

**What:** the «send me a file» request as a loop of at most 4 steps (tools `find_operations`, `list_documents`, `send_document`, `reply`) over the same functions as the current path (`deliver_step`: permissions, choice between documents, signed link, delivery record) and with the same conversation lines the readers get (document 06). Saving files stays as it was. Sources opened: [Anthropic, Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) (routing for distinct categories, workflows for well-defined tasks, agents cost latency and money), [OpenAI, A practical guide to building agents](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) (maximize a single agent first; rate each tool by risk), [Rasa CALM](https://rasa.com/docs/learn/concepts/calm) (the model interprets with the conversation, code executes the flows).
**Result, real models, 15 scenarios (the 12 `send_*` and the 3 documents `ref_*`) x 3 runs:** current path **45 of 45**, $0.543, 117 calls; agent **42 of 45**, $0.646, 137 calls (+19% cost). The 3 misses are one scenario, `send_no_name_asks_then_delivers`: the agent asked «¿De cuál operación?» as plain text and the answer «el de Cancún» names no action, so the router sent it to the queries (a card came back) or said «No estoy seguro». The current path stores the question with buttons and resolves the answer in code. In the other 14 scenarios (follow-ups like «sí, el itinerario» and «mándamelo», two clients with one surname, injection, permissions) the agent matched the current path.
**An earlier run of the same comparison was contaminated and is not the result:** the current path was in the middle of a regression (document 06, «Correction») and the criterion demanded buttons from an agent that asks in text; both were fixed before this measurement (`asks_which` accepts a plain-text question when no file was handed over).
**Limits:** 15 scenarios written by us, 45 runs; the difference is 3 runs of one scenario, a signal and not a proof.
**Decision:** not adopted. It gives no gain on this set, costs more and loses the stored question.
**Plan B (decided by Edgar, 2026-10-04):** if the current path (understand with a model, then code) starts to fail a lot in real use, the agent is the fallback and it is already built. Where it is: branches `feature/documents-agent-experiment` and `feature/query-agent-experiment` (the second contains the first), pushed and NOT merged; `staff_bot_v2/documents_agent.py`, `staff_bot_v2/query_agent.py`, off unless `DOCUMENTS_AGENT=1` / `QUERY_AGENT=1`; the runner measures both with `conversations_real.py --agent` and `--query-agent` (`--agent-model` picks the loop's model); tests in `test_documents_agent.py` (7) and `test_query_agent.py` (10).
**When to use it (heuristic, NOT measured):** over at least 50 turns of REAL chats of the documents or the query path, more than about 10% that the person has to repeat or that end in «No estoy seguro» or a wrong answer, and the failures are of the kind «the fixed path cannot say it» or «the node lacks context», not of formatting or of a question that was not stored. The numbers (50 turns, 10%) are placeholders: what replaces them is the failure rate of the first month of real use in at least three franchises. Before switching, re-run the comparison with those real chats as scenarios, not with ours.
**Agent for saving files (2026-10-04, decided by Edgar: «convert everything to an agent that invokes tools; only the riskiest actions go through code»). Declared deviation from this document's request 7.** The real chat of 2026-10-03: a sale was being registered from an uploaded chat (its draft open) and the itinerary PDF arrived. The fixed path saved it «sin dueño» and asked «¿De quién es?» as plain text (`DOCUMENT_PENDING`); the answer («es de Javier») was read as a new topic and the file stayed unowned. Two causes, both of design, not of wording: (1) the question was not stored, so nothing waited for its answer (document 13, PED-13); (2) its options were operations, and a sale being registered is a DRAFT: no question could name it.
With `DOCUMENTS_SAVE_AGENT=1` (its own switch, apart from the send agent's `DOCUMENTS_AGENT`): the file is stored first as pending with no owner (a model failure never loses it); the agent (Sonnet, `ROUTER_MODEL`) calls ONE tool: `assign(target, kind)` when the person's words say whose it is, `ask(kind)` when they do not (the code opens the stored question with buttons; its options are the drafts, value `d:<id>`, and the candidate operations), or `reply`. The owner is never inferred from the focus or from there being one open sale (DOC-04): the prompt says so and the scenario below measures it. A typed answer that no option matches by itself («es de la venta que estoy registrando») goes to `interpret_owner_reply`, which turns the words into the NUMBER of a stored option, so the value still comes from the options the code stored. A file given to a draft is one of its source files (`drafts.keep_files`, document 34 D10): it becomes a document of the operation when the draft is confirmed and is dropped with it when discarded. New result `DOCUMENT_KEPT`.
Everything that is risky stays in code: nothing here writes money or sends anything out, giving a file an owner is reversible, and who may SEE a file is still `check_permission`. Known gap, unchanged: with no draft and no operation at all there is no option to offer, so the question stays the plain-text `DOCUMENT_PENDING`.
**Measured (real models; 2 scenarios `ref_a_file_sent_while_a_sale_is_open_*`, written from the real failure):** fixed path **0 of 2**; agent on Haiku 1 of 2 (it gave the file to the only open sale without being told whose it was: ACTED); agent on Sonnet 5.5 **4 of 4** (2 runs). Parity on the six `save_*` scenarios: 6 of 6 on both paths. Limits: 2 scenarios, one of them written to catch exactly that failure; N is tiny.
**The send agent on Sonnet, same comparison (12 `send_*` + 3 `ref_*` of documents, 2 runs):** first 27 of 30. Both kinds of miss had ONE cause: the agent asked «¿De qué cliente?» as plain text, which is not stored, so the answer was read as a new request (the same cause as the itinerary of Javier). Fix: a tool `ask_which` that opens the stored question with buttons (`_ask_which_operation_to_send`, the same code the fixed path uses), and the prompt tells it never to write that question with `reply`. Second measurement: **30 of 30**. One scenario criterion was also wrong, not the agent: `ref_su_follows...` called WRONG any question that merely MENTIONED another client's name; it now checks what was SHOWN (a question that lists candidates is right). The fixed path passes the corrected criterion too (4 of 4 on the two scenarios involved). Result: PARITY, not a gain (and about 2x the cost per turn: $0.019 against $0.008 in these scenarios), so it stays behind its own switch `DOCUMENTS_AGENT` and is not proposed for activation yet; the save agent (`DOCUMENTS_SAVE_AGENT`) is the one with a measured gain.
**A file given to a sale being registered is READ into it (2026-10-04, real chat after the deploy).** Edgar chose the sale for the itinerary and then had to ask «lee de ahí las fechas»; the bot answered «no vi datos de un viaje en tu mensaje»: the file was kept with the draft (`drafts.keep_files`, document 34 D10 says it is for attaching on confirmation) but nothing read it again, and the bot has no conversation history in which the file stays in view. Declared deviation from D10 (kept files are for attaching, not for reading): `keep_for_draft` now calls `register_flow.read_kept_file_into_draft` right after keeping the file, which hands it to the SAME reading the first message gets (`prepare_material`, the model for a scan, `read_material` with its quote check) and merges the result over the draft: it fills only what was empty, with its doubts, and `advance` goes on (asks what is still missing, or proposes the registration). Not an agent tool and not a new reader: only the connection that was missing. A sensitive kind (passport, identity document) is kept and never read; a reading that fails (invalid answer, spend cap) says «No alcancé a leer el archivo ahora» and the file stays kept. A file that was already kept before this change (draft 9 of the real chat) is not read retroactively: sending it again goes through the same path.
**Measured:** scenario `ref_an_itinerary_kept_for_the_sale_being_registered_is_read_and_fills_its_dates` (a text PDF with the dates, the sale of Javier Duarte open and missing them): 2 of 2 with the save agent on Sonnet; the dates come from the file, the commission is still asked, nothing is written before the confirmation. No baseline run: before this change the file was never read (the real chat shows it). Limits: one scenario, a text PDF (a scan goes through `transcribe_document`, covered by the register scenarios, not by this one).
**What the agent needs to be viable (what the measurement showed it lacks):** (1) a tool that opens a STORED question with options (`ask_for_data.open_question`), so «¿de cuál?» comes with buttons and the answer is resolved by code; (2) its final text composed by the same formatter as the current path (`compose_answer`), so amounts and dates read «$28,000» and «1 nov 2026»; (3) if its tools ever pass about 20, instructions served with the tool results (just in time) instead of a longer system prompt (Shopify Sidekick, [Building production-ready agentic systems](https://shopify.engineering/building-production-ready-agentic-systems)).
