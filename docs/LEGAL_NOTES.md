# Legal notes — items needing sign-off before real use

Sentinel is software for authorized investigations only. The following
points need review by the responsible legal/command authority before any
non-demo deployment:

- **Authorization scope** — which handles/cases may be investigated, and
  under which warrant or internal authorization each run operates.
- **Data retention** — how long targets, messages, media, reports and
  citizen contact data are kept; who can purge them.
- **Evidence admissibility** — whether the hash-chained audit log,
  manifests and chain-of-custody exports satisfy local evidentiary
  rules; signing (`EvidenceBundle.signature` field) may be required.
- **Undercover/session accounts** — rules for operating Telegram user
  sessions against suspects (platform ToS vs lawful authority).
- **Citizen data** — consent, minimization (already: hashed tracking
  codes, encrypted optional contact, no analytics) and disclosure
  duties.
- **Sensitive media** — legal obligation handling for flagged content
  (see `docs/RUNBOOK.md`); possession rules may require immediate
  forwarding to a designated unit and deletion.
- **Scoring language** — scores are investigative leads, not
  determinations of guilt. UI wording must keep it that way.
