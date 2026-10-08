# 43 — Failure alerts to the administrator (2026-10-08)

**Why.** Until now a failure left a trace, a dead-letter entry and a short message to the person, and nobody was told: it was noticed by reading the chat. With the first franchise of a third party arriving (2026-10-12) that is not acceptable. The design was already written (document 05 section 12, point 4; document 20 section 6; document 18 for the spend caps); this builds it. Code: `staff_bot_v2/alerts.py`.

## What alerts, and when

| Alert | When | Quiet period |
|---|---|---|
| `unexpected_failure` | a turn raised an exception that nobody expected | 30 min per franchise and exception class |
| `repeated_failures` | 3 unexpected failures of one franchise within 10 minutes (the one to act on) | 30 min per franchise |
| `dead_letter` | a message used its attempts and went to manual review (also when the process that held it died, `requeue_stale_claims`) | 30 min per franchise |
| `provider_cap` | Anthropic rejected a call because of ITS spend cap: the bot answers «no disponible» in EVERY franchise | 6 h (one for everyone) |
| `budget_exceeded` | a franchise reached its own daily or monthly AI budget | 12 h per franchise and kind |

## Rules that do not bend

1. **No client data in an alert.** Franchise name, kind, the exception's CLASS and where it happened (file, line, function). Never the exception's message (it can carry a name, an amount or a SQL value) and never what the person wrote. Tested: a failure whose message holds a name, an amount and a phone number produces an alert with none of them.
2. **An alert never breaks a turn.** A failed send is logged and swallowed; the send has a 5-second timeout; the short message to the person is written before and whatever Slack does.
3. **The same alert is not repeated** inside its quiet period: a crash loop is one message, not a hundred.

## Channel

A Slack incoming webhook, in `ALERT_WEBHOOK_URL` of `staff-bot-worker` (the process that runs turns). Slack and not WhatsApp because the alert has to arrive when WhatsApp (Twilio, Meta) is what failed, it is free, immediate and needs no Meta template approval. Without the variable the alerts are off and the worker says so at start (`failure alerts: off`); an address that is not https is refused. The webhook URL is a secret: it is set by Edgar, never pasted in a chat or committed.

## Deviation from the design (declared)

Document 05 says «alert if it happens while writing, or if 3 happen in 10 minutes». The code cannot tell whether a failure happened while writing, so EVERY unexpected failure alerts (deduplicated). With today's volume that is the safer side; it can be narrowed when there is data on what failures look like (the alert already carries the class and the place).

## What it does NOT cover (known, on record)

- **A process that dies** or a deploy that does not boot says nothing by itself: the alert is sent by the process that failed. Turn on Railway's own deploy and crash notifications for the three services and send them to the same Slack channel.
- **Nobody is told if the alerts themselves stop working** (Slack down, webhook revoked): it is only in the log. A dead-man's switch (an external monitor expecting a periodic ping from the worker) would cover it; not built.
- **The web service** (webhook answering 500, panel errors) and **voice transcription failures** do not alert; they are in the logs.
- **State is in memory**, per process: the quiet periods restart with the process, so a crash loop can send one alert per restart. Fine for the one worker that runs turns (document 26); with several workers the state would have to move to the database.
- **The alert is not a metric.** It says that something failed, not how often. The count of failures by day is still read from `inbox.error`/`failed_at` and `llm_traces`.

## Tests

`tests/test_alerts.py` (12: content, quiet periods, the burst, one alert for the provider cap, a broken sender, `from_env`, the Slack sender), plus three in `test_runner.py` (a real failing turn alerts without the person's words; three failures reach manual review and say so; a sender that is down changes nothing the person receives) and one in `test_spend.py` (Anthropic's cap and a franchise budget).
