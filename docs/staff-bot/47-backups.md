# 47. Backups of the database (2026-10-16)

**Why.** On 2026-10-16 the Railway plan (Hobby) showed «No Backups» on the bot's Postgres (`Postgres-VcG5`, version 18.6, 14 MB that day) and it cannot create them: «Upgrade to Pro to create new backups, set up automated schedules, or enable point-in-time recovery». The database is the only copy of every franchise's quotes, sales, payments and reminders. Found while answering «¿está listo para 10 franquicias?».

**What was built** (`scripts/backup_database.py`, `Dockerfile.backup`): a cron job that runs `pg_dump` (client 18, the server's version, from PostgreSQL's apt repository), encrypts the dump with gpg (AES-256; the passphrase is only Edgar's: the dump holds clients' names and amounts and the bucket's owner must not be able to read it), uploads it to an S3-compatible bucket that is **not Railway's**, deletes the copies older than 30 days (always keeping the newest seven) and pings a monitor (a dead-man's switch: silence is the alert).

**Checked 2026-10-16** against the local test database (29 tables, 7 operations): the image builds (`pg_dump 18.6`), the job writes the encrypted copy, a restore into an empty database gives 29 tables and the same 7 operations, a wrong passphrase fails («Bad session key»). The restore printed one error, `SET transaction_timeout`, because the local server is older than 18: it does not apply to Railway's. **Not checked:** the upload to a real bucket, the cron on Railway, and a restore of a real copy (do it once the first one exists).

## Setting it up (Edgar's side: accounts, keys and the passphrase)
1. **A bucket outside Railway.** Cloudflare R2 or Backblaze B2 (both S3-compatible, a free tier covers this: the database is megabytes). Create the bucket, and an access key with permission on that bucket only.
2. **A passphrase**, long and random, saved in the password manager. **Without it a copy cannot be opened: do not lose it, and do not put it in the repository.**
3. **A monitor** (Healthchecks.io, free): a check with a 25-hour period; its URL is `BACKUP_PING_URL`.
4. **A new Railway service from this repository**, with `RAILWAY_DOCKERFILE_PATH=Dockerfile.backup`, the cron schedule `0 8 * * *` (08:00 UTC, 02:00 in Mexico City) and these variables: `BACKUP_DATABASE_URL` (the reference to the Postgres service's private `DATABASE_URL`), `BACKUP_BUCKET`, `BACKUP_ENDPOINT`, `BACKUP_ACCESS_KEY_ID`, `BACKUP_SECRET_ACCESS_KEY`, `BACKUP_PASSPHRASE`, `BACKUP_PING_URL`. Optional: `BACKUP_PREFIX` (`staff-bot`), `BACKUP_KEEP_DAYS` (30).
5. Run it once by hand from Railway and look for «backup uploaded» in its log and the file in the bucket.

## Restoring
`gpg --batch --pinentry-mode loopback --passphrase '<the passphrase>' -d staff-bot-<date>.dump.gpg > restore.dump`, then into an EMPTY database: `createdb restore_check` and `pg_restore --no-owner -d restore_check restore.dump`. Look at `SELECT count(*) FROM operations` before pointing anything at it. **A backup that was never restored is a hope, not a backup:** restore one the first week and then once a quarter.

## Limits
A daily copy loses up to a day of work; point-in-time recovery needs Railway Pro (about $20 a month, to be confirmed on their page). The documents' files (quotes, proofs) live in Railway's bucket, which this job does not copy: that is the next gap. The retention (30 days) and the schedule are ours, not sourced.
