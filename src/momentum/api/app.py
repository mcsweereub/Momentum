"""Momentum's local API (hub backend contract v1: loopback only, /health open, token on the rest)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, timedelta
from importlib.metadata import version
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .. import APP_ID, analytics, demo, quick, transfer
from .. import habits as H
from ..hubcontract import HubGuard, SecurityHeaders
from ..store import Store, decode_entry, now
from ..templates import TEMPLATES
from . import fitness

DATE_RX = r"^\d{4}-\d{2}-\d{2}$"


CLIENT_ID_RX = r"^[A-Za-z0-9-]{8,64}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DeriveIn(Strict):
    type: Literal["sleep", "food", "workout", "cardio"] = "sleep"
    bed: int | None = None
    wake: int | None = None
    field: Literal["kcal", "protein", "carbs", "fat", "fibre", "km", "min"] | None = None
    exercise: int | None = None


class HabitIn(Strict):
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["check", "count", "amount", "duration", "scale", "time"] = "check"
    unit: str = Field(default="", max_length=20)
    aggregate: Literal["sum", "avg", "last", "max"] | None = None
    goal: Literal["at_least", "at_most", "between", "none"] = "at_least"
    target: float | None = Field(default=None, ge=0, le=1e9)
    target_hi: float | None = Field(default=None, ge=0, le=1e9)
    caveat: str = Field(default="", max_length=200)
    derive: DeriveIn | None = None
    partial: float | None = Field(default=None, ge=0, le=1e9)
    partial_label: str | None = Field(default=None, max_length=40)
    period: Literal["day", "week", "month"] = "day"
    days: int = Field(default=127, ge=1, le=127)
    scale_max: int = Field(default=10, ge=2, le=100)
    category: str = Field(default="", max_length=40)
    color: int | None = Field(default=None, ge=0, le=7)
    aliases: list[str] = Field(default_factory=list, max_length=12)
    description: str = Field(default="", max_length=300)


class HabitPatch(Strict):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    kind: Literal["check", "count", "amount", "duration", "scale", "time"] | None = None
    unit: str | None = Field(default=None, max_length=20)
    aggregate: Literal["sum", "avg", "last", "max"] | None = None
    goal: Literal["at_least", "at_most", "between", "none"] | None = None
    target: float | None = Field(default=None, ge=0, le=1e9)
    target_hi: float | None = Field(default=None, ge=0, le=1e9)
    caveat: str | None = Field(default=None, max_length=200)
    derive: DeriveIn | None = None
    partial: float | None = Field(default=None, ge=0, le=1e9)
    partial_label: str | None = Field(default=None, max_length=40)
    period: Literal["day", "week", "month"] | None = None
    days: int | None = Field(default=None, ge=1, le=127)
    scale_max: int | None = Field(default=None, ge=2, le=100)
    category: str | None = Field(default=None, max_length=40)
    color: int | None = Field(default=None, ge=0, le=7)
    aliases: list[str] | None = Field(default=None, max_length=12)
    description: str | None = Field(default=None, max_length=300)
    archived: bool | None = None


class OrderIn(Strict):
    ids: list[int] = Field(min_length=1, max_length=500)


class EntryIn(Strict):
    habit_id: int
    value: float | None = Field(default=None, ge=-1e9, le=1e9)
    date: str | None = Field(default=None, pattern=DATE_RX)
    note: str = Field(default="", max_length=500)
    mode: Literal["add", "set"] = "add"
    tags: list[str] = Field(default_factory=list, max_length=8)
    client_id: str | None = Field(default=None, pattern=CLIENT_ID_RX)


class EntryPatch(Strict):
    value: float | None = Field(default=None, ge=0, le=1e9)
    note: str | None = Field(default=None, max_length=500)
    date: str | None = Field(default=None, pattern=DATE_RX)


class SettingsIn(Strict):
    week_start: Literal["mon", "sun"] | None = None
    review_dismissed: str | None = Field(default=None, pattern=r"^(\d{4}-\d{2}-\d{2})?$")


class BreakIn(Strict):
    first_day: str = Field(pattern=DATE_RX)
    last_day: str = Field(pattern=DATE_RX)
    kind: Literal["vacation", "sick", "other"] = "vacation"
    label: str = Field(default="", max_length=60)
    habits: list[int] = Field(default_factory=list, max_length=100)


class RoutineItemIn(Strict):
    habit_id: int
    value: str | None = Field(default=None, max_length=20)


class RoutineIn(Strict):
    name: str = Field(min_length=1, max_length=60)
    aliases: list[str] = Field(default_factory=list, max_length=12)
    items: list[RoutineItemIn] = Field(min_length=1, max_length=30)


class DayIn(Strict):
    date: str | None = Field(default=None, pattern=DATE_RX)
    client_id: str | None = Field(default=None, pattern=CLIENT_ID_RX)


class QuickIn(Strict):
    text: str = Field(min_length=1, max_length=500)
    date: str | None = Field(default=None, pattern=DATE_RX)
    dry_run: bool = False
    tags: list[str] = Field(default_factory=list, max_length=8)
    client_id: str | None = Field(default=None, pattern=CLIENT_ID_RX)


class ImportIn(Strict):
    csv: str = Field(min_length=1, max_length=5_000_000)
    habit: str | None = Field(default=None, max_length=60)
    date_col: str | None = Field(default=None, max_length=60)
    value_col: str | None = Field(default=None, max_length=60)
    habit_col: str | None = Field(default=None, max_length=60)
    mode: Literal["add", "set"] = "set"
    dry_run: bool = False


def _day(s: str | None, default: date) -> date:
    if not s:
        return default
    try:
        return date.fromisoformat(s)
    except ValueError as e:
        raise HTTPException(422, f"not a date: {s}") from e


def create_app(store: Store, *, token: str, origins: list[str] | None = None, docs: bool = False,
               static_dir: Path | None = None, today=None):
    """`today`: a function returning the date (tests pin it); defaults to the real local date."""
    today_fn = today or date.today

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        store.close()

    app = FastAPI(title="Momentum API", version=version("momentum"), lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url=None, openapi_url="/openapi.json" if docs else None)

    def once(client_id: str | None, write):
        """Run `write` unless a write with this id already happened (then None). The phone app
        resends anything it didn't get an answer to; the id and the entry commit together."""
        if not client_id:
            return write()
        with store.transaction():
            if store.one("SELECT 1 AS x FROM client_ops WHERE id = ?", (client_id,)):
                return None
            result = write()
            store.x("INSERT INTO client_ops(id, created_at) VALUES (?, ?)", (client_id, now()))
        return result

    @app.exception_handler(H.HabitError)
    async def habit_error(_req: Request, e: H.HabitError):
        body: dict[str, Any] = {"detail": str(e)}
        if isinstance(e, H.Ambiguous | H.NotFound):
            body["candidates"] = e.names
        return JSONResponse(body, status_code=404 if isinstance(e, H.NotFound) else 422)

    def habit_or_404(hid: int) -> dict[str, Any]:
        h = store.habit(hid)
        if not h:
            raise HTTPException(404, "no such habit")
        return h

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "app": APP_ID, "version": version("momentum")}

    # -- status & settings ---------------------------------------------------------------------
    @app.get("/api/status")
    def status() -> dict[str, Any]:
        """Cheap: the UI polls it to notice changes made elsewhere (the CLI, Claude Code)."""
        last = store.one(
            "SELECT e.id, e.date, e.value, e.source, e.created_at, h.name AS habit, h.id AS habit_id FROM entries e "
            "JOIN habits h ON h.id = e.habit_id ORDER BY e.id DESC LIMIT 1")
        counts = store.one("SELECT (SELECT COUNT(*) FROM habits WHERE archived = 0) AS habits,"
                           " (SELECT COUNT(*) FROM entries) AS entries") or {}
        return {"app": APP_ID, "revision": store.revision(), "today": today_fn().isoformat(), "habits": counts.get("habits", 0),
                "entries": counts.get("entries", 0), "demo": store.has_demo(), "settings": store.settings(), "last_entry": last}

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        return {"settings": store.settings()}

    @app.put("/api/settings")
    def put_settings(body: SettingsIn) -> dict[str, Any]:
        return {"settings": store.save_settings(body.model_dump(exclude_none=True))}

    # -- habits --------------------------------------------------------------------------------
    @app.get("/api/templates")
    def templates() -> dict[str, Any]:
        return {"templates": TEMPLATES}

    @app.get("/api/habits")
    def list_habits(archived: bool = False) -> dict[str, Any]:
        t = today_fn()
        ws = store.week_start()
        out = []
        for h in store.habits(include_archived=archived):
            ev = analytics.evaluate(store, h, today=t, week_start=ws)
            c = analytics.card(store, h, ev, history=14)
            c["entries_total"] = (store.one("SELECT COUNT(*) AS n FROM entries WHERE habit_id = ?", (h["id"],)) or {}).get("n", 0)
            out.append(c)
        return {"habits": out}

    @app.post("/api/habits")
    def create_habit(body: HabitIn) -> dict[str, Any]:
        values = body.model_dump(exclude_none=True)
        return {"habit": H.create_habit(store, values, today=today_fn())}

    @app.get("/api/habits/{hid}")
    def get_habit(hid: int) -> dict[str, Any]:
        return {"habit": habit_or_404(hid)}

    @app.put("/api/habits/{hid}")
    def update_habit(hid: int, body: HabitPatch) -> dict[str, Any]:
        habit_or_404(hid)
        values = body.model_dump(exclude_unset=True)
        if values.get("goal") == "none":
            values["target"] = None
            values["partial"] = None
        if values.get("goal") not in (None, "between"):
            values["target_hi"] = None
        return {"habit": H.update_habit(store, hid, values)}

    @app.delete("/api/habits/{hid}")
    def delete_habit(hid: int) -> dict[str, Any]:
        habit_or_404(hid)
        H.delete_habit(store, hid)
        return {"ok": True}

    @app.put("/api/habits-order")
    def reorder(body: OrderIn) -> dict[str, Any]:
        with store.transaction():
            for i, hid in enumerate(body.ids):
                store.x("UPDATE habits SET sort = ? WHERE id = ?", (i + 1, hid))
        return {"ok": True}

    @app.get("/api/habits/{hid}/stats")
    def stats(hid: int, date_from: str | None = None, date_to: str | None = None) -> dict[str, Any]:
        h = habit_or_404(hid)
        t = today_fn()
        return analytics.habit_stats(store, h, _day(date_from, t - timedelta(days=89)), _day(date_to, t), today=t)

    # -- logging -------------------------------------------------------------------------------
    @app.get("/api/today")
    def today_page(day: str | None = None) -> dict[str, Any]:
        t = today_fn()
        on = _day(day, t)
        if on > t:
            raise HTTPException(422, "that day hasn't happened yet")
        return analytics.today_view(store, on, today=t)

    @app.post("/api/entries")
    def add_entry(body: EntryIn) -> dict[str, Any]:
        h = habit_or_404(body.habit_id)
        t = today_fn()
        res = once(body.client_id, lambda: H.log(store, h, body.value, day=body.date or t.isoformat(), note=body.note,
                                                 mode=body.mode, source="app", today=t, tags=body.tags))
        if res is None:
            return {"duplicate": True}
        ev = analytics.evaluate(store, h, today=t)
        return {**res, "card": analytics.card(store, h, ev, date.fromisoformat(res["date"]))}

    @app.get("/api/entries")
    def list_entries(habit_id: int | None = None, date_from: str | None = None, date_to: str | None = None,
                     source: str | None = None, tag: str | None = None, limit: int = 200, offset: int = 0) -> dict[str, Any]:
        where, args = ["1=1"], []
        if habit_id is not None:
            where.append("e.habit_id = ?")
            args.append(habit_id)
        if date_from:
            where.append("e.date >= ?")
            args.append(_day(date_from, today_fn()).isoformat())
        if date_to:
            where.append("e.date <= ?")
            args.append(_day(date_to, today_fn()).isoformat())
        if source:
            if source not in H.SOURCES:
                raise HTTPException(422, "unknown source")
            where.append("e.source = ?")
            args.append(source)
        if tag:
            where.append("EXISTS (SELECT 1 FROM json_each(e.tags) WHERE json_each.value = ?)")
            args.append(tag.strip().lower())
        w = " AND ".join(where)
        total = (store.one(f"SELECT COUNT(*) AS n FROM entries e WHERE {w}", args) or {}).get("n", 0)
        rows = store.q(
            f"SELECT e.*, h.name AS habit, h.kind, h.unit, h.color, h.scale_max FROM entries e JOIN habits h ON h.id = e.habit_id"
            f" WHERE {w} ORDER BY e.date DESC, e.id DESC LIMIT ? OFFSET ?",
            [*args, max(1, min(limit, 1000)), max(0, offset)])
        return {"entries": [decode_entry(r) for r in rows], "total": total}

    @app.get("/api/tags")
    def tags() -> dict[str, Any]:
        rows = store.q("SELECT json_each.value AS tag, COUNT(*) AS n FROM entries, json_each(entries.tags) GROUP BY tag ORDER BY n DESC")
        return {"tags": rows}

    @app.patch("/api/entries/{eid}")
    def patch_entry(eid: int, body: EntryPatch) -> dict[str, Any]:
        return {"entry": H.update_entry(store, eid, value=body.value, note=body.note, day=body.date, today=today_fn())}

    @app.delete("/api/entries/{eid}")
    def delete_entry(eid: int) -> dict[str, Any]:
        if not H.delete_entry(store, eid):
            raise HTTPException(404, "no such entry")
        return {"ok": True}

    @app.post("/api/quick")
    def quick_log(body: QuickIn) -> dict[str, Any]:
        """Typed logging: '3 water, gym, bed 23:40'. dry_run shows what each piece became."""
        t = today_fn()
        items, problems = quick.parse(store, body.text)
        if body.dry_run or problems or not items:
            return {"items": items, "problems": problems, "logged": []}
        res = once(body.client_id, lambda: H.log_many(
            store, [{"habit": i["habit"], "value": i["value"], "date": body.date, "tags": body.tags} for i in items],
            source="app", today=t))
        if res is None:
            return {"items": items, "problems": [], "logged": [], "duplicate": True}
        return {"items": items, "problems": [], "logged": [{"habit": r["habit"]["name"], "date": r["date"],
                                                            "value": H.fmt_value(r["habit"], r["value"])} for r in res]}

    # -- routines --------------------------------------------------------------------------------
    @app.get("/api/routines")
    def list_routines(day: str | None = None) -> dict[str, Any]:
        on = _day(day, today_fn()).isoformat()
        out = []
        for r in store.routines():
            done = all(store.one("SELECT 1 AS x FROM entries WHERE habit_id = ? AND date = ?", (i["habit_id"], on)) for i in r["items"])
            out.append({**r, "done": done})
        return {"routines": out}

    @app.post("/api/routines")
    def create_routine(body: RoutineIn) -> dict[str, Any]:
        return {"routine": H.create_routine(store, body.model_dump())}

    @app.put("/api/routines/{rid}")
    def update_routine(rid: int, body: RoutineIn) -> dict[str, Any]:
        return {"routine": H.update_routine(store, rid, body.model_dump())}

    @app.delete("/api/routines/{rid}")
    def delete_routine(rid: int) -> dict[str, Any]:
        if not H.delete_routine(store, rid):
            raise HTTPException(404, "no such routine")
        return {"ok": True}

    @app.post("/api/routines/{rid}/log")
    def log_routine(rid: int, body: DayIn) -> dict[str, Any]:
        r = next((x for x in store.routines() if x["id"] == rid), None)
        if not r:
            raise HTTPException(404, "no such routine")
        res = once(body.client_id, lambda: H.log_many(store, [{"habit": r["name"], "date": body.date}], source="app",
                                                      today=today_fn()))
        if res is None:
            return {"logged": [], "duplicate": True}
        return {"logged": [{"habit": x["habit"]["name"], "date": x["date"]} for x in res]}

    # -- breaks ----------------------------------------------------------------------------------
    @app.get("/api/breaks")
    def list_breaks() -> dict[str, Any]:
        return {"breaks": [{**b, "words": H.break_words(store, b)} for b in store.breaks()]}

    @app.post("/api/breaks")
    def add_break(body: BreakIn) -> dict[str, Any]:
        return {"break": H.add_break(store, body.first_day, body.last_day, kind=body.kind, label=body.label,
                                     habit_ids=body.habits, today=today_fn())}

    @app.delete("/api/breaks/{bid}")
    def delete_break(bid: int) -> dict[str, Any]:
        if not H.delete_break(store, bid):
            raise HTTPException(404, "no such break")
        return {"ok": True}

    # -- review, insights, export / import -------------------------------------------------------
    @app.get("/api/review")
    def week_review(week: str | None = None) -> dict[str, Any]:
        return analytics.review(store, today=today_fn(), week=_day(week, today_fn()) if week else None)

    @app.get("/api/insights")
    def insights(date_from: str | None = None, date_to: str | None = None) -> dict[str, Any]:
        t = today_fn()
        return analytics.insights(store, _day(date_from, t - timedelta(days=89)), _day(date_to, t), today=t)

    @app.get("/api/export.csv")
    def export(what: Literal["habits", "training", "food"] = "habits") -> PlainTextResponse:
        text = transfer.export_csv(store) if what == "habits" else transfer.export_log(store, what)
        name = f"momentum-{'' if what == 'habits' else what + '-'}{today_fn().isoformat()}.csv"
        return PlainTextResponse(text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.post("/api/import")
    def import_rows(body: ImportIn) -> dict[str, Any]:
        return transfer.import_csv(store, body.csv, habit=body.habit, date_col=body.date_col, value_col=body.value_col,
                                   habit_col=body.habit_col, mode=body.mode, dry_run=body.dry_run, today=today_fn())

    # -- progress ------------------------------------------------------------------------------
    @app.get("/api/progress")
    def progress(date_from: str | None = None, date_to: str | None = None) -> dict[str, Any]:
        t = today_fn()
        return analytics.progress(store, _day(date_from, t - timedelta(days=89)), _day(date_to, t), today=t)

    fitness.register(app, store, today_fn)

    # -- demo ----------------------------------------------------------------------------------
    @app.post("/api/demo")
    def load_demo() -> dict[str, Any]:
        try:
            return demo.load(store, today=today_fn())
        except demo.DemoError as e:
            raise HTTPException(409, str(e)) from e

    @app.delete("/api/demo")
    def clear_demo() -> dict[str, Any]:
        return demo.clear(store)

    # The page shell and assets hold no data and must load before the UI can send the token.
    if static_dir and (static_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="ui")
    guarded = HubGuard(app, token, open_paths={"/", "/index.html", "/favicon.svg"}, open_prefixes=("/assets/",))
    origins = list(origins or [])
    secured = SecurityHeaders(guarded, origins=origins)
    if not origins:
        return secured  # same origin only (the desktop window loads the UI from this server)
    # The hub (or Vite dev server) is another loopback origin. CORS sits outside the guard so
    # preflights, which never carry the token, are answered.
    return CORSMiddleware(secured, allow_origins=origins, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                          allow_headers=["X-Hub-Token", "Content-Type"])
