# Momentum

A habit tracker for anything you want to do more of, or less of. You log in the app or just tell
Claude Code what you did, and Momentum shows your streaks and how consistent you've been over time.

- **Tracks many kinds of thing**: done / not done (floss, journal), counts (glasses of water, coffees),
  amounts with a unit (km run, pages, kg), durations (meditation, sleep, screen time), ratings
  (mood, energy, 1-10) and times of day (bedtime, wake-up). A bedtime goes on the date the evening
  started, so 00:40 counts as 40 minutes after a midnight target, not as early morning.
- **Targets that fit the habit**: *at least* or *at most*, per day, week or month ("8 glasses a day",
  "gym 3 times a week", "no more than 14 drinks a week"), or no target at all (weight, mood).
  Daily habits can be due only on some weekdays; the other days are days off and don't break a streak.
- **How well, not just whether**: a habit can have a looser second threshold that counts as *partly met*
  ("bed by 23:30; by midnight is partly met", "2,000 kcal; under 2,500 maintenance is partly met").
  Partly met counts half towards consistency and neither extends nor breaks a streak. Each day also
  gets a margin ("20m early", "300 kcal over"), shown in the app, the tables and Claude's replies.
- **Ranges, avoid habits and caveats**: "sleep between 7 and 9 hours" (too little and too much both
  miss); "no social media", where you log only slips and an empty day counts as clean; and a caveat in
  words ("10 minutes to message a friend is fine") that Claude applies before logging.
- **Breaks**: vacations and sick days (past or booked ahead, for all habits or some) count neither for
  nor against: streaks survive, and weekly targets shrink to the days you were around.
- **End-of-week review instead of reminders**: on the week's last day (and the first days of the next)
  Today lists the due days with nothing logged; Claude asks about them when you next log.
- **Training**: log strength sets (kg x reps) and cardio (distance, time, heart rate); weekly volume and
  distance, personal bests, an estimated one-rep max and pace over time.
- **Food**: calories and macros, by meal, with saved foods. Dictate what you ate and Claude fills in the
  numbers, marked as estimates when you didn't give them. Daily targets are ordinary habits.
- **Habits that fill themselves**: Calories, Protein, Running, Exercise and so on can take their values
  from the food and workout logs, so they get the same streaks and charts as everything else.
- **Sleep worked out** from your bedtime and wake-up time; **routines** that log several habits at once;
  **typed logging** on Today ("3 water, gym, bed 23:40"); **tags** on entries (travel, ill).
- **Insights**: patterns between habits and tags ("on days you exercise, mood averages 7.4 vs 6.1"),
  with the number of days behind each; **weight trend** with a projected date for a target.
- **CSV export and import** (a backup, a phone/watch export for one habit, or a workout log read back).
- **Charts**: streaks, a rolling consistency line, values against the target, calendar heatmaps, and a
  Progress page across every habit. Every chart has a table view.
- **Dictation through Claude Code**: "log 3 glasses of water, a 5k run and mood 7" and Claude logs it
  through the `momentum` CLI. The app picks the change up within a few seconds.

It runs as a standalone Windows app and plugs into the hub as a tab, using the same hub contract as
[Finigan](../Finigan), [Dealer](../Dealer) and [TheInformantGUI](../TheInformantGUI).

