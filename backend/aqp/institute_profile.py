"""Current-cycle institute profile over the existing simulation roster."""

import sqlite3
from collections import Counter
from typing import Any

from aqp.authorization import allowed, has_category_grant, student_allowed
from aqp.eval_params import thresholds
from aqp.portrait_aggregator import (
    _group_directory,
    _groups_for_student,
    load_effective_stage_portrait,
)
from aqp.stage_expert_review import score_tier

CATEGORIES = ("basic", "mentor_groups", "talent_evaluation")
OPERATIONS = ("view", "identity", "analyze")


def institute_portrait(
    db: sqlite3.Connection, actor: int, scope: str, exporting: bool = False,
) -> dict[str, Any]:
    if not all(has_category_grant(db, actor, category, op) for category in CATEGORIES for op in OPERATIONS):
        raise PermissionError
    if exporting and not has_category_grant(db, actor, "talent_evaluation", "export"):
        raise PermissionError
    current = db.execute(
        "SELECT cycle FROM stage_simulation_rules ORDER BY cutoff DESC, cycle DESC LIMIT 1"
    ).fetchone()
    cycle = current["cycle"] if current else None
    groups: dict[str, list[tuple[sqlite3.Row, dict[str, Any]]]] = {}
    seen_students: set[int] = set()
    for student in db.execute(
        """SELECT s.id, s.name, s.college, s.major
           FROM stage_simulation_students e JOIN students s ON s.id=e.student_id
           WHERE e.cycle=? AND s.active=1 ORDER BY e.stage, s.id""",
        (cycle,),
    ):
        if student["id"] in seen_students:
            continue
        if not student_allowed(db, actor, student["id"]) or not all(
            allowed(db, actor, category, op, student["college"], student["major"])
            for category in CATEGORIES for op in OPERATIONS
        ):
            continue
        if exporting and not allowed(db, actor, "talent_evaluation", "export", student["college"], student["major"]):
            continue
        try:
            portrait = load_effective_stage_portrait(db, actor, student["id"], cycle)
        except PermissionError:
            continue
        if portrait is not None and not portrait["thesis_restricted"]:
            seen_students.add(student["id"])
            groups.setdefault(portrait["stage"], []).append((student, portrait))

    top, warning = thresholds(db)
    normal_label = (
        "普通学生（60–89分）" if (top, warning) == (90, 60)
        else f"普通学生（{warning:g}≤分数<{top:g}）"
    )
    stages = []
    group_directory = _group_directory(db)
    for stage, rows in groups.items():
        evaluated = [(student, portrait) for student, portrait in rows if portrait["total"] is not None]
        selected = evaluated if scope == "evaluated" else rows
        due = len(rows)
        denominator = len(selected)
        pending = due - len(evaluated)
        scores = Counter(portrait["total"] for _, portrait in selected if portrait["total"] is not None)
        tiers = Counter(score_tier(portrait["total"], top, warning) for _, portrait in selected)
        overlap = [
            {"id": student["id"], "name": student["name"]}
            for student, portrait in selected if portrait["candidate_recommended"] and portrait["warning_triggered"]
        ]
        stages.append({
            "stage": stage,
            "due": due,
            "evaluated": {"numerator": len(evaluated), "denominator": due},
            "pending": {"numerator": pending, "denominator": due},
            "missing_materials": sum(
                any(item["status"] == "必需材料待补" for item in portrait["items"]) for _, portrait in rows
            ),
            "candidate": {
                "numerator": sum(bool(portrait["candidate_recommended"]) for _, portrait in selected),
                "denominator": denominator,
            },
            "warning": {
                "numerator": sum(bool(portrait["warning_triggered"]) for _, portrait in selected),
                "denominator": denominator,
            },
            "overlap": {"numerator": len(overlap), "denominator": denominator},
            "overlap_students": overlap,
            "tier_students": [
                {
                    "id": student["id"],
                    "name": student["name"],
                    "total": portrait["total"],
                    "tier": score_tier(portrait["total"], top, warning) or "待补材料",
                    "groups": [
                        {"group_id": gid, "name": group_directory[gid]["name"]}
                        for gid in dict.fromkeys(
                            row["group_id"] for row in _groups_for_student(db, actor, student["id"], portrait["cutoff"])
                        )
                    ],
                    "candidate": bool(portrait["candidate_recommended"]),
                    "warning": bool(portrait["warning_triggered"]),
                }
                for student, portrait in sorted(
                    rows,
                    key=lambda pair: (pair[1]["total"] is None, -(pair[1]["total"] or 0)),
                )
            ],
            "score_distribution": [
                {"score": score, "numerator": count, "denominator": denominator}
                for score, count in sorted(scores.items())
            ],
            "tier_distribution": [
                {"tier": label, "key": key, "numerator": tiers[tier], "denominator": denominator}
                for tier, label, key in (
                    ("拔尖学生", f"拔尖学生（≥{top:g}分）", "top"),
                    ("普通学生", normal_label, "normal"),
                    ("预警学生", f"预警学生（<{warning:g}分）", "warning_score"),
                )
            ],
        })
    return {"mode": "simulation", "cycle": cycle, "scope": scope, "top_threshold": top,
            "warning_threshold": warning, "stages": stages}
