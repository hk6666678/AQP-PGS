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

from aqp.authorization import allowed, has_category_grant, stage_read_allowed
from aqp.candidate_warning import _course_mean_score
from aqp.eval_params import thresholds
from aqp.exports import table_excel_report
from aqp.knowledge_base import retrieve_rag_context
from aqp.model_connection import invoke_model
from aqp.stage_scoring import stage_portrait
from aqp.store import audit, connection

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


class LlmClassifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    custom_prompt: str = Field(default="", max_length=1200)


def _extract_cohort(db: sqlite3.Connection, actor_id: int, *, exporting: bool = False, student_id: int | None = None) -> list[dict[str, Any]]:
    top_thr, warn_thr = thresholds(db)
    student_filter = " AND id=?" if student_id is not None else ""
    params = (student_id,) if student_id is not None else ()
    students = db.execute(
        "SELECT id, active, student_number, name, college, major, level, entry_year FROM students WHERE active=1"
        + student_filter + " ORDER BY id", params
    ).fetchall()
    relations: dict[int, list[sqlite3.Row]] = {}
    group_filter = " WHERE r.student_id=?" if student_id is not None else ""
    for relation in db.execute(
        """SELECT r.student_id,r.group_id,r.start_date,r.end_date,g.name FROM mentor_group_relations r
           JOIN research_groups g ON g.id=r.group_id""" + group_filter, params
    ):
        relations.setdefault(relation["student_id"], []).append(relation)
    rows: list[dict[str, Any]] = []
    for s in students:
        sid = int(s["id"])
        if not stage_read_allowed(db, actor_id, s):
            continue
        if exporting and not allowed(db, actor_id, "talent_evaluation", "export", s["college"], s["major"]):
            continue
        try:
            p = stage_portrait(db, actor_id, sid)
        except PermissionError:
            continue
        if not p:
            continue
        groups = {
            r["group_id"]: r["name"] for r in relations.get(sid, [])
            if r["start_date"] <= p["cutoff"] and (r["end_date"] is None or r["end_date"] >= p["cutoff"])
        }
        group_name = next(iter(groups.values())) if len(groups) == 1 else "未归属课题组"
        if len(groups) > 1:
            group_name = "多个课题组"
        items_by_name = {item["name"]: item["score"] for item in p.get("items", [])}
        mentor_sc = float(items_by_name["导师组实力"]) if items_by_name.get("导师组实力") is not None else 75.0
        prog_sc = float(items_by_name["课程成绩与培养进展"]) if items_by_name.get("课程成绩与培养进展") is not None else 75.0
        res_sc = float(items_by_name["科研成果"]) if items_by_name.get("科研成果") is not None else 70.0
        thesis_sc = float(items_by_name["学位论文"]) if items_by_name.get("学位论文") is not None else prog_sc
        can_analyze_courses = all(
            allowed(db, actor_id, "courses", op, s["college"], s["major"])
            for op in ("view", "analyze")
        )
        c_mean = _course_mean_score(db, sid) if can_analyze_courses else None
        course_sc = float(c_mean) if c_mean is not None else prog_sc
        total = p.get("total")
        if total is None:
            rule_cls = 0 if p.get("warning_triggered") else 1
        elif float(total) >= top_thr:
            rule_cls = 2
        elif float(total) < warn_thr or p.get("warning_triggered"):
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


def _train_softmax(X: np.ndarray, y: np.ndarray, seed: int) -> tuple[Callable[[np.ndarray], np.ndarray], np.ndarray]:
    rng = np.random.default_rng(seed)
    n, d = X.shape
    W = rng.normal(0, 0.2, (d, 3))
    b = np.zeros(3)
    Y_oh = np.eye(3)[y]
    mean = X.mean(axis=0)
    std = np.where(X.std(axis=0) > 1e-6, X.std(axis=0), 1.0)
    Xn = (X - mean) / std
    for _ in range(400):
        probs = _softmax(Xn @ W + b)
        grad = (probs - Y_oh) / max(n, 1)
        W -= 0.15 * (Xn.T @ grad + 0.01 * W)
        b -= 0.15 * grad.sum(axis=0)
    imp = np.abs(W).mean(axis=1)
    imp = imp / (imp.sum() or 1.0)

    def predict(X_in: np.ndarray) -> np.ndarray:
        return _softmax(((X_in - mean) / std) @ W + b)

    return predict, imp


def _train_mlp3(X: np.ndarray, y: np.ndarray, seed: int) -> tuple[Callable[[np.ndarray], np.ndarray], np.ndarray]:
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
    for _ in range(450):
        h = np.tanh(Xn @ W1 + b1)
        probs = _softmax(h @ W2 + b2)
        g2 = (probs - Y_oh) / max(n, 1)
        g1 = (g2 @ W2.T) * (1.0 - h**2)
        W2 -= 0.12 * (h.T @ g2 + 0.005 * W2)
        b2 -= 0.12 * g2.sum(axis=0)
        W1 -= 0.12 * (Xn.T @ g1 + 0.005 * W1)
        b1 -= 0.12 * g1.sum(axis=0)
    imp = np.abs(W1).mean(axis=1)
    imp = imp / (imp.sum() or 1.0)

    def predict(X_in: np.ndarray) -> np.ndarray:
        h = np.tanh(((X_in - mean) / std) @ W1 + b1)
        return _softmax(h @ W2 + b2)

    return predict, imp


