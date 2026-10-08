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
| `web_error` | an exception nobody handled in the panel or the webhook (the person gets the default 500). The alert carries the route (`PATCH /api/crm/ventas/<int:operation_id>`, never the real path), the class and the place | 30 min per route and class |
| `voice_failures` | 3 voice notes of a franchise could not be transcribed within 10 minutes (one or two are the network) | 30 min per franchise |
| `voice_key` | the voice provider answered 401 or 403: the key was revoked, has no balance or no permission, and voice is down for EVERY franchise | 6 h (one for everyone) |

## Rules that do not bend

1. **No client data in an alert.** Franchise name, kind, the exception's CLASS and where it happened (file, line, function). Never the exception's message (it can carry a name, an amount or a SQL value) and never what the person wrote. Tested: a failure whose message holds a name, an amount and a phone number produces an alert with none of them.
2. **An alert never breaks a turn.** A failed send is logged and swallowed; the send has a 5-second timeout; the short message to the person is written before and whatever Slack does.
3. **The same alert is not repeated** inside its quiet period: a crash loop is one message, not a hundred.

## Channel

A Slack incoming webhook, in `ALERT_WEBHOOK_URL` of `staff-bot-worker` (the process that runs turns). Slack and not WhatsApp because the alert has to arrive when WhatsApp (Twilio, Meta) is what failed, it is free, immediate and needs no Meta template approval. Without the variable the alerts are off and the worker says so at start (`failure alerts: off`); an address that is not https is refused. The webhook URL is a secret: it is set by Edgar, never pasted in a chat or committed.

## Deviation from the design (declared)

Document 05 says «alert if it happens while writing, or if 3 happen in 10 minutes». The code cannot tell whether a failure happened while writing, so EVERY unexpected failure alerts (deduplicated). With today's volume that is the safer side; it can be narrowed when there is data on what failures look like (the alert already carries the class and the place).

## The dead-man's switch: when the process itself is what failed (`heartbeat.py`)

An alert is sent by the process that failed: one that dies, hangs or never boots says nothing, and neither does an alert channel that is down. So the worker also pings an EXTERNAL monitor (Healthchecks.io or any service that expects a periodic ping) every 5 minutes while its listening loop is alive (the loop touches a timestamp on every pass, at most every 5 seconds); if the loop is silent for more than 10 minutes (a hung turn, a dead thread) the pings stop, and the monitor alerts through its OWN channels (email, SMS, push), which do not depend on this bot, Slack or Railway. The same address receives `/fail` when an alert could not be delivered (Slack down, webhook revoked), the Healthchecks convention for «this run failed», so a broken alert channel is reported instead of sitting in the log.

`HEARTBEAT_URL` is a secret, set by Edgar on `staff-bot-worker`; without it the worker says `heartbeat: off` at start. For the **web service** the monitor polls from outside: an uptime monitor (UptimeRobot, Better Stack) on `https://<web>/health` every 5 minutes, configured by Edgar; no code.

## What it still does NOT cover (known, on record)

- **The panel's browser errors** (the Next.js code running in the person's browser) are Vercel's: turn on Vercel's own notifications. The 500s of the Flask API behind the panel are covered (`web_error`).
- **A franchise that is silently broken** (the bot answers, but wrongly) is not a failure any of this can see; that is what reading the chat and the evals are for.
- **State is in memory**, per process: the quiet periods restart with the process, and the web service runs two gunicorn workers, so the same web error can alert once per worker. Fine at this volume; with more it would move to the database.
- **The alert is not a metric.** It says that something failed, not how often. The count of failures by day is still read from `inbox.error`/`failed_at` and `llm_traces`.

## Tests

`tests/test_alerts.py` (15: content, quiet periods, the burst, one alert for the provider cap, a broken sender, `from_env`, the Slack sender), plus three in `test_runner.py` (a real failing turn alerts without the person's words; three failures reach manual review and say so; a sender that is down changes nothing the person receives) and one in `test_spend.py` (Anthropic's cap and a franchise budget).; `tests/test_heartbeat.py` (7: pings while alive, none when silent, a failed ping is not fatal, `/fail`, the stop event, `from_env`, a failed delivery reaches the heartbeat); one in `test_voice.py` (three failed notes and a rejected key) and one in `test_webhook.py` (an unhandled error is a 500 for the person and an alert without the request; a 404 is not an alert).
