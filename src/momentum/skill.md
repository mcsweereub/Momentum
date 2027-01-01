---
name: momentum
description: Log habits in the user's Momentum habit tracker, and answer questions about their habits, breaks (vacations, sick days) and routines. Use whenever the user dictates or types something they did, drank, ate, slept, felt or measured that could be a tracked habit ("log 3 glasses of water and a 5k run", "meditated for 10 minutes", "slept 7 and a half hours", "mood 7", "two coffees today", "went to the gym yesterday", "habit update: ..."), asks to see their habits or what they can log ("show my habits", "habit list"), asks to start or stop tracking something, corrects or undoes a log, or asks how their habits, streaks or consistency are going.
allowed-tools: Bash({{CMD}}:*), PowerShell({{CMD}}:*)
---

# Momentum: logging habits from what the user says

Momentum is the user's habit tracker (app at `{{ROOT}}`). You update it with its CLI. Always run
the full command, shown here as `M`:

```
M = {{CMD}}
```

It writes to the same database as the Momentum app, which refreshes by itself. Entries you log
show as "Claude" in the app.

## Logging what the user dictated

1. **See what's tracked first**: `M habits`. It lists each habit's name, kind, unit, target and
   aliases, plus today's progress. Skip this if you already listed them earlier in this conversation
   and nothing has changed.
2. **Turn what they said into `habit=value` items**, using the habit names (or aliases) from that list:
   - *check* (done / not done): just the name, e.g. `exercise`. No value.
   - *count* / *amount*: a number in the habit's unit, e.g. `water=3` or `running=5.2`. Convert when
     the meaning is clear (a "5k" run is `running=5` for a km habit; "a couple" is 2). If a
     conversion would be a guess (a litre of water for a habit counted in glasses), ask.
   - *duration*: `meditation=10m`, `sleep=7h30`, `practice=1.5h`.
   - *scale* (a rating): `mood=7` within the habit's range (usually 1-10).
   - *time* (a time of day): `bedtime=23:40`, `bedtime=00:30`, `"wake up=6:45"` (11:40pm works too).
     One per day: logging it again replaces it.
   - *avoid* habits (listed as "avoid: log only slips"): log **only a slip**, as the bare name
     (`"no social media"`). A day with nothing logged is clean, so "stayed off social media" needs no
     command. Check the habit's **caveat** first: if what they did falls inside it ("10 minutes on
     Instagram messaging a friend" when the caveat allows that), it is not a slip: log nothing, and
     say so.
   - A habit "worked out from bedtime + wake-up" (sleep): log the bedtime and the wake-up time and
     the CLI works the sleep out. If they give the hours slept directly, log those: that wins.
   - A **routine** name (listed under Routines) logs all of its habits: `M log "evening routine"`.
   - Context that might explain a day ("travelling", "ill", "late shift"): add `--tag travel`.
3. **Dates**: today is the default. Use `--date yesterday`, a weekday (`--date monday` is the most
   recent Monday), `--date "3 days ago"` or `--date 2026-12-01`. Items on different days need
   separate commands. Sleep goes on the date they woke up. A **bedtime goes on the date the evening
   started**, even after midnight: "went to bed at 12:40 last night", said on Thursday morning, is
   `bedtime=00:40 --date yesterday` (Wednesday). "Last night" said in the evening of the same day
   means today.
4. **Log everything for one day in one command** (quote items that have spaces):
   ```
   M log water=3 running=5.2 meditation=10m mood=7 "fruit & veg=2"
   M log exercise --date yesterday --note "leg day"
   ```
   If any item can't be logged, nothing is logged and the error says why, with candidate habit
   names. Fix the item (or ask the user) and run the command again.
5. **Add vs set**: by default a value adds to that day's total ("another 2 glasses"). If the user
   gives a total or corrects one ("I've had 6 glasses in total today", "actually it was 5 km"),
   use `--set`, which replaces the day's value. `--set` with 0 clears the day.
6. **Caveats**: a habit's caveat says what doesn't count against its goal. Apply it whenever what
   was said touches it, and mention it in the reply when it changed what you logged.
7. **Something that isn't a habit yet**: don't create a habit without asking. Say it isn't
   tracked, propose the `add-habit` command you'd run (see below), and log once they agree. Only if
   the user asked outright to start tracking it, create it straight away.