def _train_tree3(X: np.ndarray, y: np.ndarray, seed: int) -> tuple[Callable[[np.ndarray], np.ndarray], np.ndarray]:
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
            return {"leaf": True, "probs": probs}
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
            return {"leaf": True, "probs": probs}
        imp_raw[best_f] += best_gain
        m = X_sub[:, best_f] < best_t
        return {
            "leaf": False,
            "f": best_f,
            "t": best_t,
            "left": fit(X_sub[m], y_sub[m], depth + 1),
            "right": fit(X_sub[~m], y_sub[~m], depth + 1),
        }

    root = fit(X, y, 0)
    imp = imp_raw / (imp_raw.sum() or 1.0)

    def predict(X_in: np.ndarray) -> np.ndarray:
        out = np.zeros((len(X_in), 3), dtype=np.float64)
        for i, row in enumerate(X_in):
            node = root
            while not node["leaf"]:
                node = node["left"] if row[node["f"]] < node["t"] else node["right"]
            out[i] = node["probs"]
        return out

    return predict, imp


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
    trainer: Callable[[np.ndarray, np.ndarray, int], tuple[Callable[[np.ndarray], np.ndarray], np.ndarray]],
    seed: int,
) -> dict[str, Any]:
    """Out-of-time validation: train on earlier grades, evaluate on the latest grade."""
    grades = sorted({c.get("grade", "") for c in cohort if c.get("grade", "")})
    if len(grades) < 2:
        return {"available": False, "reason": "样本仅含单一入学年级，暂无法执行跨届时间外验证"}
    latest = grades[-1]
    tr_idx = [i for i, c in enumerate(cohort) if c.get("grade", "") != latest]
    te_idx = [i for i, c in enumerate(cohort) if c.get("grade", "") == latest]
    if len(tr_idx) < 4 or len(te_idx) < 2:
        return {"available": False, "reason": "按年级切分后训练或测试样本不足"}
    X = np.asarray([c["features"] for c in cohort], dtype=np.float64)
    y = np.asarray([c["rule_class"] for c in cohort], dtype=int)
    predict, _ = trainer(X[tr_idx], y[tr_idx], seed)
    te_probs = predict(X[te_idx])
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
    predict, imp = trainer(X[tr_idx], y[tr_idx], seed)

    if len(te_idx):
        te_probs = predict(X[te_idx])
        te_pred = te_probs.argmax(axis=1)
    else:
        te_probs = np.zeros((0, 3), dtype=np.float64)
        te_pred = np.zeros(0, dtype=int)
    all_probs = predict(X)
    all_pred = all_probs.argmax(axis=1)

    metrics = _metrics_3x3(y[te_idx], te_pred)
    calibration = _calibration_metrics(y[te_idx], te_probs)
    temporal = _temporal_validation(cohort, trainer, seed)
    by_group = _group_validation([cohort[i] for i in te_idx], y[te_idx], te_pred, te_probs)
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
        "train_size": len(tr_idx),
        "test_size": len(te_idx),
        "metrics": metrics,
        "calibration": calibration,
        "temporal_validation": temporal,
        "group_validation": by_group,
        "governance_notice": "本模型输出及校准/分组指标仅用于教育教学研究与辅助预警，不直接作为正式评价或学位决定依据（参考 TRIPOD+AI 透明报告规范）。",
        "feature_importance": importance,
        "predictions": predictions,
    }


def register_triclass_model(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    @app.post("/api/triclass/train")
    def train_triclass(body: TrainRequest, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            cohort = _extract_cohort(db, actor["id"])
        if len(cohort) < 6:
            raise HTTPException(400, "当前有效样本数不足 6 人，无法划分训练/测试集")
        run = _run_training(cohort, body.algorithm, body.train_ratio, body.seed)
        return {
            "algorithm": body.algorithm,
            "sample_size": len(cohort),
            **run,
            "notice": f"当前演示库有效样本共 {len(cohort)} 人，指标用于教学与方法演示，正式上线需接入多届真实专家标注。",
        }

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
            allowed_ids = {c["student_id"] for c in _extract_cohort(db, actor["id"])}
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
    ) -> Response:
        with connection(path) as db:
            actor, _ = current(db, request)
            if not has_category_grant(db, actor["id"], "talent_evaluation", "export"):
                raise HTTPException(403, "缺少人才评价导出权限")
            cohort = _extract_cohort(db, actor["id"], exporting=True)
            llm_rows = {
                int(r["student_id"]): dict(r)
                for r in db.execute("SELECT student_id, llm_label, confidence, reason FROM triclass_llm_results")
            }
        model_labels: dict[int, str] = {}
        if cohort:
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
