"""Three-class (warning / normal / top) self-trained small model workbench + LLM RAG 3-way comparison."""
from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from aqp.authorization import (
    allowed,
    has_category_grant,
    school_operation_allowed,
    stage_read_allowed,
)
from aqp.candidate_warning import _course_mean_score
from aqp.eval_params import thresholds
from aqp.exports import table_excel_report
from aqp.knowledge_base import retrieve_rag_context
from aqp.model_connection import invoke_model
from aqp.store import audit, connection, memo

GOVERNANCE_NOTICE = "本模型输出及校准/分组指标仅用于教育教学研究与辅助预警，不直接作为正式评价或学位决定依据（参考 TRIPOD+AI 透明报告规范）。"
CLASS_LABELS = ["预警学生", "一般学生", "拔尖学生"]
FEATURE_KEYS = ["mentor_score", "course_mean", "progress_score", "research_score", "thesis_score"]
FEATURE_NAMES = {
    "mentor_score": "导师组实力",
    "course_mean": "课程均分",
    "progress_score": "培养进展分",
    "research_score": "科研成果分",
    "thesis_score": "学位论文分",
}


class TrainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    algorithm: str = Field(default="softmax_logistic", pattern="^(softmax_logistic|mlp|decision_tree)$")
    train_ratio: float = Field(default=0.7, ge=0.5, le=0.85)
    seed: int = Field(default=42, ge=1, le=9999)
    persist: bool = True


class LlmClassifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    custom_prompt: str = Field(default="", max_length=1200)


def _extract_cohort(db: sqlite3.Connection, actor_id: int, *, exporting: bool = False,
                    student_id: int | None = None, cycle: str | None = None) -> list[dict[str, Any]]:
    from aqp.portrait_aggregator import (
        _group_directory,
        _groups_for_student,
        load_effective_stage_portrait,
    )

    top_thr, warn_thr = thresholds(db)
    if student_id is None:
        students = db.execute("SELECT * FROM students WHERE active=1 ORDER BY id").fetchall()
    else:
        student = memo(db, ("student_row_any", student_id), lambda: db.execute(
            "SELECT * FROM students WHERE id=?", (student_id,),
        ).fetchone())
        students = [student] if student and student["active"] else []
    group_directory = _group_directory(db)
    rows: list[dict[str, Any]] = []
    for s in students:
        sid = int(s["id"])
        if not stage_read_allowed(db, actor_id, s):
            continue
        if exporting and not allowed(db, actor_id, "talent_evaluation", "export", s["college"], s["major"]):
            continue
        try:
            p = load_effective_stage_portrait(db, actor_id, sid, cycle)
        except PermissionError:
            continue
        if not p:
            continue
        groups = {row["group_id"]: group_directory[row["group_id"]]["name"]
                  for row in _groups_for_student(db, actor_id, sid, p["cutoff"])}
        group_name = next(iter(groups.values())) if len(groups) == 1 else "未归属课题组"
        if len(groups) > 1:
            group_name = "多个课题组"
        items_by_name = {item["name"]: item["score"] for item in p.get("items", [])}
        mentor_sc = float(items_by_name["导师组实力"]) if items_by_name.get("导师组实力") is not None else 75.0
        prog_sc = float(items_by_name["课程成绩与培养进展"]) if items_by_name.get("课程成绩与培养进展") is not None else 75.0
        res_sc = float(items_by_name["科研成果"]) if items_by_name.get("科研成果") is not None else 70.0
        can_read_blind = all(
            allowed(db, actor_id, "blind_reviews", op, s["college"], s["major"])
            for op in ("view", "analyze")
        )
        thesis_sc = float(items_by_name["学位论文"]) if can_read_blind and items_by_name.get("学位论文") is not None else prog_sc
        can_analyze_courses = all(
            allowed(db, actor_id, "courses", op, s["college"], s["major"])
            for op in ("view", "analyze")
        )
        c_mean = _course_mean_score(db, sid) if can_analyze_courses else None
        course_sc = float(c_mean) if c_mean is not None else prog_sc
        can_read_nodes = all(
            allowed(db, actor_id, category, op, s["college"], s["major"])
            for category in ("topic", "midterm") for op in ("view", "analyze")
        )
        warning_triggered = can_read_nodes and p.get("warning_triggered")
        total = p.get("total")
        if total is None:
            rule_cls = 0 if warning_triggered else 1
        elif float(total) >= top_thr:
            rule_cls = 2
        elif float(total) < warn_thr or warning_triggered:
            rule_cls = 0
        else:
            rule_cls = 1
        rows.append(
            {
                "student_id": sid,
                "student_number": s["student_number"],
                "name": s["name"],
                "major": s["major"],
                "level": s["level"],
                "grade": str(s["entry_year"] or ""),
                "group_name": group_name,
                "group_id": next(iter(groups)) if len(groups) == 1 else None,
                "group_ids": list(groups),
                "validation_groups": list(groups.items()) or [(None, "未归属课题组")],
                "rag_visible": can_read_blind and can_analyze_courses and not p["thesis_restricted"] and not p["research_restricted"],
                "research_id": s["research_id"],
                "stage": p.get("stage", ""),
                "total": total,
                "rule_class": rule_cls,
                "rule_label": CLASS_LABELS[rule_cls],
                "features": [mentor_sc, course_sc, prog_sc, res_sc, thesis_sc],
            }
        )
    return rows


def _softmax(z: np.ndarray) -> np.ndarray:
    e = np.exp(z - z.max(axis=1, keepdims=True))
    return e / e.sum(axis=1, keepdims=True)


