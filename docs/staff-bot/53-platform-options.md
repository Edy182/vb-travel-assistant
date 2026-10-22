# 53 — Where the bot runs: Railway and the alternatives (2026-10-21)

**Why.** Railway paused builds and deployments on 21 Oct 2026 at 07:24 UTC ([status page](https://status.railway.com)); more than 15 hours later it was still paused with no estimate. Edgar and I agreed on 2026-10-21 to evaluate another platform with numbers if a service that is already running goes down, or if a deployment incident passes 24 hours. This is that evaluation. **No migration is proposed**: the recommendation is an escape hatch (section 4).

## 1. What actually happened to us

- **The bot kept working.** The production database shows, during the incident (it started at 01:24 Mexico City), the 09:00 follow-up notices sent and the taps on them processed between 09:53 and 09:57, and proposals confirmed (read-only queries of 21 Oct). What stopped was uploading new code: ten merged changes wait for it.
- **History.** Their status page lists about 23 incidents in the last 90 days (read 21 Oct), almost all of builds and deployments; a few touched services already running (10 Aug, 29 Aug, 3 and 4 Oct, mostly US West). I did not verify the page's own completeness.
- **What it cost us.** Not a customer outage: a freeze. The cost is that a fix for a real bug cannot ship while it lasts. With one franchise testing that is annoying; with twenty it is a reason to have a way out.

## 2. What would have to move (it is small and portable)

One image (`Dockerfile.staff_bot_v2`) run twice: `SERVICE_ROLE=web` (gunicorn, the Twilio webhook, downloads, the panel's API) and `SERVICE_ROLE=worker` (ONE process: it claims bursts, runs the graph, sends the outbox). Plus: the bot's Postgres (14 MB on 16 Oct), the page reader (`Dockerfile.renderer`, Chromium), Duckling (a private service), the nightly backup job (`Dockerfile.backup`, to Cloudflare R2, outside Railway already), and the files bucket (2.8 MB). Everything is configured with environment variables; nothing secret is in the image.

**Requirements a host must meet** (from the code): Postgres with `pg_trgm` and `unaccent`; a DIRECT connection for the worker (`LISTEN/NOTIFY` and advisory locks do not survive a transaction pooler); a long-running worker process (not request-driven); private networking between services; S3-compatible storage (R2 is already used for backups); an https address that Twilio's signature is computed on (`PUBLIC_BASE_URL`). The panel's frontend is on Vercel and stays there.

**What changes for the people:** the address. Twilio's webhook URL, `PUBLIC_BASE_URL`, and the panel's `FLASK_URL` on Vercel point to `*.up.railway.app`; signed download links built on the old address stop working (they expire anyway). Templates in Meta and the WhatsApp number do not change.

## 3. The options, with rough numbers

All prices are from third-party articles and comparison sites read on 21 Oct, **not from the vendors' own pages**; they disagree with each other in places (marked). Check the vendor's page before budgeting. Our footprint: two always-on small services, a tiny database, a Chromium service, Duckling and a cron job.

| Option | Fit | Rough monthly cost for us | What it costs us in effort and risk |
|---|---|---|---|
| **Stay on Railway** (Hobby today; the plan of 23 Apr estimated ~$30-40 for backend and database) | Everything already works | Same as today; Pro (about $20 plus usage, to confirm) would add its own backups | Nothing to move. The risk is the freeze, mitigated in section 4 |
| **Render** | Native web services, background workers, private services and managed Postgres | Starter instance $7 each (512 MB, 0.5 CPU): web + worker + Duckling about $21; the Chromium service needs more memory than Starter (Standard $25 per the same source); Postgres from $6 (256 MB, tight) plus $0.30/GB. Roughly $35-65. The workspace plan is unclear (Hobby $0 or Professional $19 per user vs a flat $25) | One to two days to move, no data problem. Closest to Railway's model; I did not verify its Postgres backups or extensions |
| **Fly.io** | Machines (always-on), private network | Machines about $3-4 each for 512 MB shared (rises 1 Oct 2026, sources differ); **Managed Postgres starts at about $38**, which is most of the bill; the older unmanaged Fly Postgres is cheaper but self-managed | More moving parts (volumes, regions, `fly.toml` per service); the database is the expensive and risky piece |
| **One VPS** (Hetzner 2 vCPU / 4 GB about €6-8, with Coolify or Dokploy; I did not verify those tools) | Runs everything, Postgres included | Cheapest: about €8-15 with snapshots | **We become the operator**: backups, security updates, disk, restarts, no on-call. One server is a single point of failure. Fine for a pilot, a decision to make with eyes open for twenty franchises |

**Not considered:** Cloud Run and similar request-driven platforms (the worker is a long-running process); Kubernetes (no).

## 4. Recommendation: do not migrate; build the way out

A migration trades a known freeze risk for the unknowns of a new host, one franchise into a pilot. What removes the lock-in cheaply:

1. **Build the image outside Railway.** A GitHub Actions workflow that builds and pushes the image to a registry on every merge (none exists today: `.github/workflows` is absent). Then any host can run exactly what master is, and a deploy no longer depends on Railway's builder.
2. **Rehearse the exit once.** On a host billed by the hour (Render or Fly): a throwaway Postgres, restore the last encrypted dump from R2 (the restore is already documented and was checked against a local database in document 47), start web and worker from the registry image, point a test Twilio number or a mock at it, and write down the minutes it took (that is the real recovery time, today unknown) and what broke. Cost: a few hours and under $2.
3. **Write the runbook** with what changes (Twilio webhook, `PUBLIC_BASE_URL`, Vercel's `FLASK_URL`) so nobody improvises during an outage.

**When to migrate for real** (the criteria I would hold ourselves to): a service that is already running goes down; or a second deployment freeze of more than 24 hours inside 90 days; or Railway Pro becomes necessary for backups and the equivalent elsewhere is clearly cheaper. The rehearsal gives the numbers to decide then.

## 5. Not measured

The price tables above are second-hand. Nobody has run this bot on another host. The effect of the incident on services already running is inferred from the database, not from a monitor.

## 6. Step 1 built (2026-10-21): the image is built outside Railway

`.github/workflows/build-image.yml` builds `Dockerfile.staff_bot_v2` on every merge to `master` (and by hand with «Run workflow») and pushes it to GitHub's registry as `ghcr.io/<owner>/<repo>/staff-bot` with the tags `latest` and the full commit. Railway keeps building from the repository exactly as before: this changes nothing about how it deploys. The package is private (it holds the code); a host pulls it with a token with `read:packages`.

**Checked:** the workflow parses; the image builds on this machine in about 60 seconds, is 179 MB and imports `staff_bot_v2.service` and `staff_bot_v2.webhook`. The workflow ran on GitHub on 2026-10-21 (after the account's billing lock was cleared) and the image `latest` was pulled from the registry with a token that has only `read:packages`. The renderer and the backup images are not built yet.

## 7. The exit rehearsed on Render (2026-10-22)

**What was done.** A new empty Render account; a throwaway Postgres 16 (`basic_256mb`, Oregon), the web and the worker (Starter) run from the registry image with a registry credential, all created through Render's API. Everything fake: Twilio token and sid, Anthropic key, bucket variables. No production data and no real key left Railway. Everything created was deleted afterwards (the API listed 0 services, 0 databases, 0 credentials) and the two keys used are to be revoked by Edgar (the Render key was printed once in a working session by mistake, so the revocation is not optional).

**Minutes, from an empty account to a message answered:**

| Step | Time |
|---|---|
| Postgres from request to `available` | about 3 minutes |
| Schema (`init-db`, run from a laptop over the internet: many round trips) | 68 seconds; expect far less from inside the same region |
| First web deploy (image pulled for the first time) | failed on a variable I forgot (below); it did not reach `/health` |
| Web and worker redeployed with the variable | `/health` answered 200 about 20 seconds after the redeploy was requested (image already cached on the host) |
| A signed fake Twilio message to the web | wrong signature: 403; right signature: 200 in 2.3 s; the message was stored, the worker processed it and the reply was queued in the outbox |
| **Total, empty account to first processed message** | about 7 minutes, with the mistake included |

This is the cost of the **compute and an empty database**. It does NOT include restoring the real backup (see below), the DNS of a custom domain (we have none), or the three address changes.

**What broke, and goes in the runbook.** The web refuses to start without `DOWNLOAD_LINK_SECRET` (at least 16 characters; `download_links.get_secret`). It is not in the list of variables that `service.py` requires, nor in the Dockerfile's comments, so a person moving the service would find out from a 502. The variables the web needs: `DATABASE_URL`, `TWILIO_AUTH_TOKEN`, `PUBLIC_BASE_URL`, `DOWNLOAD_LINK_SECRET` and the five bucket variables; the worker adds `TWILIO_ACCOUNT_SID`, `TWILIO_WHATSAPP_NUMBER`, `ANTHROPIC_API_KEY` and `LANGGRAPH_STRICT_MSGPACK=true`. Render does not redeploy on a variable change through its API: a deploy has to be requested.

**What was NOT tested.**
- Restoring the real encrypted dump: it needs the R2 key and the passphrase, and putting customer names and phones on a new vendor only to rehearse was not worth it. It was already checked against a local database (document 47). The time of a restore of 14 MB is a matter of seconds; the unknown is not its duration.
- The page reader (Chromium), Duckling and the backup job: not built as images yet.
- Real Twilio: the webhook was signed with a fake token. Pointing Twilio's console at a new URL takes a minute but was not done.
- Real bucket: files and downloads need an S3-compatible bucket; R2 is already used for backups.
- Cost: not measured by the vendor's invoice. The resources lived about 8 minutes.

**Runbook, if Railway has to be left (written from this rehearsal, not yet exercised end to end):**
1. Create the Postgres (16, with `pg_trgm` and `unaccent`) and restore the last dump (document 47). 
2. Create web (`SERVICE_ROLE=web`) and worker (`SERVICE_ROLE=worker`) from `ghcr.io/<owner>/<repo>/staff-bot:latest` with the registry credential and the variables above. The worker needs a DIRECT connection to the database, not a pooler.
3. Check `/health` of the web and the worker's log line `worker started`.
4. Change, in this order: Twilio's webhook URL to the new web address (and the status callback follows from `PUBLIC_BASE_URL`), `PUBLIC_BASE_URL` on both services, and `FLASK_URL` on Vercel; redeploy the panel.
5. Send a real message and read the database (`inbox` processed, `outbox` sent, `delivery_status` filling in).
6. Leave Railway's services stopped but not deleted until the new host has run a week.

**Verdict.** The compute side of leaving Railway is cheap and fast: about 7 minutes, no dependency on Railway's builder. The remaining unknowns are the restore with the real passphrase, Chromium and Duckling, and the real Twilio switch. That is what a second, shorter rehearsal would cover, and only if Edgar wants it before the pilot grows.
