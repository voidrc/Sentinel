# Credentials and secrets

Only a few secrets are needed. Put them in `.env` (copy `.env.example`
first). `deploy/scripts/gen-secrets.sh` fills in generated values for you.

| Variable                            | What it is                                        | Where to get it                                                    |
| ----------------------------------- | ------------------------------------------------- | ------------------------------------------------------------------ |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | First admin panel login                           | You choose it. Used once, when the first admin account is created. |
| `SENTINEL_MASTER_KEY`               | Encrypts Telegram session secrets in the database | `deploy/scripts/gen-secrets.sh` generates it                       |
| `DATABASE_URL`                      | Database connection string                        | Default works with the bundled compose file                        |

## Telegram sessions

Add them in the admin panel under **Sessions** — sign in with
the phone number and login code (two-step password if the account has
one). Secrets are encrypted with `SENTINEL_MASTER_KEY` and never shown.

Get your Telegram API ID and API hash from https://my.telegram.org/apps
and enter them in the Sessions tab. Telegram credentials are stored only
in the database; `.env` session settings are not supported. Keep
`SENTINEL_MASTER_KEY` in `.env` and retain it when backing up the database.
