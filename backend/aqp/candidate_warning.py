"""Candidate recommendations and milestone warnings for simulation portraits."""
import json
import sqlite3
from typing import Any

from aqp.candidate_simulation import evaluate_multifeature_student


def _course_mean_score(db: sqlite3.Connection, student_id: int) -> float | None:
    rows = db.execute(
        "SELECT payload FROM course_records WHERE student_id=? AND active=1",
        (student_id,),
    ).fetchall()
    scores: list[float] = []
    for row in rows:
        try:
            payload = json.loads(row["payload"]) if isinstance(row["payload"], str) else {}
        except Exception:
            continue
        raw = payload.get("原始成绩")
        if raw is None:
            raw = payload.get("score")
        if raw is None:
            raw = payload.get("grade")
        try:
            if raw is not None:
                val = float(raw)
                if 0 <= val <= 100:
                    scores.append(val)
        except (TypeError, ValueError):
            continue
    return (sum(scores) / len(scores)) if scores else None


def _stage_scores(db: sqlite3.Connection, student_id: int, cycle: str) -> tuple[float | None, float | None]:
    try:
        row = db.execute(
            """SELECT research_score, thesis_score FROM stage_simulation_records
               WHERE student_id=? AND cycle=? LIMIT 1""",
            (student_id, cycle),
        ).fetchone()
    except sqlite3.OperationalError:
        return None, None
    if row is None:
        return None, None
    r_sc = float(row["research_score"]) if row["research_score"] is not None else None
    t_sc = float(row["thesis_score"]) if row["thesis_score"] is not None else None
    return r_sc, t_sc


def candidate_warning_portrait(
    db: sqlite3.Connection, student_id: int, cycle: str, cutoff: str
) -> dict[str, Any]:
    progress = db.execute(
        """SELECT recorded_on, score FROM simulation_candidate_progress
           WHERE student_id=? AND cycle=? AND recorded_on<=?
           ORDER BY recorded_on DESC LIMIT 1""",
        (student_id, cycle, cutoff),
    ).fetchone()

    nodes = [
        {
            "node": row["node"],
            "due_on": row["due_on"],
            "completed_on": row["completed_on"],
            "overdue": row["completed_on"] is None and row["due_on"] < cutoff,
        }
        for row in db.execute(
            """SELECT n.node, n.due_on, MIN(c.recorded_on) AS completed_on
               FROM simulation_warning_nodes n LEFT JOIN simulation_warning_completions c
               ON c.student_id=n.student_id AND c.cycle=n.cycle AND c.node=n.node
               AND c.recorded_on<=?
               WHERE n.student_id=? AND n.cycle=? AND n.known_on<=?
               GROUP BY n.node, n.due_on ORDER BY n.due_on, n.node""",
            (cutoff, student_id, cycle, cutoff),
        )
    ]

    evidence = None
    models: dict[str, bool] = {}
    model_scores: dict[str, float] = {}
    tree_path: list[dict[str, Any]] = []
    feature_importance: list[dict[str, Any]] = []
    features_list: list[dict[str, Any]] = []
    disagreement = False
    recommended: bool | None = None

    if progress is not None:
        progress_score = float(progress["score"])
        evidence = {"recorded_on": progress["recorded_on"], "progress_score": progress_score}

        course_mean = _course_mean_score(db, student_id)
        if course_mean is None:
            course_mean = progress_score

        if nodes:
            due_nodes = [n for n in nodes if n["due_on"] <= cutoff]
            on_time_count = sum(1 for n in due_nodes if not n["overdue"])
            on_time_rate = (on_time_count / len(due_nodes) * 100.0) if due_nodes else 100.0
        else:
            on_time_rate = 100.0

        r_sc, t_sc = _stage_scores(db, student_id, cycle)
        research_score = r_sc if r_sc is not None else progress_score
        thesis_score = t_sc if t_sc is not None else progress_score

        mf = evaluate_multifeature_student(
            {
                "course_mean": course_mean,
                "progress_score": progress_score,
                "on_time_rate": on_time_rate,
                "research_score": research_score,
                "thesis_score": thesis_score,
            }
        )
        models = mf["models"]  # type: ignore[assignment]
        model_scores = mf["scores"]  # type: ignore[assignment]
        disagreement = bool(mf["disagreement"])
        recommended = mf["recommended"]  # type: ignore[assignment]
        tree_path = mf["tree_path"]  # type: ignore[assignment]
        feature_importance = mf["feature_importance"]  # type: ignore[assignment]
        features_list = mf["features"]  # type: ignore[assignment]

    return {
        "candidate_mode": "simulation",
        "candidate_recommended": recommended,
        "candidate_model_disagreement": disagreement,
        "candidate_models": models,
        "candidate_model_scores": model_scores,
        "candidate_evidence": evidence,
        "candidate_features": features_list,
        "candidate_tree_path": tree_path,
        "candidate_feature_importance": feature_importance,
        "warning_mode": "simulation",
        "warning_triggered": any(node["overdue"] for node in nodes),
        "warning_nodes": nodes,
    }