```
src/momentum/
  store.py        SQLite: habits, entries, settings; a revision counter bumped by triggers on any change
  habits.py       kinds, checking habits and values, matching spoken names, log() = the one write path
  dates.py        periods (day/week/month), week start, and day words ("yesterday", "last monday")
  analytics.py    evaluate(): day values + a state per period -> streaks, consistency, rolling trend;
                  card (Today), habit_stats (a habit's page), progress (all habits)
  training.py     exercises, sets and cardio; the notation; bests and history
  food.py         the food log, saved foods, macro targets
  templates.py    ready-made habits (with aliases for dictation)
  demo.py         five months of labelled demo data, logged through habits.log
  cli.py          `momentum`: log / batch / habits / today / summary / entries / undo / delete /
                  add-habit / edit-habit / templates / install-skill
  cli_fitness.py  `momentum`: workout / training / exercise / eat / food / save-food / targets
  skill.md        the Claude Code skill `momentum install-skill` writes to ~/.claude/skills/momentum
  api/app.py      FastAPI; api/serve.py = `momentum-api --port N` (what the hub starts)
  desktop.py      `momentum-gui`: API on a free port + token, native pywebview window
  hubcontract.py  backend contract helper (copy of Orpheus's shared/hubcontract.py)
ui/               React + Vite: dist/ (the app) and dist-phone/ (the phone app, from ui/phone)
  src/charts/     LineChart, ColumnChart (with target lines), Heatmap, StatTile/Sparkline, ChartCard
  src/views/      Today, Progress, Habit (one habit's page), Habits (manage), History, Settings
  src/module.tsx  the whole app as one component, <MomentumModule/>, rendered by src/main.tsx
manifest.json     hub contract: how to start the backend and where the iframe UI is
```

## Run

