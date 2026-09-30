# Button and list limits on Twilio (2026-09-28)

Document 21, slice 0, task 9: "verify Twilio's docs for button and list limits and how
a tapped button reaches the webhook, before starting slice 1." No new code -- this is what was needed
to confirm (or correct) what `staff_bot_v2/contracts.py` already assumed.

## Buttons (`twilio/quick-reply`)
- **Maximum 3 buttons** in an in-session message (no template approved by Meta) -- a different and
  smaller limit than a template's (up to 10). `ask_for_data` and `confirm_before_writing` send in-session,
  so the real limit for them is 3, not 10.
- **Button label: maximum 20 characters.**
- **Button id/postback: maximum 200 characters.**

## List (`twilio/list-picker`)
- **Maximum 10 rows.**
- **Message body: maximum 1024 characters.**
- **Each row's label: maximum 24 characters. Description: maximum 72. Each row's id: maximum 200.**
- **Can't start a conversation**: it can only be sent inside a 24h session already opened by the
  user. Not a restriction that affects us -- `ask_for_data` and `confirm_before_writing` only send a
  list as a reply inside a conversation the salesperson already started.

## Against `contracts.py` (verified, not just read)
- `ListRow` (id≤200, label≤24, description≤72) and `ListMessage.rows` (maximum 10) were already exactly right.
- `ButtonsMessage.buttons` (maximum 3) and `MessageButton.label` (maximum 20) were already right.
- **`MessageButton.id` allowed up to 256 characters; the real limit is 200.** Fixed. Without this, an id of
  201-256 characters would have passed `contracts.py`'s validation and Twilio would have rejected it only upon reaching there
  -- the same kind of finding that already left a lesson in this project (`feedback_verify_field_names`): trusting
  a number set earlier without re-verifying it against the real source.

## How a tapped button reaches the webhook
Twilio's POST to the incoming-messages webhook carries two new form fields, in addition to the usual ones
(`Body`, `From`, etc.):
- **`ButtonPayload`**: the id given to the button when it was built (the same value that goes in `MessageButton.id`
  or `ListRow.id`). This is what the code uses to decide what was tapped -- never the text.
- **`ButtonText`**: the button's visible text, only for displaying or logging it, not for deciding anything.

This confirms document 13's "shortcuts" design: a button with its identifier goes straight to its destination, without
going through the model -- because `ButtonPayload` already carries the exact id, there's no free text to interpret. Still to
connect this to `staff_bot_v2`'s real webhook (doesn't exist yet; it's slice 1, the `understand` piece) -- here it's only
confirmed where the data comes from.

## Where it comes from
Official, all from `twilio.com/docs`: `twilio/quick-reply`, `twilio/list-picker` (note: the real URL is
`/docs/content/twiliolist-picker`, with no hyphen between "twilio" and "list-picker" -- the one linked from other
Twilio pages does have a hyphen and returns 404), `content-types-overview`, and `docs/whatsapp/buttons` for the webhook
payload (`ButtonPayload`/`ButtonText`).

## Status update (2026-09-30): real buttons, what was verified and what was not
Read on twilio.com/docs (quick-reply, list-picker, content-types-overview, create-and-send-your-first-content-api-template, whatsapp/buttons, webhook-request):
- **Quick-reply (real buttons): verified in both directions.** Created with `POST https://content.twilio.com/v1/Content` (`types: {"twilio/quick-reply": {body, actions: [{title, id}]}}`, variables `{{n}}` in the body, the titles (in a session) and the ids); sent with `ContentSid` + `ContentVariables` (a JSON object) on the Messages API; inside a 24-hour session no WhatsApp approval is needed and at most 3 buttons; a tap arrives as `ButtonPayload` (our id), `ButtonText` and `ButtonType` (`REPLY`), plus `InteractiveData`.
  Built: `twilio_content.py` (one template per number of buttons, 1 to 3, created by `python -m staff_bot_v2.service create-content`), `TwilioSendProvider` (real buttons when `TWILIO_CONTENT_SIDS` has the template; Twilio's refusal sends the numbered text instead; a 5xx is raised so the outbox retries).
- **List-picker: NOT verified.** It can be created and sent (1 to 10 items, variables in body, button and items) but the documentation read does not say which webhook field carries the chosen row (`ListId`? `ButtonPayload`? `InteractiveData`?). Lists keep going out as numbered text, which the option matcher already understands; build them after a live tap shows the field.
- The text version stays as the fallback and as what a person types ("1", "2", "3"): it never goes away.
