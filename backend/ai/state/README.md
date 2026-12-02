# AI runtime state (not tracked in Git)

`ai/state_store.py` keeps the AI platform's mutable runtime data here, or in
`$VOCABIST_AI_STATE_DIR` when that variable is set:

| File | Contents |
|---|---|
| `config.json` | Admin model enable/disable overrides, live model status, routing overrides |
| `usage.jsonl` | One line per AI request: task, model, latency, tokens, user/admin id |
| `jobs/*.json` | Bulk-generation and embedding job records |

These files are per-deployment operational data. They contain user identifiers
and request history, so they are ignored by Git (see the repository
`.gitignore`). A missing `config.json` means "no overrides": defaults come from
`ai/registry.py` and `ai/router.py`. `config.example.json` documents the shape.

These files were tracked before this cleanup. Pulling the commit that untracked
them deletes them from an existing checkout (for example a deployed
environment). Copy them aside before pulling and put them back afterwards to keep
admin overrides and usage history; without them the platform runs on defaults.
