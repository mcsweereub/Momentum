# Momentum

Habit tracker: habits of six kinds (check, count, amount, duration, scale, time of day) with at-least / at-most /
no targets per day, week or month; streaks and consistency over time. One module of the user's hub
(see ../TheInformantGUI/CLAUDE.md for the hub design: pywebview + React + FastAPI, hub contract v1).
It must work both standalone (`momentum-gui`) and as a hub tab (`manifest.json`, `MomentumModule`).
Sibling apps with the same structure: ../Finigan (the template for this one), ../Dealer.

The user logs habits by dictating to Claude Code, which runs the `momentum` CLI (the skill is
`src/momentum/skill.md`, installed with `momentum install-skill`). If the user asks you to log a
habit while working in this repo, use the CLI the same way: `uv run momentum --source claude log ...`.

## Rules
- Don't edit `hubcontract.py` here: it's a copy of `shared/hubcontract.py` in the Orpheus repo (`scripts/sync-contract.ps1` there updates it).
- The session token is never optional (create_app needs one; tests use conftest TOKEN/AUTH) and is
  only accepted as the X-Hub-Token header. CORS/framing only for explicit origins (HUB_ORIGIN, --dev).
- Every entry write goes through `habits.log` / `update_entry` / `delete_entry` (the API, the CLI and
  demo data alike). Don't insert entries anywhere else: those functions hold the value rules (check =
  once a day, counts whole, ratings in range, no future dates, set 0 clears the day).
- Progress has one definition: `analytics.evaluate()` (day values, a state per period, streaks,
  consistency, rolling). Today, a habit's page, Progress and the CLI summary all build on it. Don't
  compute streaks or consistency a second way in a new endpoint or in the UI.
  States are met / partial / missed (+ pending, rest, none, before): partial = between the target and the
  habit's looser `partial` threshold, worth half in `score()`, skipped by streaks. Margins (`margin_words`,
  `how_well`) are + when better than the target. `fmt_number`, `margin_words` and `parse_clock` have UI
  twins in ui/src/format.ts: change both together.
- Time-of-day habits store minutes after midnight (0..1439) and compare through `rel_minutes` / `on_axis`
  (relative to the target, so 00:20 is 20 min after a 00:00 target, not 1,420 min before it). One value a
  day (`last`; logging replaces). A bedtime is logged on the date the evening started.
- Goals: at_least / at_most / between (target..target_hi) / none. A daily check with "at most 0" is an
  *avoid* habit (`habits.is_avoid`): entries are slips, empty days are clean, never in the weekly review.
  `caveat` is free text Claude applies before logging; keep it in `momentum habits` output.
- Breaks (`breaks` table, `add_break`) make days `away`: neutral for streaks and consistency, skipped by
  the review; an at-least weekly/monthly target shrinks to the days not away (`_period`). Breaks may be
  in the future (`dates.parse_any_day`); entries may not.
- Sleep can be worked out (`habit.derive`): `habits.rederive` writes `auto` entries whenever a bedtime or
  wake-up changes (log / update / delete); a hand-logged value wins. Don't write auto entries elsewhere.
- Several items at once (CLI log/batch, routines, typed logging `quick.py`, CSV import `transfer.py`) all
  go through `habits.log_many`. Names and aliases are unique across habits *and* routines.
- Training (`training.py`) and food (`food.py`) have their own tables. A logged food copies its numbers, so editing a
  saved food never changes history; guessed numbers are marked `estimated`. Undo removes one `batch`.
- Phone app (`phone.py`, `ui/phone`): its own server and permanent key, separate from the hub token. It listens on
  this PC only (Tailscale passes it on) unless `--lan`. Only the listed routes are open: no deleting habits, no export.
  The phone queues writes while offline; `client_ops` stops a resend being logged twice.
- No daily reminders: the end-of-week review (`analytics.review`: the week's last day and the first
  REVIEW_GRACE days of the next, dismissable per week) is the only nudge, in the UI and as a footer on
  `momentum habits` / `today` that tells Claude to run `momentum gaps`.
- The CLI and the API write the same SQLite file concurrently: keep WAL, the busy timeout, and the
  revision triggers (the UI polls `/api/status` and reloads when `revision` changes). A multi-item
  `log`/`batch` is all-or-nothing: resolve and check every item before writing, inside one transaction.
- The skill's contract with Claude: the command prefix is `uv run -q --project <repo> momentum --source
  claude` (allowed-tools matches it), output is plain ASCII-safe text, errors go to stderr with exit 2
  and list candidate habit names. Keep `momentum habits` showing names, kinds, units, targets and
  aliases: Claude maps what was said from it. Claude must ask before creating a habit (skill step 6).
  If you change CLI options or output, update skill.md and tests/test_cli.py together, then re-run
  `uv run momentum install-skill` so the installed copy matches.
- Habit names and aliases are unique across habits, case-insensitively (`_check_alias_clash`), so a
  spoken name maps to one habit. Matching order is in `habits.find_habit`; ambiguity is an error, never
  a guess.
- Dates are local calendar dates (YYYY-MM-DD). Functions take `today` so tests pin it (conftest TODAY
  = Thursday 2026-12-03); the API takes a `today` callable.
- Demo data must always be labelled as demo in the UI and is only loadable with no habits.
- Charts (ui/src/charts): each habit keeps its palette slot (`habit.color`) everywhere; no dual axes;
  every ChartCard gets a table view; status carries a symbol/word, not colour alone; measures (weight,
  ratings) are lines on a fitted axis, not columns from zero. Text uses text tokens, never series colours.
- Colours come from tokens: `--mom-*` map from the hub theme's `--hub-*` (styles.css, src/theme.ts).
  UI styles stay scoped under `.mom`. No global CSS, and no router that touches the URL.

## Checks
- `uv run pytest`, `uv run ruff check src tests`; UI: `cd ui; npm run build` (runs tsc).
  Node is at `C:\Program Files\nodejs` (on the PowerShell PATH, not Git Bash).
- Visual check: `HUB_TOKEN=<16+ chars> uv run momentum-api --port 8823 --db <scratch>.sqlite3`, POST
  /api/demo, then screenshot `http://127.0.0.1:8823/#token=...&view=X` (X = today, progress, habit:1...)
  with headless Edge. CLI against the same scratch file: `uv run momentum --db <scratch>.sqlite3 ...`.
  Never point experiments at the user's .momentum_data.