def _train_softmax(X: np.ndarray, y: np.ndarray, seed: int) -> tuple[dict[str, Any], np.ndarray, dict[str, Any]]:
    rng = np.random.default_rng(seed)
    n, d = X.shape
    W = rng.normal(0, 0.2, (d, 3))
    b = np.zeros(3)
    Y_oh = np.eye(3)[y]
    mean = X.mean(axis=0)
    std = np.where(X.std(axis=0) > 1e-6, X.std(axis=0), 1.0)
    Xn = (X - mean) / std
    loss_history = []
    sample_epochs = set(np.linspace(0, 399, 20, dtype=int))
    for epoch in range(400):
        probs = _softmax(Xn @ W + b)
        if epoch in sample_epochs:
            loss_history.append({"epoch": epoch + 1, "loss": float(-np.log(np.clip(probs[np.arange(n), y], 1e-15, 1)).mean())})
        grad = (probs - Y_oh) / max(n, 1)
        W -= 0.15 * (Xn.T @ grad + 0.01 * W)
        b -= 0.15 * grad.sum(axis=0)
    imp = np.abs(W).mean(axis=1)
    imp = imp / (imp.sum() or 1.0)

    artifact = {"type": "softmax_logistic", "mean": mean.tolist(), "std": std.tolist(), "W": W.tolist(), "b": b.tolist()}
    summary = {
        "epochs": 400, "learning_rate": 0.15, "l2_reg": 0.01, "loss_history": loss_history,
        "weights_matrix": [
            {"feature": key, "label": FEATURE_NAMES[key], **dict(zip(CLASS_LABELS, row))}
            for key, row in zip(FEATURE_KEYS, artifact["W"])
        ],
    }
    return artifact, imp, summary


def _train_mlp3(X: np.ndarray, y: np.ndarray, seed: int) -> tuple[dict[str, Any], np.ndarray, dict[str, Any]]:
    rng = np.random.default_rng(seed)
    n, d = X.shape
    W1 = rng.normal(0, 0.35, (d, 10))
    b1 = np.zeros(10)
    W2 = rng.normal(0, 0.35, (10, 3))
    b2 = np.zeros(3)
    Y_oh = np.eye(3)[y]
    mean = X.mean(axis=0)
    std = np.where(X.std(axis=0) > 1e-6, X.std(axis=0), 1.0)
    Xn = (X - mean) / std
    loss_history = []
    sample_epochs = set(np.linspace(0, 449, 20, dtype=int))
    for epoch in range(450):
        h = np.tanh(Xn @ W1 + b1)
        probs = _softmax(h @ W2 + b2)
        if epoch in sample_epochs:
            loss_history.append({"epoch": epoch + 1, "loss": float(-np.log(np.clip(probs[np.arange(n), y], 1e-15, 1)).mean())})
        g2 = (probs - Y_oh) / max(n, 1)
        g1 = (g2 @ W2.T) * (1.0 - h**2)
        W2 -= 0.12 * (h.T @ g2 + 0.005 * W2)
        b2 -= 0.12 * g2.sum(axis=0)
        W1 -= 0.12 * (Xn.T @ g1 + 0.005 * W1)
        b1 -= 0.12 * g1.sum(axis=0)
    imp = np.abs(W1).mean(axis=1)
    imp = imp / (imp.sum() or 1.0)

    artifact = {"type": "mlp", "mean": mean.tolist(), "std": std.tolist(),
                "W1": W1.tolist(), "b1": b1.tolist(), "W2": W2.tolist(), "b2": b2.tolist()}
    return artifact, imp, {"architecture": "5 → 10 (tanh) → 3 (softmax)", "epochs": 450, "loss_history": loss_history}


def _train_tree3(X: np.ndarray, y: np.ndarray, seed: int) -> tuple[dict[str, Any], np.ndarray, dict[str, Any]]:
    # Lightweight 2-level Gini tree for 3 classes
    def gini(labels: np.ndarray) -> float:
        if len(labels) == 0:
            return 0.0
        counts = np.bincount(labels, minlength=3) / len(labels)
        return float(1.0 - np.sum(counts**2))

    imp_raw = np.zeros(X.shape[1], dtype=np.float64)

    def fit(X_sub: np.ndarray, y_sub: np.ndarray, depth: int) -> dict[str, Any]:
        counts = np.bincount(y_sub, minlength=3)
        probs = counts / max(len(y_sub), 1)
        if depth >= 2 or len(y_sub) < 5 or gini(y_sub) < 1e-6:
            return {"leaf": True, "probs": probs.tolist(), "samples": len(y_sub)}
        best_gain, best_f, best_t = 0.0, None, None
        pg = gini(y_sub)
        for f in range(X_sub.shape[1]):
            vals = np.unique(X_sub[:, f])
            for t in (vals[:-1] + vals[1:]) / 2.0:
                m = X_sub[:, f] < t
                if m.sum() < 2 or (~m).sum() < 2:
                    continue
                gain = pg - (m.sum() / len(y_sub)) * gini(y_sub[m]) - ((~m).sum() / len(y_sub)) * gini(y_sub[~m])
                if gain > best_gain:
                    best_gain, best_f, best_t = gain, f, float(t)
        if best_f is None or best_t is None:
            return {"leaf": True, "probs": probs.tolist(), "samples": len(y_sub)}
        imp_raw[best_f] += best_gain
        m = X_sub[:, best_f] < best_t
        return {
            "leaf": False,
            "probs": probs.tolist(),
            "samples": len(y_sub),
            "f": best_f,
            "t": best_t,
            "left": fit(X_sub[m], y_sub[m], depth + 1),
            "right": fit(X_sub[~m], y_sub[~m], depth + 1),
        }

    root = fit(X, y, 0)
    imp = imp_raw / (imp_raw.sum() or 1.0)

    def rules(node, conditions):
        if node["leaf"]:
            result = int(np.argmax(node["probs"]))
            return [f"{' 且 '.join(conditions) or '全部样本'} → {CLASS_LABELS[result]} (p={node['probs'][result]:.2f})"]
        label = FEATURE_NAMES[FEATURE_KEYS[node["f"]]]
        return [
            *rules(node["left"], [*conditions, f"{label} < {node['t']:.2f}"]),
            *rules(node["right"], [*conditions, f"{label} ≥ {node['t']:.2f}"]),
        ]

    return {"type": "decision_tree", "max_depth": 2, "tree": root}, imp, {"max_depth": 2, "rules": rules(root, [])}


