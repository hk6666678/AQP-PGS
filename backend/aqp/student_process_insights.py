"""Item 10 (Single-student cultivation process timeline + anomaly warning & top-talent signals)
and Item 11 (Individual cultivation quality attribution vs cohort mean).
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request

from aqp.candidate_warning import _course_mean_score
from aqp.eval_params import thresholds
from aqp.stage_scoring import stage_portrait
from aqp.store import connection


def register_student_process_insights(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    @app.get("/api/process-insights/students/{student_id}")
    def student_process_and_attribution(student_id: int, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            stu = db.execute(
                "SELECT id, student_number, name, college, major, level, entry_year FROM students WHERE id=?",
                (student_id,),
            ).fetchone()
            if stu is None:
                raise HTTPException(404, "未找到该研究生档案")

            try:
                portrait = stage_portrait(db, actor["id"], student_id)
            except PermissionError:
                raise HTTPException(403, "缺少查看该生阶段评价的授权")
            if portrait is None:
                raise HTTPException(404, "该生暂无阶段评价数据")

            # 1. Timeline events (Item 10)
            entry_year = None
            if stu["entry_year"] is not None:
                try:
                    entry_year = int(stu["entry_year"])
                except (TypeError, ValueError):
                    entry_year = None
            timeline: list[dict[str, Any]] = [
                {
                    "date": f"{entry_year}-09-01" if entry_year is not None else "",
                    "type": "入学建档",
                    "title": f"入学 · {stu['college']} / {stu['major']}（{stu['level']}）",
                    "status": "normal",
                }
            ]

            # Courses summary
            c_rows = db.execute(
                "SELECT term, course_code, payload FROM course_records WHERE student_id=? AND active=1 ORDER BY term",
                (student_id,),
            ).fetchall()
            failed_courses = 0
            for r in c_rows:
                try:
                    pl = json.loads(r["payload"]) if isinstance(r["payload"], str) else {}
                except Exception:
                    pl = {}
                if not isinstance(pl, dict):
                    pl = {}
                passed = pl.get("passed")
                zh_pass = str(pl.get("业务通过结果") or pl.get("是否通过") or "").strip()
                if passed is False or zh_pass in ("否", "不通过", "不及格") or str(pl.get("status", "")) in ("不通过", "不及格"):
                    failed_courses += 1
                    timeline.append(
                        {
                            "date": str(r["term"] or ""),
                            "type": "课程异常",
                            "title": f"课程未通过：{pl.get('课程名称') or pl.get('course_name') or r['course_code']}",
                            "status": "warning",
                        }
                    )
            if c_rows:
                c_mean = _course_mean_score(db, student_id)
                last_term = str(c_rows[-1]["term"] or (f"{entry_year + 1}-01" if entry_year is not None else ""))
                timeline.append(
                    {
                        "date": last_term,
                        "type": "课程修读",
                        "title": f"累计修读 {len(c_rows)} 门课程，均分 {c_mean:.1f}" if c_mean is not None else f"累计修读 {len(c_rows)} 门课程",
                        "status": "warning" if failed_courses else "ok",
                    }
                )

            # Milestones & warning nodes
            for n in portrait.get("warning_nodes", []):
                timeline.append(
                    {
                        "date": str(n.get("completed_on") or n.get("due_on") or ""),
                        "type": "培养节点",
                        "title": f"{n['node']} · {'已完成' if n.get('completed_on') else ('逾期未完成' if n.get('overdue') else '期限内待完成')}",
                        "status": "warning" if n.get("overdue") else ("ok" if n.get("completed_on") else "normal"),
                    }
                )

            # Research outputs
            pub_cnt = len(portrait.get("research_scores", []))
            if pub_cnt > 0:
                timeline.append(
                    {
                        "date": str(portrait.get("cutoff") or ""),
                        "type": "科研产出",
                        "title": f"已登记 {pub_cnt} 篇科研论文，科研维度得分 {portrait.get('research_score') or '—'}",
                        "status": "top" if (portrait.get("research_score") or 0) >= 85 else "ok",
                    }
                )

            # Anomalies & Top-talent signals (Item 10)
            top_thr, warn_thr = thresholds(db)
            warnings: list[str] = []
            if failed_courses > 0:
                warnings.append(f"存在 {failed_courses} 门课程未通过")
            for n in portrait.get("warning_nodes", []):
                if n.get("overdue"):
                    warnings.append(f"培养节点「{n['node']}」逾期未完成（截止 {n['due_on']}）")
            if portrait.get("total") is not None and float(portrait["total"]) < warn_thr:
                warnings.append(f"阶段综合评分 {portrait['total']} 分，低于预警线 {warn_thr} 分")

            top_signals: list[str] = []
            if portrait.get("total") is not None and float(portrait["total"]) >= top_thr:
                top_signals.append(f"阶段综合评分 {portrait['total']} 分，达到拔尖档（≥{top_thr} 分）")
            if (portrait.get("research_score") or 0) >= 85:
                top_signals.append(f"科研成果维度得分 {portrait.get('research_score')} 分（高水平产出突出）")
            if portrait.get("candidate_recommended") is True:
                top_signals.append("多特征决策树与神经网络一致推荐为拔尖候选")

            # 2. Individual attribution vs same-stage cohort mean (Item 11)
            target_stage = portrait.get("stage")
            peer_rows = db.execute("SELECT id FROM students").fetchall()
            dim_sums: dict[str, list[float]] = {}
            for pr in peer_rows:
                if int(pr["id"]) == student_id:
                    pp = portrait
                else:
                    try:
                        pp = stage_portrait(db, actor["id"], int(pr["id"]))
                    except PermissionError:
                        continue
                if not pp or (target_stage and pp.get("stage") != target_stage):
                    continue
                for it in pp.get("items", []):
                    if it.get("score") is not None:
                        dim_sums.setdefault(str(it["name"]), []).append(float(it["score"]))

            attributions = []
            for it in portrait.get("items", []):
                name = str(it["name"])
                sc = it.get("score")
                wt = int(it.get("weight") or 0)
                if sc is None or wt == 0:
                    continue
                peer_list = dim_sums.get(name) or [float(sc)]
                cohort_mean = round(sum(peer_list) / len(peer_list), 1)
                delta = round(float(sc) - cohort_mean, 1)
                weighted_delta = round(delta * wt / 100.0, 2)
                attributions.append(
                    {
                        "factor": name,
                        "student_score": float(sc),
                        "cohort_mean": cohort_mean,
                        "delta": delta,
                        "weight": wt,
                        "weighted_delta": weighted_delta,
                        "direction": "拉高" if delta >= 0 else "拖累",
                    }
                )
            attributions.sort(key=lambda x: abs(float(x["weighted_delta"])), reverse=True)

            return {
                "student": dict(stu),
                "stage": portrait.get("stage"),
                "total": portrait.get("total"),
                "risk_level": "高风险" if len(warnings) >= 2 else ("中风险" if len(warnings) == 1 else "正常"),
                "warnings": warnings,
                "top_signals": top_signals,
                "timeline": timeline,
                "attributions": attributions,
            }