You need [uv](https://docs.astral.sh/uv/) and Node.js 20+.

```powershell
uv sync
cd ui; npm install; npm run build; cd ..
uv run momentum-gui                  # the desktop app
uv run momentum install-skill        # once: lets Claude Code log habits for you
```

On first run, add habits (pick from ready-made ones or make your own), or choose **Look around with
demo data** to try every view with made-up habits (clearly labelled, removable in one click).

Development (live reload):
```powershell
uv run momentum-api --dev            # port 8768; prints a link with a fresh session token
cd ui; npm run dev                   # then open that link (http://localhost:5173/#token=...)
```

Tests: `uv run pytest`. Lint: `uv run ruff check src tests`.

## On your phone

A small web app for the phone: log by tapping, typing or dictating, fix earlier days, and see streaks.
It talks to this laptop, so there is one copy of your data and no cloud account. Habits, breaks and
routines are still added and changed on the laptop.

**Set up once** (iPhone; Android works the same way):

1. Build the app: `cd ui; npm install; npm run build`.
2. Install [Tailscale](https://tailscale.com/download) (free personal plan) on the laptop and the phone,
   signed in to the same account. It gives the two a private, encrypted connection from anywhere.
3. On the laptop: `tailscale serve --bg 47650` (the first time it asks you to allow HTTPS). Use
   `serve`, never `funnel`, which would publish it to the whole internet.
4. On the laptop: `uv run momentum-phone`. It shows a QR code; point the phone's camera at it.
5. In Safari: **More** > **Copy key**, then Share > **Add to Home Screen**. Open the new icon and paste the
   key (a home-screen app on iPhone doesn't share Safari's storage, so it asks once).
6. So you don't have to start it by hand: `uv run momentum-phone autostart on` (`off` to undo).

**When the laptop is asleep or off**, the app still opens, shows the last numbers it saw, and keeps what
you log. It sends it the next time it's open and can reach the laptop (not in the background), and
sending twice never logs twice.

**Quick try without Tailscale**, at home only: `uv run momentum-phone --lan`, and allow it if Windows
Firewall asks. This is plain HTTP, so anyone on that network could read the key, and the app can't open
while the laptop is off. Run `uv run momentum-phone new-key` afterwards if the network wasn't yours.

`momentum-phone link` shows the code again; `momentum-phone new-key` signs every phone out (restart the
server after it). The phone can read and log, and delete single entries; it can't delete habits or
export your history. The key is kept in `.momentum_data/phone.json`.

## Logging by talking to Claude Code

`uv run momentum install-skill` writes a Claude Code skill to `~/.claude/skills/momentum/SKILL.md`.
After that, in any Claude Code session (typed or dictated):

- *"Log 3 glasses of water, a 5k run, 10 minutes of meditation and mood 7."*
- *"I went to the gym yesterday. Leg day."*
- *"Actually I've had 6 glasses today, not 8."* (Claude replaces the day's total)
- *"Undo that."*
- *"Start tracking piano, 20 minutes a day."* (Claude asks first unless you clearly asked for a new habit)
- *"How consistent have I been this month?"* / *"What's left today?"*

Claude lists your habits, turns what you said into one `momentum log` command, and replies with the
progress lines it prints. Entries it makes show as **Claude** in the app. If any item can't be logged
(an unknown habit, a rating out of range), nothing is logged and Claude asks.

The same commands work in a terminal:

```powershell
uv run momentum habits                           # names, units, targets, aliases, today's progress
uv run momentum log water=3 running=5.2 meditation=10m mood=7
uv run momentum log exercise --date yesterday --note "legs"
uv run momentum log water 6 --set                # replace today's total
uv run momentum today; uv run momentum summary --days 30
uv run momentum entries --days 3; uv run momentum undo; uv run momentum delete 123
uv run momentum add-habit Piano --kind duration --target 20m --alias guitar
uv run momentum templates                        # ready-made habits
```

Dates: `today` (default), `yesterday`, a weekday (`monday` = the most recent one), `last monday`,
`3 days ago`, `2026-12-01` or `1/12` (day/month). Durations: `45`, `45m`, `1h30`, `1.5h`, `1:30`.
Units after a number are ignored (`5km`, `10,000 steps`).

## Workouts and food

```powershell
uv run momentum workout "bench press: 60x8 60x8 62.5x6" "run: 5km 27:30 150bpm"
uv run momentum training; uv run momentum exercise "bench press"
uv run momentum targets --kcal 2200 --protein 140
uv run momentum eat --meal lunch "chicken wrap: 520kcal 35p 50c 18f" --save
uv run momentum food --days 7; uv run momentum undo --food
uv run momentum edit-habit exercise --from workout
uv run momentum edit-habit running --from cardio:km:run
```

- Sets: `60x8` is kg x reps, `100x5x3` kg x reps x sets, `3x8@60` sets x reps at kg, reps alone is
  bodyweight. Cardio time `27:30` is minutes:seconds. Pounds and miles are converted.
- The estimated one-rep max is Epley's formula, `kg x (1 + reps / 30)`, only for sets of 1 to 10 reps.
  It is a guide, not a measurement.
- Calories are worked out as 4/4/9 kcal per gram only when you give protein, carbs and fat but no calories.
- A linked habit with a value logged by hand on a day keeps it, and `eat` / `workout` say so. A day with
  no food logged is "no data" for a food habit, not a day under your calorie limit.
- The habit CSV export leaves filled-in values out; use `export --what training` or `--what food`.

### Importing past workouts

```powershell
uv run momentum export --what training --out workouts.csv
uv run momentum import-training workouts.csv --dry-run    # shows what would happen, writes nothing
uv run momentum import-training workouts.csv
```

- The file is the one the export writes: `date, exercise, kind, reps, weight_kg, distance_km, minutes,
  heart_rate, note, source`, one row per set or cardio effort. To type up old workouts, use the same
  header; `date` and `exercise` must be there, and columns you don't need can be left out.
- All or nothing: one bad row and nothing is written, with the row numbers listed.
- Safe to run twice: rows already logged (same date, exercise, numbers and note) are skipped. Three
  identical sets count as three.
- Exercises you don't have yet are created; check the names in the `--dry-run` for typos. Linked habits
  are filled for the imported days.
- `undo --workout` leaves imports alone; remove rows with `delete-sets` (ids are in `momentum training`).
- Exports from Strong, Hevy and Strava are **not** read: none of the help pages checked (January 2027)
  lists their columns.

## How progress is worked out

Every view (Today, a habit's page, Progress, and the CLI's summary) uses one calculation,
`analytics.evaluate()`:

- **A day's value** combines that day's entries by the habit's setting: added up (default), the latest
  (weight), the highest (a step count logged twice) or the average (ratings). A done/not-done habit is
  done at most once a day.
- **A period's value** (for weekly and monthly targets): the total of its days, or for a done/not-done
  habit, how many days it was done. For measures it's the average / latest / highest.
- **Each period gets a state**: *met*, *missed*, *pending* (the current day/week, still open), *day off*,
  or *no data* (a mood not rated: neither met nor missed). Nothing logged on an added-up habit counts as 0,
  so an *at most* habit (coffee) is met on a day with nothing logged. An *at most* habit that's already
  over its limit today is missed straight away. A first, partial week or month only counts if it was met.
  Without a target, a period counts as met when you logged something.
- **Streak** = consecutive met periods (days off, no-data days and the open period are skipped; a miss
  ends it). **Consistency** = met ÷ (met + missed). **Consistency over time** is the same over a rolling
  window: the last 28 days, 8 weeks or 6 months at each point.
- Logging something before a habit's start date moves the start back, so backfilling works.

## The views, and why these charts

| View | Chart | Why |
|---|---|---|
| Today | one row per habit with its own control: done toggle, − / + stepper, add box, 1-10 buttons, a time picker | Logging is one click; the progress line says where you are in words. |
| | last 7 results as small squares (✓ met, ~ lighter partly met, empty missed, dashed open, dot day off) | Recent consistency without a chart, and it reads without colour. |
| Habit | stat tiles: streak, % of targets met, average, best day (or latest, for measures; the average margin for graded habits) | The headline numbers first. |
| | totals: a column per day (per week beyond 92 days), met in colour, partly met lighter, missed in grey, target (and partly-met threshold) as dashed lines | Days against the target. |
| | measures (weight, mood): the day's value and a 7-day average as lines, on an axis fitted to the values | Change in a level, which columns from zero would flatten. |
| | times of day: the same lines on a clock axis that runs through midnight (later is higher) | A bedtime of 00:20 sits just above 23:50, not 23 hours below it. |
| | rolling consistency line with an 80% reference | Whether the habit is getting steadier. |
| | calendar: filled = met, lighter = partly met, outlined = missed, dot = day off (or shaded by amount when that's the point) | Streaks and weekday patterns. |
| Progress | weekly share of all targets met, as a line | Overall consistency over time. |
| | calendar shaded by the share of daily targets met | Good and bad days at a glance. |
| | habits ranked by consistency, each with a sparkline, its last 14 results and its streak | Comparing habits: the longest bar wins. |

Each habit keeps one colour everywhere (picked when it's created, changeable). The palette is
Finigan's, checked with the dataviz validator in light and dark mode. Status always comes with a symbol
or a word (✓ / ✗, "target met"), not colour alone.

## Hub contract (v1)

The same contract as Finigan and TheInformantGUI (`hubcontract.py` is a verbatim copy). The backend:
- listens on `127.0.0.1:{port}` and answers `GET /health` without a token;
- requires the session token on everything else, as the `X-Hub-Token` header only (never `?token=`).
  It's never optional: `momentum-api` started by hand without `HUB_TOKEN` makes one and prints a link;
- refuses non-loopback `Host` headers;
- allows cross-origin calls and framing only from `HUB_ORIGIN` (the hub; `--dev` adds the Vite dev
  server). With none, it's same-origin only;
- sends security headers: a self-only CSP, nosniff, no referrer, `no-store` on `/api`. `/docs` only
  with `--dev`.

The UI is the iframe page at `/#token={token}`.
`initialView` can be `today`, `progress`, `habits`, `history`, `settings` or `habit:<id>`.

The CLI doesn't go through the API: it opens the same SQLite file (WAL mode, busy timeout), so it
works whether or not the app is running. The UI polls `/api/status` every 4 seconds and reloads when
the revision changes, showing a notice when the change came from Claude or the CLI.

The desktop app (`momentum-gui`) uses a stable port, 47619 (`MOMENTUM_GUI_PORT`).
Data lives in `.momentum_data/momentum.sqlite3` (`MOMENTUM_DATA_DIR`).
# Momentum