def _tree_prediction(tree, row):
    path = []
    node = tree
    while not node["leaf"]:
        key = FEATURE_KEYS[node["f"]]
        value = float(row[node["f"]])
        threshold = node["t"]
        left = value < threshold
        op = "<" if left else ">="
        path.append({"feature": key, "label": FEATURE_NAMES[key], "value": value, "threshold": threshold,
                     "op": op, "text": f"{FEATURE_NAMES[key]} {value:g} {op} {threshold:g}"})
        node = node["left" if left else "right"]
    return node["probs"], path


def predict_from_artifact(artifact, features):
    X = np.asarray(features, dtype=float)
    if artifact["type"] == "decision_tree":
        return np.asarray([_tree_prediction(artifact["tree"], row)[0] for row in X])
    normalized = (X - artifact["mean"]) / artifact["std"]
    if artifact["type"] == "mlp":
        hidden = np.tanh(normalized @ artifact["W1"] + artifact["b1"])
        return _softmax(hidden @ artifact["W2"] + artifact["b2"])
    return _softmax(normalized @ artifact["W"] + artifact["b"])


def explain_prediction(artifact, features, probabilities):
    predicted = int(np.argmax(probabilities))
    if artifact["type"] == "decision_tree":
        path = _tree_prediction(artifact["tree"], features)[1]
        if path:
            return [], path
        contributions = np.zeros(len(FEATURE_KEYS))
    elif artifact["type"] == "softmax_logistic":
        normalized = (np.asarray(features) - artifact["mean"]) / artifact["std"]
        contributions = normalized * np.asarray(artifact["W"])[:, predicted]
    else:
        baseline = np.tile(features, (len(FEATURE_KEYS), 1))
        np.fill_diagonal(baseline, artifact["mean"])
        contributions = probabilities[predicted] - predict_from_artifact(artifact, baseline)[:, predicted]
    magnitude = float(np.abs(contributions).sum()) or 1.0
    return [
        {"feature": key, "label": FEATURE_NAMES[key], "value": value, "contribution": float(delta),
         "share": abs(float(delta)) / magnitude,
         "direction": "拉高" if delta > 0 else "拖累" if delta < 0 else "无变化"}
        for key, value, delta in zip(FEATURE_KEYS, features, contributions)
    ], []


def _metrics_3x3(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, Any]:
    cm = np.zeros((3, 3), dtype=int)
    for t, p in zip(y_true, y_pred):
        cm[int(t), int(p)] += 1
    per_class = []
    for c in range(3):
        tp = int(cm[c, c])
        fp = int(cm[:, c].sum() - tp)
        fn = int(cm[c, :].sum() - tp)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        per_class.append(
            {
                "label": CLASS_LABELS[c],
                "support": int(cm[c, :].sum()),
                "precision": round(prec, 3),
                "recall": round(rec, 3),
                "f1": round(f1, 3),
            }
        )
    acc = float((y_true == y_pred).mean()) if len(y_true) else 0.0
    return {"accuracy": round(acc, 3), "confusion_matrix": cm.tolist(), "per_class": per_class}


def _calibration_metrics(y_true: np.ndarray, probs: np.ndarray, n_bins: int = 5) -> dict[str, Any]:
    """Multiclass Brier score and Expected Calibration Error (ECE) per TRIPOD+AI reporting."""
    if len(y_true) == 0:
        return {"brier_score": None, "ece": None, "bins": []}
    y_oh = np.eye(3)[y_true]
    brier = float(np.mean(np.sum((probs - y_oh) ** 2, axis=1)))
    conf = probs.max(axis=1)
    pred = probs.argmax(axis=1)
    correct = (pred == y_true).astype(np.float64)
    ece = 0.0
    bins_out: list[dict[str, Any]] = []
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    for b in range(n_bins):
        lo, hi = float(edges[b]), float(edges[b + 1])
        mask = (conf >= lo) & (conf <= hi if b == n_bins - 1 else conf < hi)
        cnt = int(mask.sum())
        if cnt > 0:
            avg_conf = float(conf[mask].mean())
            avg_acc = float(correct[mask].mean())
            ece += (cnt / len(y_true)) * abs(avg_acc - avg_conf)
            bins_out.append({
                "range": f"{lo:.1f}-{hi:.1f}",
                "count": cnt,
                "avg_confidence": round(avg_conf, 3),
                "empirical_accuracy": round(avg_acc, 3),
            })
    return {"brier_score": round(brier, 4), "ece": round(float(ece), 4), "bins": bins_out}


