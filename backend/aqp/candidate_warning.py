"""Candidate recommendations and milestone warnings for simulation portraits."""
import sqlite3
from typing import Any

from aqp.candidate_simulation import evaluate_multifeature_student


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

        # 1. Course mean (numeric scores)
        c_row = db.execute(
            "SELECT AVG(score_numeric) AS avg_score FROM course_records WHERE student_id=? AND score_numeric IS NOT NULL",
            (student_id,),
        ).fetchone()
        course_mean = float(c_row["avg_score"]) if c_row and c_row["avg_score"] is not None else progress_score

        # 2. On-time rate from warning nodes
        if nodes:
            due_nodes = [n for n in nodes if n["due_on"] <= cutoff]
            on_time_count = sum(1 for n in due_nodes if not n["overdue"])
            on_time_rate = (on_time_count / len(due_nodes) * 100.0) if due_nodes else 100.0
        else:
            on_time_rate = 100.0

        # 3. Research & thesis scores from stage_simulation_inputs (if available)
        s_row = db.execute(
            """SELECT research_score, thesis_score FROM stage_simulation_inputs
               WHERE student_id=? AND cycle=? LIMIT 1""",
            (student_id, cycle),
        ).fetchone()
        research_score = float(s_row["research_score"]) if s_row and s_row["research_score"] is not None else progress_score
        thesis_score = float(s_row["thesis_score"]) if s_row and s_row["thesis_score"] is not None else progress_score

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
