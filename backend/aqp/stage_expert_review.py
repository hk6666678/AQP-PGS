"""Comparison and append-only expert decisions for simulated stage portraits."""

import hashlib
import json
import sqlite3
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from aqp.eval_params import DEFAULT_TOP, DEFAULT_WARNING

SIMULATION_CANDIDATE_THRESHOLD = DEFAULT_TOP
SIMULATION_PASS_THRESHOLD = DEFAULT_WARNING


def score_tier(
    total: float | None, top: float = DEFAULT_TOP, warning: float = DEFAULT_WARNING,
) -> str | None:
    if total is None:
        return None
    if total >= top:
        return "拔尖学生"
    if total >= warning:
        return "普通学生"
    return "预警学生"


class StageReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["建议列为候选", "不建议列为候选", "待补充材料"]
    reason: str = Field(min_length=1, max_length=2000)
    context: str = Field(min_length=1, max_length=64)


def comparison_snapshot(portrait: dict[str, Any]) -> dict[str, Any]:
    total = portrait["total"]
    candidate = portrait["candidate_recommended"]
    top = portrait.get("top_threshold", DEFAULT_TOP)
    warning = portrait.get("warning_threshold", DEFAULT_WARNING)
    rule_candidate = total >= top if total is not None else None
    status = "原因待核"
    if portrait.get("candidate_model_disagreement"):
        status = "模型分歧 · 交专家复核"
    elif rule_candidate is not None and candidate is not None and portrait["candidate_evidence"] is not None:
        status = "结果一致" if rule_candidate == candidate else "存在分歧"
    return {
        "mode": "simulation",
        "cycle": portrait["cycle"],
        "stage": portrait["stage"],
        "cutoff": portrait["cutoff"],
        "rule_version": portrait["rule_version"],
        "comparison": {
            "rule_total": total,
            "rule_threshold": top,
            "rule_pass_threshold": warning,
            "rule_tier": score_tier(total, top, warning),
            "rule_recommended": rule_candidate,
            "candidate_recommended": candidate,
            "candidate_evidence": portrait["candidate_evidence"],
            "candidate_models": portrait["candidate_models"],
            "status": status,
        },
        "items": [
            {key: item[key] for key in ("name", "score", "weight", "status")}
            for item in portrait["items"] if item["weight"]
        ],
    }


def review_context(snapshot: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def review_history(db: sqlite3.Connection, student_id: int, cycle: str) -> list[dict[str, Any]]:
    return [
        {**dict(row), "snapshot": json.loads(row["snapshot"])}
        for row in db.execute(
            """SELECT id, decision, reason, reviewer_id, reviewer, reviewed_at, snapshot
               FROM simulation_stage_reviews WHERE student_id=? AND cycle=? ORDER BY id DESC""",
            (student_id, cycle),
        )
    ]
