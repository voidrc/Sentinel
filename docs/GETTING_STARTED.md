# Starting Sentinel — operator's guide

## What you get

When the program is running you get one website: the admin panel at
`http://admin.sentinel.localhost` (login required).

## One-time setup (first install only)

Open a terminal, `cd` into the Sentinel folder, then run these
commands one at a time:

```bash
# 1. Copy the settings template into a real settings file
cp .env.example .env

# 2. Create the folders the program needs
mkdir -p logs backups

# 3. Generate all the secret keys the program needs (passwords,
#    encryption keys). This fills in .env automatically.
deploy/scripts/gen-secrets.sh
```

Set `ADMIN_USERNAME` and a strong, nonblank `ADMIN_PASSWORD` in `.env`.
The API will use these to provision the initial admin account. You only
do this once per installation; changing them later does not reset an
existing account's password.

## Starting the program

Apply database migrations before the first start (and after upgrades):

```bash
docker compose --env-file .env -f deploy/compose.yml run --rm core \
  python -m sentinel.cli.main migrate
make up
```

This builds and starts everything the first time — it takes a while
the first run (downloading components). On later runs it starts in
seconds.

When it's done, check that everything is healthy:

```bash
docker ps
```

You should see several containers listed as `(healthy)` or `Up`.

The API provisions your first admin automatically using `ADMIN_USERNAME`
and `ADMIN_PASSWORD` from `.env`, but only if no admin exists. Log in at
`http://admin.sentinel.localhost` using those credentials.

To provision manually instead (also uses `.env`):

```bash
docker compose --env-file .env -f deploy/compose.yml exec core \
  python -m sentinel.cli.main bootstrap-admin
```

If an admin already exists, provisioning is a no-op and existing
credentials remain unchanged.

## Connecting real Telegram accounts (production)

Only do this with accounts you are **authorized** to use. For the full
technical reference on every credential and env variable, see
[CREDENTIALS.md](CREDENTIALS.md).

1. Get `api_id` and `api_hash` from https://my.telegram.org/apps
   (sign in with the phone number, create an "application").
2. Open **Sessions** in the admin panel. Enter a label, your API ID,
   API hash, and phone number to request a login code.
3. Enter the Telegram login code and, if requested, your two-step password.
   The session is stored encrypted in the database. Do not put Telegram
   credentials in `.env`; that setup method is no longer supported.
4. Make sure `gateway: telethon` is set in `config.yaml`.
5. Add handles under **Targets → Target Handles** and keywords under
   **Targets → Sample Keywords**.
6. Start a discovery run from the control panel, or:

   ```bash
   docker compose --env-file .env -f deploy/compose.yml exec core \
     python -m sentinel.cli.main pipeline
   ```

## Search controls

On the admin Dashboard, admins and investigators can use:

- **Mode selector**: choose _Handle list only_ (only the targets you
  added in Targets → Target Handles), _Brute force only_ (generated
  `*bot` candidates from `config.yaml` lengths), or _List + brute force_
  (your targets first, then automatically generated variants of those
  handles, then handles found on your Web Sources pages and via Brave
  search, then brute force). The default comes from whichever
  generators are `enabled` in `config.yaml`. It can only be changed
  while the search is stopped, and the choice is persisted in the
  database (`settings.search_mode`), so it survives API/container
  restarts.
- **Start search**: launches discovery using `config.yaml`, your target
  list from the Targets tab, and the configured Telegram accounts.
  Nothing starts automatically.
- **Pause / Resume**: waits between batches without discarding the current
  search. Already-running batches may finish after Pause is pressed.
- **Stop**: cancels workers and closes their resources. Saved database
  results remain; starting again reruns the configured generators rather
  than resuming an exact generator position. Pending Redis queue entries
  may remain; memory queues are not durable across API restarts.

The dashboard refreshes search status and target counters automatically.
Analysts and auditors can view status but cannot operate these controls.
Failures appear in the status area; inspect `make logs` for details.

## The admin panel

After logging in you see five tabs:

1. **Dashboard** — choose a search mode (handle list only, generated
   handles only, or both), then **Start**, **Pause/Resume**, or **Stop**.
2. **Handles** — the results. _Active_ shows every resolved bot
   (including suspected ones); _Suspected_ shows only bots that matched
   a sample keyword.
3. **Graph** — connections between bots. The filter menu can show _All_
   connections, only _Wallets_ (bots sharing the same payment wallet), or
   only _Bio URLs_ (bots whose bios contain the exact same URL text —
   the strongest "same operator" hint).
4. **Targets** — two sub-tabs:
   - _Target Handles_: the list of bots to check. Add one per line, or
     upload a `.txt` file (one handle per line, strictly under 1 GiB).
   - _Sample Keywords_: keywords used to flag suspects. Add one per line
     or upload a `.txt` file (same size limit). A bot is marked suspected
     when any keyword matches — matching ignores letter case, Unicode
     look-alikes, and spaces/punctuation, so `s.a.m.p.l.e` still finds
     `sample`.
5. **Sessions** — the Telegram accounts used to look bots up. List their
   status, add a new one by signing in with a phone number (enter the
   login code Telegram sends; enter the two-step password if the account
   has one), rename a session, or enable/disable it. Disabled sessions
   are ignored by searches. Session secrets are stored encrypted and are
   never displayed.

These controls manage one search owned by the current API process, not
standalone CLI searches or a separately deployed ML worker. Run a single
API worker/replica for this deployment. API shutdown stops its search;
searches do not restart automatically after an API/container restart.
Do not launch a separate CLI pipeline while a dashboard search is active.

## Everyday use

| Task                 | Command / where                                        |
| -------------------- | ------------------------------------------------------ |
| Start the program    | `make up`                                              |
| Stop the program     | `make down`                                            |
| See the logs         | `make logs`                                            |
| Make a backup        | `make backup` (saved under `backups/`, encrypted)      |
| Restore a backup     | `make restore ARCHIVE=backups/sentinel-XXX.tar.gz.gpg` |
| Create another admin | `make create-admin`                                    |
| Update the program   | `git pull`, then `make down && make up`                |

**Back up regularly.** The backup is an encrypted file; keep it on a
separate disk or an encrypted volume.

## Troubleshooting

| Symptom                               | What to do                                                                                                          |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `docker: permission denied`           | Log out and back in (docker group), or prefix commands with `sudo`.                                                 |
| `make: command not found`             | `sudo apt install make` / `sudo pacman -S make`                                                                     |
| Websites don't open                   | Run `docker ps` — all containers should be `Up`. Check with `curl -H "Host: sentinel.localhost" http://localhost/`. |
| "set SENTINEL_MASTER_KEY" error       | You skipped step 3 of one-time setup — run `deploy/scripts/gen-secrets.sh`.                                         |
| Reports don't reach the control panel | `INTERNAL_TOKEN` must be identical in `.env` — re-run `gen-secrets.sh` and `make down && make up`.                  |
| Out of disk space                     | `docker system prune` removes old build leftovers.                                                                  |
| Can't log in                          | Passwords are case-sensitive; create a fresh admin with the bootstrap command above.                                |

## For your IT/legal department

- `docs/SECURITY.md` — what's protected and how (and what isn't yet).
- `docs/LEGAL_NOTES.md` — legal checklist **before** production use.
- `docs/RUNBOOK.md` — sensitive-media handling and daily operations.
- `docs/DECISIONS.md` — engineering decisions and verification results.
