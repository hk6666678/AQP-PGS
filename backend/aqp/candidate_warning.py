"""Candidate recommendations and milestone warnings for simulation portraits."""
import json
import sqlite3
from typing import Any

from aqp.candidate_simulation import evaluate_multifeature_student
from aqp.store import memo


def _course_mean_map(db: sqlite3.Connection) -> dict[int, float | None]:
    def load() -> dict[int, float | None]:
        scores: dict[int, list[float]] = {}
        for row in db.execute("SELECT student_id, payload FROM course_records WHERE active=1"):
            try:
                payload = json.loads(row["payload"]) if isinstance(row["payload"], str) else {}
            except (ValueError, RecursionError):
                payload = None
            if not isinstance(payload, dict):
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
                        scores.setdefault(int(row["student_id"]), []).append(val)
            except (TypeError, ValueError):
                continue
        return {sid: (sum(vals) / len(vals)) if vals else None for sid, vals in scores.items()}

    return memo(db, "course_mean_map", load)


def _course_mean_score(db: sqlite3.Connection, student_id: int) -> float | None:
    return _course_mean_map(db).get(student_id)


def _stage_score_map(db: sqlite3.Connection) -> dict[tuple[int, str], tuple[float | None, float | None]]:
    def load() -> dict[tuple[int, str], tuple[float | None, float | None]]:
        out: dict[tuple[int, str], tuple[float | None, float | None]] = {}
        for row in db.execute(
            "SELECT student_id, cycle, research_score, thesis_score FROM stage_simulation_students"
        ):
            r_sc = float(row["research_score"]) if row["research_score"] is not None else None
            t_sc = float(row["thesis_score"]) if row["thesis_score"] is not None else None
            out.setdefault((int(row["student_id"]), str(row["cycle"])), (r_sc, t_sc))
        return out

    return memo(db, "stage_score_map", load)


def _stage_scores(db: sqlite3.Connection, student_id: int, cycle: str) -> tuple[float | None, float | None]:
    return _stage_score_map(db).get((student_id, cycle), (None, None))


def _progress_rows(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return memo(db, "candidate_progress_rows", lambda: db.execute(
        "SELECT student_id, cycle, recorded_on, score FROM simulation_candidate_progress"
    ).fetchall())


def _warning_node_rows(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return memo(db, "warning_node_rows", lambda: db.execute(
        "SELECT student_id, cycle, node, due_on, known_on FROM simulation_warning_nodes"
    ).fetchall())


def _warning_completion_rows(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return memo(db, "warning_completion_rows", lambda: db.execute(
        "SELECT student_id, cycle, node, recorded_on FROM simulation_warning_completions"
    ).fetchall())


def candidate_warning_portrait(
    db: sqlite3.Connection, student_id: int, cycle: str, cutoff: str
) -> dict[str, Any]:
    progress = None
    for row in _progress_rows(db):
        if row["student_id"] != student_id or row["cycle"] != cycle:
            continue
        recorded = row["recorded_on"]
        if recorded is None or recorded > cutoff:
            continue
        if progress is None or recorded > progress["recorded_on"]:
            progress = row

    completion_times: dict[str, list[str]] = {}
    for row in _warning_completion_rows(db):
        recorded = row["recorded_on"]
        if row["student_id"] == student_id and row["cycle"] == cycle and recorded is not None and recorded <= cutoff:
            completion_times.setdefault(str(row["node"]), []).append(str(recorded))

    grouped: dict[tuple[Any, Any], dict[str, Any]] = {}
    for row in _warning_node_rows(db):
        if row["student_id"] != student_id or row["cycle"] != cycle:
            continue
        known_on = row["known_on"]
        if known_on is None or known_on > cutoff:
            continue
        key = (row["node"], row["due_on"])
        if key in grouped:
            continue
        times = completion_times.get(str(row["node"]), [])
        completed_on = min(times) if times else None
        due_on = row["due_on"]
        grouped[key] = {
            "node": row["node"],
            "due_on": due_on,
            "completed_on": completed_on,
            "overdue": completed_on is None and due_on is not None and due_on < cutoff,
        }
    nodes = sorted(grouped.values(), key=lambda n: (n["due_on"] is not None, n["due_on"] or "", str(n["node"])))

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
