# Daily operations

## Every day

1. Open `http://admin.sentinel.localhost` and log in.
2. **Dashboard tab** — pick the search mode and press **Start**.
   Pause keeps the current search but stops new work; Stop cancels it.
   Results stay saved after Stop.
3. **Handles tab** — check _Active_ (all bots found, including
   suspected) and _Suspected_ (bots matching a sample keyword).
4. **Graph tab** — look for shared wallets and shared bio URLs between
   bots; those links suggest the same operator.
5. **Targets tab** — add handles to investigate or sample keywords.
   Uploads are `.txt` files, one entry per line, under 1 GiB.
6. **Sessions tab** — make sure at least one Telegram session is
   enabled and not in an error state.

## Common issues

| Symptom                          | What to do                                                         |
| -------------------------------- | ------------------------------------------------------------------ |
| Search won't start               | Check `make logs`; usually no enabled session or no targets        |
| Sessions show errors/flood waits | Wait for the cooldown; add another session or reduce parallel work |
| Upload rejected                  | File must be UTF-8 plain text, one entry per line, under 1 GiB     |
| Login fails                      | Ask your administrator to reset your account (see below)           |

## Maintenance

- Logs: `make logs`
- Stop everything: `make down`
- Start everything: `make up`
- Backup: `make backup` (writes an archive under `backups/`)
- Reset admin login: run `make create-admin` with new
  `ADMIN_USERNAME`/`ADMIN_PASSWORD` in `.env` only when no admin exists;
  otherwise change the password from the database or ask engineering.
