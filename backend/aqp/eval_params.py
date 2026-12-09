"""Versioned settings for the live stage evaluation."""

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from aqp.accounts import require_admin
from aqp.store import audit, connection

DEFAULT_WEIGHTS = {
    "培养中期": {"mentor_weight": 15, "progress_weight": 35, "research_weight": 50},
    "论文评阅期": {"mentor_weight": 15, "progress_weight": 20, "research_weight": 35, "thesis_weight": 30},
}
DEFAULT_TOP = 90
DEFAULT_WARNING = 60

Weight = Annotated[int, Field(strict=True)]
Stage = Literal["培养中期", "论文评阅期"]


class EvalParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weights: dict[Stage, dict[str, Weight]]
    top_threshold: float = Field(strict=True, allow_inf_nan=False)
    warning_threshold: float = Field(strict=True, allow_inf_nan=False)


def thresholds(db: sqlite3.Connection) -> tuple[float, float]:
    row = db.execute(
        """SELECT top_threshold, warning_threshold FROM evaluation_param_versions
           ORDER BY version DESC LIMIT 1"""
    ).fetchone()
    return (row["top_threshold"], row["warning_threshold"]) if row else (DEFAULT_TOP, DEFAULT_WARNING)


def params_snapshot(db: sqlite3.Connection) -> dict[str, Any]:
    history = [
        {**dict(row), "weights": json.loads(row["weights"])}
        for row in db.execute(
            """SELECT p.*, u.username AS actor FROM evaluation_param_versions p
               LEFT JOIN users u ON u.id=p.actor_id ORDER BY p.version DESC"""
        )
    ]
    if history:
        current = {key: history[0][key] for key in (
            "version", "weights", "top_threshold", "warning_threshold",
        )}
    else:
        weights = {}
        for stage, defaults in DEFAULT_WEIGHTS.items():
            row = db.execute(
                """SELECT u.* FROM stage_simulation_unified_weights u
                   JOIN stage_simulation_rules r USING (cycle, stage)
                   WHERE u.stage=? ORDER BY r.cutoff DESC, r.cycle DESC LIMIT 1""", (stage,),
            ).fetchone()
            weights[stage] = {key: row[key] for key in defaults} if row else defaults
        current = {"version": 0, "weights": weights, "top_threshold": DEFAULT_TOP, "warning_threshold": DEFAULT_WARNING}
    return {**current, "default_weights": DEFAULT_WEIGHTS, "history": history}


def register_eval_params(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    @app.get("/api/evaluation/params")
    def get_params(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
            db.execute("BEGIN")
            return params_snapshot(db)

    @app.put("/api/evaluation/params")
    def put_params(body: EvalParams, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            require_admin(actor)
            for stage, defaults in DEFAULT_WEIGHTS.items():
                weights = body.weights.get(stage, {})
                if weights.keys() != defaults.keys():
                    raise HTTPException(400, f"{stage}的权重指标不完整或包含不适用指标")
                if sum(weights.values()) != 100:
                    raise HTTPException(400, f"{stage}权重合计必须等于 100%")
                if any(not 0 <= weight <= 100 for weight in weights.values()):
                    raise HTTPException(400, f"{stage}各项权重须为 0–100 的整数")
            if not 0 <= body.warning_threshold < body.top_threshold <= 100:
                raise HTTPException(400, "须满足 0 ≤ 预警阈值 < 拔尖阈值 ≤ 100")

            before = params_snapshot(db)
            if not before["history"]:
                db.execute(
                    """INSERT INTO evaluation_param_versions
                       (version, weights, top_threshold, warning_threshold) VALUES (0, ?, ?, ?)""",
                    (json.dumps(before["weights"], ensure_ascii=False), DEFAULT_TOP, DEFAULT_WARNING),
                )
            version = before["version"] + 1
            db.execute(
                """INSERT INTO evaluation_param_versions
                   (version, weights, top_threshold, warning_threshold, actor_id) VALUES (?, ?, ?, ?, ?)""",
                (version, json.dumps(body.weights, ensure_ascii=False), body.top_threshold,
                 body.warning_threshold, actor["id"]),
            )
            for stage, weights in body.weights.items():
                db.execute(
                    """INSERT INTO stage_simulation_unified_weights
                       (cycle, stage, version, mentor_weight, progress_weight, research_weight, thesis_weight)
                       SELECT cycle, stage, version, ?, ?, ?, ? FROM stage_simulation_rules WHERE stage=?
                       ON CONFLICT (cycle, stage) DO UPDATE SET
                       mentor_weight=excluded.mentor_weight, progress_weight=excluded.progress_weight,
                       research_weight=excluded.research_weight, thesis_weight=excluded.thesis_weight""",
                    (weights["mentor_weight"], weights["progress_weight"], weights["research_weight"],
                     weights.get("thesis_weight", 0), stage),
                )
            audit(db, actor["id"], "evaluation.params.update", "evaluation-params", details={"version": version})
            return params_snapshot(db)