def _temporal_validation(
    cohort: list[dict[str, Any]],
    trainer: Callable[[np.ndarray, np.ndarray, int], tuple[dict[str, Any], np.ndarray, dict[str, Any]]],
    seed: int,
) -> dict[str, Any]:
    """Out-of-time validation: train on earlier grades, evaluate on the latest grade."""
    grades = sorted({c.get("grade", "") for c in cohort if c.get("grade", "")})
    if len(grades) < 2:
        return {"available": False, "reason": "样本仅含单一入学年级，暂无法执行跨届时间外验证"}
    latest = grades[-1]
    tr_idx = [i for i, c in enumerate(cohort) if c.get("grade", "") in grades[:-1]]
    te_idx = [i for i, c in enumerate(cohort) if c.get("grade", "") == latest]
    if len(tr_idx) < 4 or len(te_idx) < 2:
        return {"available": False, "reason": "按年级切分后训练或测试样本不足"}
    X = np.asarray([c["features"] for c in cohort], dtype=np.float64)
    y = np.asarray([c["rule_class"] for c in cohort], dtype=int)
    artifact, _, _ = trainer(X[tr_idx], y[tr_idx], seed)
    te_probs = predict_from_artifact(artifact, X[te_idx])
    te_pred = te_probs.argmax(axis=1)
    return {
        "available": True,
        "train_grades": grades[:-1],
        "test_grade": latest,
        "train_size": len(tr_idx),
        "test_size": len(te_idx),
        "metrics": _metrics_3x3(y[te_idx], te_pred),
        "calibration": _calibration_metrics(y[te_idx], te_probs),
    }


