"""Workout and food routes (registered by app.create_app, behind the same token guard)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import food, training
from ..store import Store

DATE_RX = r"^\d{4}-\d{2}-\d{2}$"
Number = float | None


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExerciseSetsIn(Strict):
    exercise: str = Field(min_length=1, max_length=60)
    sets: str = Field(min_length=1, max_length=400)
    note: str = Field(default="", max_length=500)


class WorkoutIn(Strict):
    items: list[ExerciseSetsIn] = Field(min_length=1, max_length=30)
    date: str | None = Field(default=None, pattern=DATE_RX)
    new: bool = False


class FoodValues(Strict):
    name: str = Field(min_length=1, max_length=80)
    kcal: Number = Field(default=None, ge=0, le=20_000)
    protein: Number = Field(default=None, ge=0, le=2_000)
    carbs: Number = Field(default=None, ge=0, le=2_000)
    fat: Number = Field(default=None, ge=0, le=2_000)
    fibre: Number = Field(default=None, ge=0, le=2_000)


class FoodItemIn(FoodValues):
    servings: float = Field(default=1, gt=0, le=100)


class EatIn(Strict):
    items: list[FoodItemIn] = Field(min_length=1, max_length=30)
    date: str | None = Field(default=None, pattern=DATE_RX)
    meal: Literal["", "breakfast", "lunch", "dinner", "snack"] = ""
    estimated: bool = False
    save: bool = False


class TargetsIn(Strict):
    kcal: Number = Field(default=None, gt=0, le=20_000)
    protein: Number = Field(default=None, gt=0, le=2_000)
    carbs: Number = Field(default=None, gt=0, le=2_000)
    fat: Number = Field(default=None, gt=0, le=2_000)
    fibre: Number = Field(default=None, gt=0, le=2_000)


def register(app: FastAPI, store: Store, today_fn: Callable[[], date]) -> None:
    def day(s: str | None, default: date) -> date:
        if not s:
            return default
        try:
            return date.fromisoformat(s)
        except ValueError as e:
            raise HTTPException(422, f"not a date: {s}") from e

    def span(date_from: str | None, date_to: str | None, days: int) -> tuple[date, date]:
        t = today_fn()
        to = min(day(date_to, t), t)
        return min(day(date_from, to - timedelta(days=days - 1)), to), to

    # -- workouts --------------------------------------------------------------------------------
    @app.get("/api/training")
    def get_training(date_from: str | None = None, date_to: str | None = None) -> dict[str, Any]:
        a, b = span(date_from, date_to, 84)
        # "all" asks from 2000: the overview starts at the first workout
        return training.overview(store, a, b, today=today_fn())

    @app.post("/api/training")
    def add_workout(body: WorkoutIn) -> dict[str, Any]:
        return training.log_workout(store, [i.model_dump() for i in body.items], day=body.date, source="app", today=today_fn(),
                                    create=body.new)

    @app.delete("/api/training/{row_id}")
    def delete_set(row_id: int) -> dict[str, Any]:
        if not training.delete_rows(store, [row_id]):
            raise HTTPException(404, "no such set")
        return {"ok": True}

    @app.get("/api/exercises/{ex_id}")
    def exercise_history(ex_id: int) -> dict[str, Any]:
        return training.history(store, ex_id, today=today_fn())

    @app.delete("/api/exercises/{ex_id}")
    def delete_exercise(ex_id: int) -> dict[str, Any]:
        training.delete_exercise(store, ex_id)
        return {"ok": True}

    # -- food --------------------------------------------------------------------------------------
    @app.get("/api/food")
    def food_day(on: str | None = None) -> dict[str, Any]:
        t = today_fn()
        return food.day_view(store, min(day(on, t), t), today=t)

    @app.get("/api/food/trend")
    def food_trend(date_from: str | None = None, date_to: str | None = None) -> dict[str, Any]:
        a, b = span(date_from, date_to, 30)
        return food.trend(store, a, b, today=today_fn())

    @app.post("/api/food")
    def eat(body: EatIn) -> dict[str, Any]:
        return food.log_food(store, [i.model_dump(exclude_none=True) for i in body.items], day=body.date, meal=body.meal,
                             source="app", today=today_fn(), estimated=body.estimated, save=body.save)

    @app.delete("/api/food/{row_id}")
    def delete_eaten(row_id: int) -> dict[str, Any]:
        if not food.delete_rows(store, [row_id]):
            raise HTTPException(404, "no such food entry")
        return {"ok": True}

    @app.delete("/api/foods/{food_id}")
    def forget_food(food_id: int) -> dict[str, Any]:
        if not food.delete_food(store, food_id):
            raise HTTPException(404, "no such saved food")
        return {"ok": True}

    @app.put("/api/food-targets")
    def targets(body: TargetsIn) -> dict[str, Any]:
        return {"habits": food.set_targets(store, body.model_dump(exclude_none=True), today=today_fn())}
