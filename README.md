# Sentinel

Telegram bot discovery tool — handle list + generated candidate checking,
cheap `t.me` pre-filtering, controlled bot interaction via authorized
user sessions, sample-keyword suspect flagging, and a link graph
(wallets + identical bio URLs).

For authorized law enforcement and investigative research only.

## Surfaces

- **Admin panel** — five tabs: Dashboard (search controls), Handles
  (active/suspected results), Graph, Targets (handle + keyword lists),
  Sessions (Telegram accounts)
- **Core API** — discovery pipeline, list management, graph, session
  management

## Documentation

- [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md) — operator's guide
  (no technical background needed): install, start, daily use
- [docs/CREDENTIALS.md](docs/CREDENTIALS.md) — env vars and secrets
- [docs/RUNBOOK.md](docs/RUNBOOK.md) — daily operations and common issues
- [docs/SECURITY.md](docs/SECURITY.md) — threat model and mitigations
- [docs/LEGAL_NOTES.md](docs/LEGAL_NOTES.md) — checklist before real deployment
