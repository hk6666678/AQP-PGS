"""Candidate recommendations and milestone warnings for simulation portraits."""
import sqlite3
from typing import Any

import numpy as np

from aqp.candidate_simulation import simulation_models


def candidate_warning_portrait(
    db: sqlite3.Connection, student_id: int, cycle: str, cutoff: str
) -> dict[str, Any]:
    progress = db.execute(
        """SELECT recorded_on, score FROM simulation_candidate_progress
           WHERE student_id=? AND cycle=? AND recorded_on<=?
           ORDER BY recorded_on DESC LIMIT 1""",
        (student_id, cycle, cutoff),
    ).fetchone()
    evidence = None
    models: dict[str, bool] = {}
    if progress is not None:
        evidence = {"recorded_on": progress["recorded_on"], "progress_score": progress["score"]}
        scores = np.asarray([progress["score"] / 100], dtype=np.float64)
        models = {
            name: bool(predict(scores)[0] >= 0.5)
            for name, predict in simulation_models().items()
        }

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
    return {
        "candidate_mode": "simulation",
        "candidate_recommended": all(models.values()) if models else None,
        "candidate_models": models,
        "candidate_evidence": evidence,
        "warning_mode": "simulation",
        "warning_triggered": any(node["overdue"] for node in nodes),
        "warning_nodes": nodes,
    }
