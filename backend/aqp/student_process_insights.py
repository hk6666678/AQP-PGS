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

from aqp.analysis import outcome
from aqp.authorization import allowed, stage_read_allowed
from aqp.eval_params import thresholds
from aqp.stage_scoring import stage_portrait
from aqp.store import connection


def register_student_process_insights(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    @app.get("/api/process-insights/students/{student_id}")
    def student_process_and_attribution(student_id: int, request: Request, include_attribution: bool = True) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN")
            actor, _ = current(db, request)
            stu = db.execute(
                "SELECT active, id, student_number, name, college, major, level, entry_year FROM students WHERE id=?",
                (student_id,),
            ).fetchone()
            if stu is None:
                raise HTTPException(404, "未找到该研究生档案")

            if not stage_read_allowed(db, actor["id"], stu):
                raise HTTPException(403, "缺少查看该生阶段评价的授权")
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
            courses_allowed = all(
                allowed(db, actor["id"], "courses", op, stu["college"], stu["major"])
                for op in ("view", "identity", "analyze")
            )
            rules = [dict(rule) for rule in db.execute(
                "SELECT * FROM pass_rules WHERE college=? AND major=? AND category='courses' ORDER BY id",
                (stu["college"], stu["major"]),
            )] if courses_allowed else []
            c_rows = db.execute(
                "SELECT term, course_code, payload FROM course_records WHERE student_id=? AND active=1 AND state='linked' ORDER BY term",
                (student_id,),
            ).fetchall() if courses_allowed else []
            failed_courses = 0
            term_scores: dict[str, list[float]] = {}
            term_counts: dict[str, int] = {}
            for r in c_rows:
                try:
                    pl = json.loads(r["payload"]) if isinstance(r["payload"], str) else {}
                except (json.JSONDecodeError, TypeError, ValueError):
                    pl = {}
                if not isinstance(pl, dict):
                    pl = {}
                status, _ = outcome(pl, rules)
                if status == "不通过":
                    failed_courses += 1
                    timeline.append(
                        {
                            "date": str(r["term"] or ""),
                            "type": "课程异常",
                            "title": f"课程未通过：{pl.get('课程名称') or pl.get('course_name') or r['course_code']}",
                            "status": "warning",
                        }
                    )
                term_key = str(r["term"] or (f"{entry_year + 1}-01" if entry_year is not None else "未知学期"))
                term_counts[term_key] = term_counts.get(term_key, 0) + 1
                raw_score = next((pl[k] for k in ("原始成绩", "score", "grade") if pl.get(k) is not None), None)
                try:
                    score = float(raw_score)
                except (TypeError, ValueError):
                    continue
                if 0 <= score <= 100:
                    term_scores.setdefault(term_key, []).append(score)
            for term_key in sorted(term_counts):
                scores_t = term_scores.get(term_key, [])
                mean_txt = f"，学期均分 {sum(scores_t) / len(scores_t):.1f}" if scores_t else ""
                timeline.append(
                    {
                        "date": term_key,
                        "type": "学期课程",
                        "title": f"{term_key} 修读 {term_counts[term_key]} 门课程{mean_txt}",
                        "status": "ok" if (not scores_t or sum(scores_t) / len(scores_t) >= 80) else "normal",
                    }
                )
            if c_rows:
                all_scores = [score for scores in term_scores.values() for score in scores]
                c_mean = sum(all_scores) / len(all_scores) if all_scores else None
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

            # Individual research outputs (chronological)
            research_scores = portrait.get("research_scores", [])
            for item in research_scores[:8]:
                yr = str(item.get("year") or portrait.get("cutoff") or "")
                timeline.append(
                    {
                        "date": yr,
                        "type": f"科研·{item.get('kind') or '成果'}",
                        "title": f"{item.get('title') or item.get('key')}（{item.get('status') or '已登记'}，个人分 {item.get('personal') if item.get('personal') is not None else '待核'}）",
                        "status": "top" if (item.get("personal") or 0) >= 6 else "ok",
                    }
                )

            # Thesis upload & review milestone
            thesis_paper = portrait.get("thesis_paper")
            if isinstance(thesis_paper, dict) and thesis_paper.get("title"):
                t_score = portrait.get("thesis_score")
                t_status = portrait.get("thesis_status") or "已提交"
                timeline.append(
                    {
                        "date": str(portrait.get("cutoff") or ""),
                        "type": "学位论文",
                        "title": f"《{thesis_paper['title']}》· {t_status}" + (f"（评阅得分 {t_score}）" if t_score is not None else ""),
                        "status": "top" if (t_score or 0) >= 85 else ("ok" if t_score is not None else "normal"),
                    }
                )

            # Keep 入学建档 first and sort subsequent lifecycle events chronologically (empty dates last)
            timeline[1:] = sorted(timeline[1:], key=lambda ev: (ev["date"] == "", str(ev["date"])))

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
            peer_rows = db.execute(
                "SELECT id,active,college,major FROM students WHERE active=1"
            ) if include_attribution else ()
            dim_sums: dict[str, list[float]] = {}
            for pr in peer_rows:
                if int(pr["id"]) == student_id:
                    pp = portrait
                else:
                    if not stage_read_allowed(db, actor["id"], pr):
                        continue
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
            for it in portrait.get("items", []) if include_attribution else ():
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
                "student": {key: stu[key] for key in dict(stu) if key != "active"},
                "stage": portrait.get("stage"),
                "total": portrait.get("total"),
                "risk_level": "高风险" if len(warnings) >= 2 else ("中风险" if len(warnings) == 1 else "正常"),
                "warnings": warnings,
                "top_signals": top_signals,
                "timeline": timeline,
                "attributions": attributions,
            }
