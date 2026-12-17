# is-it-a-claudey-day

How claudey is your day? Tokens, cost, energy estimate and a README badge per project, from your own Claude Code transcripts.

Per-project Claude Code usage from your local transcripts (`~/.claude/projects`). No server, no network at run time, no dependencies (stdlib Python, managed with `uv`).

```sh
uv run usage-tracker report [--by month|day] [--project NAME] [--since 2026-09-01] [--json]
uv run usage-tracker compare [--project NAME]     # same tokens repriced on other providers
uv run usage-tracker badge NAME [--out .usage-badge]   # shields.io endpoint JSON
```

- **Project** = git root of the session's working directory (`~/dev/<repo>` becomes `<repo>`).
- **Cost** = API list price from `data/pricing.json` (LiteLLM table snapshot), with cache read/write rates and the 1h cache tier. A subscription bills differently; this is "what it would cost on the API". Totals match ccusage v20.1.3 to within 0.1%.
- **Footprint** is a rough order-of-magnitude estimate from `data/footprint.json`. Anthropic publishes no per-token energy, so treat it as indicative only.
- **Compare** prices the same token mix on models listed in `data/compare.json`. Price is not quality.

## Badges (static, no server)

```sh
uv run usage-tracker badge my-repo --out .usage-badge   # run in the app repo's CI or by hand; commit the 3 JSON files
```
README of the app:
```md
![tokens](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/<user>/<repo>/main/.usage-badge/tokens.json)
```
Transcripts only exist on your machine, so the JSON must be generated locally and committed. Install the git hook once per repo and it does that on every commit:

```sh
usage-tracker install-hook     # writes .git/hooks/pre-commit; adds .usage-badge/*.json to each commit; never blocks a commit
```
The project name is the repo folder name. The hook uses `tools/usage-tracker/` if the repo has it (the app starter does), otherwise a global `usage-tracker` (`uv tool install --editable .` from a clone).

## Refreshing prices
Re-download LiteLLM's `model_prices_and_context_window.json` and re-run the trimming snippet in `scripts/refresh_pricing.py`.

## Tests
`uv run pytest`

## Which project a message counts for
A chat started in a workspace folder (`~/dev/appdev`) usually edits several repos. Each message is attributed to the repo its tool calls touched (`file_path`/`path` arguments, `cd X` and `git -C X` in Bash; majority wins). Text-only replies stay with the last repo worked on; a chat's first messages count for its starting folder's repo. Repos renamed or deleted later can be mapped in `~/.config/usage-tracker/aliases.json`: `{"old-name": "new-name"}`. Chats you only use to coordinate stay under the workspace (`appdev`).
