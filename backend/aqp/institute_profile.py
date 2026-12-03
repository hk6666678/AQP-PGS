"""Current-cycle institute profile over the existing simulation roster."""

import sqlite3
from collections import Counter
from typing import Any

from aqp.authorization import allowed, has_category_grant, student_allowed
from aqp.stage_expert_review import score_tier
from aqp.stage_publication import current_publication
from aqp.stage_scoring import stage_portrait

CATEGORIES = ("basic", "mentor_groups", "talent_evaluation")
OPERATIONS = ("view", "identity", "analyze")


def institute_portrait(db: sqlite3.Connection, actor: int, scope: str) -> dict[str, Any]:
    if not all(has_category_grant(db, actor, category, op) for category in CATEGORIES for op in OPERATIONS):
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
        try:
            portrait = stage_portrait(db, actor, student["id"], cycle)
        except PermissionError:
            continue
        if portrait is not None and not portrait["thesis_restricted"]:
            if cycle is not None:
                pub = current_publication(db, student["id"], cycle)
                if pub is not None:
                    portrait = pub["snapshot"]
            seen_students.add(student["id"])
            groups.setdefault(portrait["stage"], []).append((student, portrait))

    stages = []
    for stage, rows in groups.items():
        evaluated = [(student, portrait) for student, portrait in rows if portrait["total"] is not None]
        selected = evaluated if scope == "evaluated" else rows
        due = len(rows)
        denominator = len(selected)
        pending = due - len(evaluated)
        scores = Counter(portrait["total"] for _, portrait in selected if portrait["total"] is not None)
        tiers = Counter(score_tier(portrait["total"]) for _, portrait in selected)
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
                    "tier": score_tier(portrait["total"]) or "待补材料",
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
                    ("拔尖学生", "拔尖学生（≥90分）", "top"),
                    ("普通学生", "普通学生（60–89分）", "normal"),
                    ("预警学生", "预警学生（<60分）", "warning_score"),
                )
            ],
        })
    return {"mode": "simulation", "cycle": cycle, "scope": scope, "stages": stages}