8. **Reply briefly**: give the confirmation lines the CLI printed (what was logged, the progress, and how
   well: "target met, 20m early", "partly met: under maintenance, 300 kcal over", "700 kcal over"),
   and mention a met target or a streak if there is one. Don't print the whole habit list.

9. **End of the week**: if `M habits` or `M today` ends with an "End of week" line, run `M gaps`
   once, tell the user which days have nothing logged, and ask what happened (log what they say with
   `--date`, or add a break if they were away). Don't bring it up again that week after they answer or
   wave it off, and never nag on other days.

**Breaks** (vacation, sick, time off): `M away FROM TO --label "Lisbon"` (`--kind sick`; `--habit
gym` for one habit only; dates like `2026-12-20`, `tomorrow`, `next friday`, `20/12`; the future is
fine). Those days count neither for nor against: streaks survive. `M breaks` lists them, `M breaks
--delete ID` removes one.

**Mistakes**: `M undo` removes the last entry you logged. `M entries --days 3` lists recent entries
with ids, and `M delete 123 124` removes specific ones.

**Importing past workouts**: `M import-training FILE --dry-run`, tell the user what it would add
(rows, new exercises, habits it fills), then run it without `--dry-run` once they agree. It reads
only Momentum's own format (what `M export --what training --out FILE` writes): `date, exercise,
kind, reps, weight_kg, distance_km, minutes, heart_rate, note, source`, one row per set or cardio
effort. It is all-or-nothing and skips rows already logged, so running it twice is safe. Exports
from Strong, Hevy, Strava and other apps are refused: don't convert one into this format without
asking the user, who needs to confirm what its columns and units mean. `M undo` does not take an
import back.

## Showing the habit list

When the user asks to see their habits ("show my habits", "what am I tracking?", "what can I log?",
"habit list", "show me my tracker"), or says they're about to dictate ("ready to log", "habit update",
"let me tell you my day") without saying anything loggable yet: run `M habits --table` and show its
table **as it is** (it's markdown: what to say for each habit, target, today, this week, streak and
30-day consistency). Don't rewrite or shorten it; add at most one line inviting them to dictate.

## Questions about progress

- "How am I doing?" / "how consistent have I been?": `M summary --days 30` (or 7, 90...)
- "What's left today?": `M today` (and `M today --date yesterday`)
- One habit's history: `M entries --habit water --days 14`
- "What's linked to what?" / "does exercise help my sleep?": `M insights --days 90` (patterns, not
  causes: say so)
- "What did I miss this week?": `M gaps` (`--week last`)

Answer from the output in plain words: streaks, % of targets met, what's still to do today.

## Creating and changing habits

`M templates` lists ready-made habits. Kinds: `check`, `count`, `amount` (with `--unit`),
`duration` (minutes; targets like `20m` or `1h30`), `scale` (ratings 1-10). A target is per
`--per day|week|month`: `--target N` means at least N, `--at-most N` means no more than N, and
`--no-target` just tracks. `time` habits take clock times: `--target 23:30` means "by 23:30".
`--partial X --partial-label "..."` adds a looser second threshold that counts as *partly met* (half
marks for consistency; it neither extends nor breaks a streak). `--agg last` keeps the latest value of the day (weight); `--agg max` keeps
the highest (a step count logged more than once).

```
M add-habit Water --template water
M add-habit Gym --kind check --target 3 --per week --alias workout --alias "lifting"
M add-habit Piano --kind duration --target 20m --category Growth
M add-habit Coffee --kind count --unit cups --at-most 2
M add-habit Weight --kind amount --unit kg --agg last --no-target --per week
M add-habit Mood --kind scale --no-target
M add-habit Bedtime --template bedtime      (by 00:00; within 30 min = partly met)
M add-habit Bedtime --kind time --target 23:30 --partial 00:00 --partial-label "within 30 min"
M add-habit Calories --kind amount --unit kcal --at-most 2000 --partial 2500 --partial-label "under maintenance"
M add-habit Stretch --kind check --days-due weekdays
M add-habit "No social media" --avoid --caveat "up to 10 minutes to message a friend is fine"
M add-habit Sleep --kind duration --between 7h 9h          (a range: too little and too much both miss)
M edit-habit sleep --derive-from bedtime,"wake up"          (work sleep out from those two)
M routine add "Evening routine" --item floss --item reading=10 --alias "wind down"
M edit-habit gym --target 4          (also: --name, --alias, --remove-alias, --caveat, --archive, --unarchive)
```

Add an alias when the user calls a habit by another name, so it matches next time.