def _group_validation(
    cohort: list[dict[str, Any]],
    y_true: np.ndarray,
    all_pred: np.ndarray,
    all_probs: np.ndarray,
) -> list[dict[str, Any]]:
    """Subgroup evaluation by mentor group to detect performance drift or subgroup bias."""
    by_group: dict[str, list[int]] = {}
    for i, row in enumerate(cohort):
        by_group.setdefault(str(row.get("group_name") or "未归属课题组"), []).append(i)
    results: list[dict[str, Any]] = []
    for gname, idxs in sorted(by_group.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        yt = y_true[idxs]
        yp = all_pred[idxs]
        pr = all_probs[idxs]
        acc = float((yt == yp).mean()) if len(yt) else 0.0
        cal = _calibration_metrics(yt, pr)
        results.append({
            "group_name": gname,
            "support": len(idxs),
            "accuracy": round(acc, 3),
            "brier_score": cal["brier_score"],
            "ece": cal["ece"],
        })
    return results


def _group_cross_validation(
    cohort: list[dict[str, Any]],
    features: np.ndarray,
    labels: np.ndarray,
    trainer: Callable[[np.ndarray, np.ndarray, int], tuple[dict[str, Any], np.ndarray, dict[str, Any]]],
    seed: int,
) -> list[dict[str, Any]]:
    """Hold out all members of each group before training the fold."""
    by_group: dict[int | None, list[int]] = {}
    names = {}
    for index, row in enumerate(cohort):
        for group_id, group_name in row.get("validation_groups", [(row.get("group_id"), row.get("group_name") or "未归属课题组")]):
            by_group.setdefault(group_id, []).append(index)
            names[group_id] = group_name
    results: list[dict[str, Any]] = []
    for group_id, test in sorted(by_group.items(), key=lambda item: (-len(item[1]), names[item[0]])):
        held_out = set(test)
        train = [index for index in range(len(cohort)) if index not in held_out]
        row = {"group_id": group_id, "group_name": names[group_id], "support": len(test),
               "train_size": len(train), "method": "leave_one_group_out",
               "accuracy": None, "brier_score": None, "ece": None}
        if len(train) >= 4:
            artifact, _, _ = trainer(features[train], labels[train], seed)
            probs = predict_from_artifact(artifact, features[test])
            cal = _calibration_metrics(labels[test], probs)
            row.update(accuracy=round(float((labels[test] == probs.argmax(axis=1)).mean()), 3),
                       brier_score=cal["brier_score"], ece=cal["ece"])
        results.append(row)
    return results


def _run_training(cohort: list[dict[str, Any]], algorithm: str, train_ratio: float, seed: int) -> dict[str, Any]:
    X = np.asarray([c["features"] for c in cohort], dtype=np.float64)
    y = np.asarray([c["rule_class"] for c in cohort], dtype=int)
    rng = np.random.default_rng(seed)
    idx = rng.permutation(len(cohort))
    split = max(4, min(len(cohort) - 2, round(len(cohort) * train_ratio)))
    tr_idx, te_idx = idx[:split], idx[split:]

    trainer = {
        "softmax_logistic": _train_softmax,
        "mlp": _train_mlp3,
        "decision_tree": _train_tree3,
    }[algorithm]
    artifact, imp, training_summary = trainer(X[tr_idx], y[tr_idx], seed)

    if len(te_idx):
        te_probs = predict_from_artifact(artifact, X[te_idx])
        te_pred = te_probs.argmax(axis=1)
    else:
        te_probs = np.zeros((0, 3), dtype=np.float64)
        te_pred = np.zeros(0, dtype=int)
    all_probs = predict_from_artifact(artifact, X)
    all_pred = all_probs.argmax(axis=1)

    metrics = _metrics_3x3(y[te_idx], te_pred)
    calibration = _calibration_metrics(y[te_idx], te_probs)
    temporal = _temporal_validation(cohort, trainer, seed)
    by_group = _group_validation([cohort[i] for i in te_idx], y[te_idx], te_pred, te_probs)
    cross_validation = _group_cross_validation(cohort, X, y, trainer, seed)
    importance = sorted(
        [
            {"key": FEATURE_KEYS[i], "label": FEATURE_NAMES[FEATURE_KEYS[i]], "importance": round(float(imp[i]), 3)}
            for i in range(len(FEATURE_KEYS))
        ],
        key=lambda item: float(item["importance"]),
        reverse=True,
    )
    predictions = []
    for i, row in enumerate(cohort):
        p_cls = int(all_pred[i])
        predictions.append(
            {
                "student_id": row["student_id"],
                "student_number": row["student_number"],
                "name": row["name"],
                "major": row["major"],
                "research_id": row["research_id"],
                "group_id": row["group_id"],
                "group_name": row["group_name"],
                "stage": row["stage"],
                "total": row["total"],
                "rule_label": row["rule_label"],
                "model_label": CLASS_LABELS[p_cls],
                "disagreement": row["rule_label"] != CLASS_LABELS[p_cls],
                "probs": {
                    "预警学生": round(float(all_probs[i, 0]), 3),
                    "一般学生": round(float(all_probs[i, 1]), 3),
                    "拔尖学生": round(float(all_probs[i, 2]), 3),
                },
            }
        )
    return {
        "artifact": artifact,
        "training_summary": training_summary,
        "class_distribution": dict(zip(CLASS_LABELS, np.bincount(y, minlength=3).tolist())),
        "train_size": len(tr_idx),
        "test_size": len(te_idx),
        "metrics": metrics,
        "calibration": calibration,
        "temporal_validation": temporal,
        "group_validation": by_group,
        "group_cross_validation": cross_validation,
        "governance_notice": GOVERNANCE_NOTICE,
        "feature_importance": importance,
        "predictions": predictions,
    }


def params_version(db: sqlite3.Connection) -> int:
    return memo(db, "triclass_params_version", lambda: db.execute(
        "SELECT COALESCE(MAX(version),0) FROM evaluation_param_versions"
    ).fetchone()[0])


def model_scope(db: sqlite3.Connection, actor_id: int) -> str:
    def scope() -> str:
        row = db.execute("SELECT roles FROM users WHERE id=?", (actor_id,)).fetchone()
        constrained = row is None or bool({"mentor", "student"} & set(json.loads(row["roles"])))
        return "school" if not constrained and school_operation_allowed(db, actor_id, "analyze") else f"user:{actor_id}"
    return memo(db, ("triclass_scope", actor_id), scope)


def load_active_model(db: sqlite3.Connection, actor_id: int, model_id: int | None = None) -> sqlite3.Row | None:
    scope = model_scope(db, actor_id)
    if model_id is not None:
        return db.execute(
            "SELECT * FROM triclass_model_runs WHERE id=? AND (scope_key=? OR (scope_key='school' AND is_active=1))",
            (model_id, scope),
        ).fetchone()
    return memo(db, ("triclass_active", scope), lambda: db.execute(
        """SELECT * FROM triclass_model_runs WHERE scope_key IN (?, 'school') AND is_active=1
           ORDER BY (scope_key=?) DESC LIMIT 1""", (scope, scope),
    ).fetchone())


def _model_report(db, actor_id, model):
    report = {key: model[key] for key in (
        "id", "version", "algorithm", "train_ratio", "seed", "params_version",
        "sample_size", "train_size", "test_size", "scope_key", "created_at", "is_active",
    )}
    report.update(model_id=model["id"], trained_at=model["created_at"],
                  params_stale=model["params_version"] != params_version(db), persisted=True)
    own_scope = model_scope(db, actor_id) == model["scope_key"]
    can_read_full_report = own_scope and (
        model["scope_key"] != "school" or school_operation_allowed(db, actor_id, "identity")
    )
    for key in ("metrics", "training_summary", "calibration", "temporal_validation",
                "group_validation", "feature_importance", "feature_keys"):
        if can_read_full_report or key == "metrics":
            report[key] = json.loads(model[f"{key}_json"])
    report["governance_notice"] = GOVERNANCE_NOTICE
    if can_read_full_report:
        cross_validation = report["training_summary"].pop("group_cross_validation", None)
        if cross_validation is not None:
            report["group_cross_validation"] = cross_validation
        if model["scope_key"] != "school":
            memberships = memo(db, ("triclass_report_visible_groups", actor_id), lambda: _extract_cohort(db, actor_id))
            group_names = {row["group_name"] for row in memberships}
            group_ids = {group_id for row in memberships for group_id, _ in row["validation_groups"]}
            report["group_validation"] = [row for row in report["group_validation"] if row["group_name"] in group_names]
            if cross_validation is not None:
                report["group_cross_validation"] = [row for row in cross_validation if row["group_id"] in group_ids]
        report["class_distribution"] = report["training_summary"].pop("class_distribution", {})
    return report


def _llm_results(db):
    def load():
        results = {}
        for row in db.execute("SELECT * FROM triclass_llm_results"):
            result = dict(row)
            try:
                result["rag_refs"] = json.loads(result.pop("rag_refs_json") or "[]")
            except (ValueError, TypeError):
                result["rag_refs"] = []
            results[row["student_id"]] = result
        return results
    return memo(db, "triclass_llm_results", load)


def _predict_rows(db, model, cohort, *, explain=True):
    if not cohort:
        return []
    artifact = memo(db, ("triclass_artifact", model["id"]), lambda: json.loads(model["model_artifact_json"]))
    llm = _llm_results(db)
    probabilities = predict_from_artifact(artifact, [row["features"] for row in cohort])
    predictions = []
    for row, probs in zip(cohort, probabilities):
        model_label = CLASS_LABELS[int(np.argmax(probs))]
        llm_result = llm.get(row["student_id"]) if row["rag_visible"] else None
        labels = {row["rule_label"], model_label}
        if llm_result:
            labels.add(llm_result["llm_label"])
        attributions, path = explain_prediction(artifact, row["features"], probs) if explain else ([], [])
        predictions.append({
            **{key: value for key, value in row.items() if key not in ("features", "rule_class", "rag_visible", "group_ids", "validation_groups")},
            "model_label": model_label, "probs": dict(zip(CLASS_LABELS, np.round(probs, 3).tolist())),
            "llm_result": llm_result, "disagreement": len(labels) > 1,
            "three_way_status": "存在分歧" if len(labels) > 1 else "三方一致" if llm_result else "规则与模型一致",
            "feature_attributions": attributions, "decision_path": path,
            **({"tree_inputs": [
                {"label": FEATURE_NAMES[key], "value": value, "used": any(step["feature"] == key for step in path)}
                for key, value in zip(FEATURE_KEYS, row["features"])
            ]} if explain and artifact["type"] == "decision_tree" else {}),
        })
    return predictions


def infer_student_from_latest(
    db: sqlite3.Connection, actor_id: int, student_id: int, *, explain: bool = True, cycle: str | None = None,
) -> dict[str, Any]:
    cohort = _extract_cohort(db, actor_id, student_id=student_id, cycle=cycle)
    if not cohort:
        return {"model_available": False, "llm_rag": None}
    model = load_active_model(db, actor_id)
    if model is None:
        rule_label = cohort[0]["rule_label"]
        rag = _llm_results(db).get(student_id) if cohort[0]["rag_visible"] else None
        return {
            "model_available": False, "llm_rag": rag, "rule_label": rule_label,
            "three_way_consistency": "存在分歧" if rag and rag["llm_label"] != rule_label else "待小模型比对",
            "governance_notice": GOVERNANCE_NOTICE,
        }
    prediction = _predict_rows(db, model, cohort, explain=explain)[0]
    return {
        "model_available": True, "model_id": model["id"], "model_version": model["version"],
        "algorithm": model["algorithm"], "trained_at": model["created_at"],
        "params_stale": model["params_version"] != params_version(db),
        "rule_label": prediction["rule_label"], "predicted_label": prediction["model_label"],
        "probabilities": prediction["probs"], "llm_rag": prediction["llm_result"],
        "feature_contributions": prediction["feature_attributions"], "decision_path": prediction["decision_path"],
        "three_way_consistency": prediction["three_way_status"], "disagreement": prediction["disagreement"],
        "governance_notice": GOVERNANCE_NOTICE,
    }


def predict_cohort(
    db: sqlite3.Connection, actor_id: int, model: sqlite3.Row | None, *,
    major: str | None = None, group_id: int | None = None, student_id: int | None = None,
    only_disagreement: bool = False,
) -> dict[str, Any]:
    cohort = [
        row for row in _extract_cohort(db, actor_id, student_id=student_id)
        if (major is None or row["major"] == major) and (group_id is None or group_id in row["group_ids"])
    ] if model else []
    predictions = _predict_rows(db, model, cohort) if model else []
    if only_disagreement:
        predictions = [row for row in predictions if row["disagreement"]]
    summary = {"counts": dict.fromkeys(CLASS_LABELS, 0), "by_major": {}, "by_group": {},
               "disagreement_count": 0, "three_way_consistency_rate": None}
    three_way_count = three_way_agree = 0
    for row in predictions:
        label = row["model_label"]
        summary["counts"][label] += 1
        for field, key in (("by_major", "major"), ("by_group", "group_name")):
            summary[field].setdefault(row[key], dict.fromkeys(CLASS_LABELS, 0))[label] += 1
        summary["disagreement_count"] += row["disagreement"]
        three_way_count += bool(row["llm_result"])
        three_way_agree += row["three_way_status"] == "三方一致"
    if three_way_count:
        summary["three_way_consistency_rate"] = three_way_agree / three_way_count
    return {"model_meta": _model_report(db, actor_id, model) if model else None,
            "summary": summary, "predictions": predictions}


def register_triclass_model(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    @app.post("/api/triclass/train")
    def train_triclass(body: TrainRequest, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN")
            actor, _ = current(db, request)
            actor_id = int(actor["id"])
            actor_username = str(actor["username"])
            cohort = _extract_cohort(db, actor_id)
            if len(cohort) < 6:
                raise HTTPException(400, "当前有效样本数不足 6 人，无法划分训练/测试集")
            param_version = params_version(db)
        # Perform CPU-bound training and cross-validation outside any SQLite write lock.
        run = _run_training(cohort, body.algorithm, body.train_ratio, body.seed)
        artifact = run.pop("artifact")
        model_id = version = trained_at = None
        if body.persist:
            with connection(path) as db:
                db.execute("BEGIN IMMEDIATE")
                actor, _ = current(db, request)
                if int(actor["id"]) != actor_id or not has_category_grant(
                    db, actor_id, "talent_evaluation", "analyze"
                ):
                    raise HTTPException(403, "缺少人才评价分析权限")
                scope = model_scope(db, actor_id)
                param_version = params_version(db)
                version = db.execute(
                    "SELECT COALESCE(MAX(version),0)+1 FROM triclass_model_runs WHERE scope_key=?", (scope,),
                ).fetchone()[0]
                trained_at = int(time.time())
                db.execute("UPDATE triclass_model_runs SET is_active=0 WHERE scope_key=? AND is_active=1", (scope,))
                serialized = [FEATURE_KEYS, artifact, {**run["training_summary"], "class_distribution": run["class_distribution"],
                         "group_cross_validation": run["group_cross_validation"]},
                              run["metrics"], run["calibration"], run["temporal_validation"],
                              run["group_validation"], run["feature_importance"]]
                model_id = db.execute(
                    """INSERT INTO triclass_model_runs
                       (version, scope_key, algorithm, train_ratio, seed, params_version, sample_size,
                        train_size, test_size, feature_keys_json, model_artifact_json, training_summary_json,
                        metrics_json, calibration_json, temporal_validation_json, group_validation_json,
                        feature_importance_json, created_by, created_by_name, created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (version, scope, body.algorithm, body.train_ratio, body.seed, param_version, len(cohort),
                     run["train_size"], run["test_size"], *(json.dumps(value, ensure_ascii=False) for value in serialized),
                     actor_id, actor_username, trained_at),
                ).lastrowid
                audit(db, actor_id, "triclass.train", str(model_id), details={"version": version})
                db.commit()
        return {
            "algorithm": body.algorithm, "sample_size": len(cohort), **run,
            "model_id": model_id, "version": version, "trained_at": trained_at,
            "persisted": body.persist, "params_version": param_version, "params_stale": False,
            "notice": f"当前演示库有效样本共 {len(cohort)} 人，指标用于教学与方法演示，正式上线需接入多届真实专家标注。",
        }

    def model_actor(db, request):
        actor, _ = current(db, request)
        if not has_category_grant(db, actor["id"], "talent_evaluation", "analyze"):
            raise HTTPException(403, "缺少人才评价分析权限")
        return actor["id"]

    @app.get("/api/triclass/models")
    def list_models(request: Request):
        with connection(path) as db:
            db.execute("BEGIN")
            actor_id = model_actor(db, request)
            scope = model_scope(db, actor_id)
            active = load_active_model(db, actor_id)
            items = [_model_report(db, actor_id, model) for model in db.execute(
                "SELECT * FROM triclass_model_runs WHERE scope_key=? ORDER BY id DESC", (scope,),
            )]
            return {"items": items, "active_model_id": active["id"] if active else None}

    @app.get("/api/triclass/models/latest")
    def latest_model(request: Request, model_id: int | None = None):
        with connection(path) as db:
            db.execute("BEGIN")
            actor_id = model_actor(db, request)
            model = load_active_model(db, actor_id, model_id)
            if model_id is not None and model is None:
                raise HTTPException(404, "未找到授权模型")
            return {"model": _model_report(db, actor_id, model) if model else None}

    @app.post("/api/triclass/models/{model_id}/activate")
    def activate_model(model_id: int, request: Request):
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor_id = model_actor(db, request)
            scope = model_scope(db, actor_id)
            model = db.execute(
                "SELECT * FROM triclass_model_runs WHERE id=? AND scope_key=?", (model_id, scope),
            ).fetchone()
            if model is None:
                raise HTTPException(404, "未找到可切换的模型")
            db.execute("UPDATE triclass_model_runs SET is_active=0 WHERE scope_key=? AND is_active=1", (scope,))
            db.execute("UPDATE triclass_model_runs SET is_active=1 WHERE id=?", (model_id,))
            audit(db, actor_id, "triclass.activate", str(model_id), details={"version": model["version"]})
            db.commit()
            return {"active_model_id": model_id}

    @app.get("/api/triclass/predict")
    def predict_saved(request: Request, model_id: int | None = None, major: str | None = None,
                      group_id: int | None = None, student_id: int | None = None, only_disagreement: bool = False):
        with connection(path) as db:
            db.execute("BEGIN")
            actor_id = model_actor(db, request)
            model = load_active_model(db, actor_id, model_id)
            if model_id is not None and model is None:
                raise HTTPException(404, "未找到授权模型")
            return predict_cohort(db, actor_id, model, major=major, group_id=group_id,
                                  student_id=student_id, only_disagreement=only_disagreement)

    @app.post("/api/triclass/llm-classify/{student_id}")
    def llm_rag_classify(student_id: int, body: LlmClassifyRequest, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            cohort = _extract_cohort(db, actor["id"], student_id=student_id)
            if not cohort:
                raise HTTPException(404, "未找到该学生的阶段评价记录")
            target = cohort[0]
            rag_hits = retrieve_rag_context(
                db, f"{target['stage']} {target['rule_label']} 预警 拔尖 一般 评价标准", top_k=3
            )
        rag_payload = [
            {"ref": f"K{i+1}", "title": h["doc_title"], "content": h["content"]}
            for i, h in enumerate(rag_hits)
        ]
        prompt = (
            "你是高校研究生院拔尖与预警识别专家。请结合下方学生五维特征与知识库 RAG 规范，将该生归入「预警学生」「一般学生」「拔尖学生」三类之一。\n"
            + (f"附加提示语：{body.custom_prompt}\n" if body.custom_prompt.strip() else "")
            + "请只返回 JSON 对象：{\"label\": \"预警学生|一般学生|拔尖学生\", \"confidence\": \"高|中|低\", \"reason\": \"2-3句中文依据，可引用 K1/K2\"}\n"
            + "学生特征："
            + json.dumps(
                {
                    "stage": target["stage"],
                    "major": target["major"],
                    "features": dict(zip(FEATURE_NAMES.values(), target["features"])),
                },
                ensure_ascii=False,
            )
            + "\n知识库 RAG 片段："
            + json.dumps(rag_payload, ensure_ascii=False)
        )
        external_prompt = (
            "你是高校研究生院拔尖与预警识别专家。请仅依据下方脱敏五维模拟得分特征，将该生归入「预警学生」「一般学生」「拔尖学生」三类之一。\n"
            "请只返回 JSON 对象：{\"label\": \"预警学生|一般学生|拔尖学生\", \"confidence\": \"高|中|低\", \"reason\": \"2-3句中文依据\"}\n"
            "学生特征："
            + json.dumps(
                {
                    "stage": target["stage"],
                    "major": target["major"],
                    "features": dict(zip(FEATURE_NAMES.values(), target["features"])),
                },
                ensure_ascii=False,
            )
        )
        raw = invoke_model(path, "review", prompt, external_review_text=external_prompt)
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError, ValueError):
            parsed = None
        if not isinstance(parsed, dict):
            parsed = {"label": target["rule_label"], "confidence": "低（格式回退）", "reason": raw[:240]}
        label = parsed.get("label") if parsed.get("label") in CLASS_LABELS else target["rule_label"]
        confidence = str(parsed.get("confidence", "中"))[:20]
        reason = str(parsed.get("reason", ""))[:500]
        now = int(time.time())
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            # 交付前复核归属：模型生成期间授权可能被撤销，
            # 且响应默认脱敏为研究编号，不回传真实姓名。
            latest = _extract_cohort(db, actor["id"], student_id=student_id)
            if not latest:
                raise HTTPException(403, "该学生已不在当前授权范围")
            if latest[0] != target:
                raise HTTPException(409, "评价依据已变化，请重新分类")
            student_row = db.execute(
                "SELECT research_id FROM students WHERE id=?", (student_id,)
            ).fetchone()
            db.execute(
                """INSERT INTO triclass_llm_results
                   (student_id, rule_label, llm_label, confidence, reason, rag_refs_json, updated_at)
                   VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(student_id) DO UPDATE SET
                     rule_label=excluded.rule_label, llm_label=excluded.llm_label,
                     confidence=excluded.confidence, reason=excluded.reason,
                     rag_refs_json=excluded.rag_refs_json, updated_at=excluded.updated_at""",
                (student_id, target["rule_label"], label, confidence, reason, json.dumps(rag_payload, ensure_ascii=False), now),
            )
            audit(db, actor["id"], "triclass.llm_classify", str(student_id), details={"label": label})
            db.commit()
        return {
            "student_id": student_id,
            "name": student_row["research_id"] if student_row else "",
            "rule_label": target["rule_label"],
            "llm_label": label,
            "confidence": confidence,
            "reason": reason,
            "rag_refs": rag_payload,
        }

    @app.get("/api/triclass/llm-results")
    def list_llm_results(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            allowed_ids = {
                c["student_id"]
                for c in _extract_cohort(db, actor["id"])
                if c.get("rag_visible")
            }
            rows = db.execute(
                "SELECT student_id, rule_label, llm_label, confidence, reason, rag_refs_json FROM triclass_llm_results"
            ).fetchall()
            items = {}
            for r in rows:
                sid = int(r["student_id"])
                if sid not in allowed_ids:
                    continue
                try:
                    rag_refs = json.loads(r["rag_refs_json"] or "[]")
                except (json.JSONDecodeError, TypeError, ValueError):
                    rag_refs = []
                items[sid] = {
                    "student_id": sid,
                    "rule_label": r["rule_label"],
                    "llm_label": r["llm_label"],
                    "confidence": r["confidence"],
                    "reason": r["reason"],
                    "rag_refs": rag_refs if isinstance(rag_refs, list) else [],
                }
            return {"items": items}

    @app.get("/api/triclass/export.xlsx")
    def export_triclass_excel(
        request: Request,
        algorithm: str = Query(default="softmax_logistic", pattern="^(softmax_logistic|mlp|decision_tree)$"),
        train_ratio: float = Query(default=0.7, ge=0.5, le=0.85),
        seed: int = Query(default=42, ge=1, le=9999),
        model_id: int | None = None,
    ) -> Response:
        with connection(path) as db:
            db.execute("BEGIN")
            actor, _ = current(db, request)
            if not has_category_grant(db, actor["id"], "talent_evaluation", "export"):
                raise HTTPException(403, "缺少人才评价导出权限")
            cohort = _extract_cohort(db, actor["id"], exporting=True)
            model_labels: dict[int, str] = {}
            if model_id is not None:
                model = load_active_model(db, actor["id"], model_id)
                if model is None:
                    raise HTTPException(404, "未找到授权模型")
                saved_predictions = _predict_rows(db, model, cohort, explain=False)
                model_labels = {p["student_id"]: p["model_label"] for p in saved_predictions}
                saved_llm = {p["student_id"]: p["llm_result"] for p in saved_predictions}
            rag_visible_ids = {c["student_id"] for c in cohort if c.get("rag_visible")}
            llm_rows = (
                {sid: val for sid, val in saved_llm.items() if sid in rag_visible_ids}
                if model_id is not None
                else {
                    int(r["student_id"]): dict(r)
                    for r in db.execute(
                        "SELECT student_id, llm_label, confidence, reason FROM triclass_llm_results"
                    )
                    if int(r["student_id"]) in rag_visible_ids
                }
            )
        if cohort and model_id is None:
            run = _run_training(cohort, algorithm, train_ratio, seed)
            model_labels = {int(p["student_id"]): str(p["model_label"]) for p in run["predictions"]}
        rows = []
        for c in cohort:
            m_label = model_labels.get(c["student_id"], "—")
            llm = llm_rows.get(c["student_id"])
            l_label = llm["llm_label"] if llm else "未运行"
            diff = "存在分歧" if (m_label != c["rule_label"] or (llm and l_label != c["rule_label"])) else "一致"
            rows.append(
                [
                    c["name"],
                    c["student_number"],
                    c["major"],
                    c["stage"],
                    c["total"] if c["total"] is not None else "暂缓",
                    c["rule_label"],
                    m_label,
                    l_label,
                    diff,
                    llm["reason"] if llm else "",
                ]
            )
        return table_excel_report(
            "三分类三方比对表",
            ["姓名", "学号", "专业", "培养阶段", "综合分", "规则分档", "自训练小模型", "大模型RAG识别", "一致性", "大模型RAG依据"],
            rows,
            "triclass_comparison.xlsx",
        )
