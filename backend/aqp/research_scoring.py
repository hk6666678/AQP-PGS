"""Score visible individual contributions under the research-demo-v1 trial rules."""
import json
import sqlite3
from typing import Any

from aqp.authorization import allowed
from aqp.research_outputs import current_participant


def paper_band(db: sqlite3.Connection, details: dict[str, str], unlisted: float) -> tuple[str, float | None, str, list[str]]:
    year = details.get("发表年份", "")
    journal = details.get("期刊名称", "")
    issn = details.get("ISSN", "")
    label = f"{year or '年份待核'} · {journal or issn or '缺少期刊信息'}"
    if not db.execute("SELECT 1 FROM simulation_catalogue_years WHERE year=?", (year,)).fetchone():
        return "目录待补齐", None, label, []
    match = db.execute(
        """SELECT name FROM simulation_journals WHERE (name=? OR issn=?)
           AND (?='' OR name=?) AND (?='' OR issn=?)""", (journal, issn, journal, journal, issn, issn)
    ).fetchone()
    if not match:
        return "待人工匹配", None, label, []
    entries = db.execute(
        "SELECT catalogue, points FROM simulation_journal_entries WHERE year=? AND journal=? ORDER BY points DESC,catalogue",
        (year, match["name"]),
    ).fetchall()
    matches = [f"{row['catalogue']} {row['points']:g}分" for row in entries]
    if not entries:
        return "确认未收录", unlisted, f"{label} · 已核对当年完整模拟目录，未收录档 {unlisted:g} 分", []
    return "已计分", entries[0]["points"], f"{label} · 采用 {matches[0]}", matches


def research_scores(db: sqlite3.Connection, actor: int, student_id: int, cutoff: str,
                    rule: sqlite3.Row, stage_total: float | None) -> dict[str, Any]:
    student = db.execute("SELECT * FROM students WHERE id=?", (student_id,)).fetchone()
    scores = []
    restricted = []
    for category, table, label in (("research_papers", "research_outputs", "论文"), ("patents", "patents_outputs", "专利")):
        if not all(allowed(db, actor, category, op, student["college"], student["major"])
                   for op in ("view", "identity", "analyze")):
            restricted.append(label)
            continue
        records = db.execute(
            f"""SELECT business_key,payload FROM {table} WHERE active=1 AND EXISTS
                (SELECT 1 FROM json_each(payload,'$.participants') p
                 WHERE json_extract(p.value,'$.student_number')=?) ORDER BY id""", (student["student_number"],)
        )
        for record in records:
            payload = json.loads(record["payload"])
            participant = next(p for p in payload["participants"] if p["student_number"] == student["student_number"])
            permitted, linked = current_participant(db, actor, category, "view", participant)
            if not permitted or linked is None:
                continue
            details = payload.get("details", {})
            role = participant["role"]
            rank = participant["order"]
            factor = 1.0 if rank == 1 else rule["other_author_factor"]
            if category == "research_papers":
                year = details.get("发表年份", "")
                published = details.get("发表日期", "")
                if year > cutoff[:4] or published > cutoff:
                    continue
                status, base, basis, matches = paper_band(db, details, rule["unlisted_points"])
                if year == cutoff[:4] and not published:
                    status, base = "发表日期待核", None
                if role == "共同第一作者":
                    proof = details.get("共一署名依据", "")
                    if proof:
                        factor = 1.0
                        basis += f" · 共一依据 {proof}"
                    else:
                        status = "共一依据待补"
            else:
                if details.get("专利类型") not in ("发明", "发明专利") or details.get("申请日期", "") > cutoff:
                    continue
                granted = details.get("授权日期", "")
                accepted = details.get("受理日期", "")
                matches = []
                if granted and granted <= cutoff:
                    base = rule["invention_points"]
                    status, basis = "已授权", f"授权日期 {granted} · 模拟授权档 {base:g} 分"
                elif accepted and accepted <= cutoff:
                    status, base, basis = "已受理", 0, f"受理日期 {accepted} · 截止日尚无授权"
                else:
                    status, base, basis = "已申请", 0, f"申请日期 {details['申请日期']} · 待受理依据"
            personal = None if base is None or status == "共一依据待补" else round(base * factor, 2)
            scores.append({"key": record["business_key"], "title": payload["title"], "kind": label,
                           "base": base, "personal": personal, "role": f"第{rank}位 · {role}",
                           "basis": f"{basis} · 署名折算 {factor:g} 倍" if personal is not None else basis,
                           "matches": matches, "status": status})
    subtotal = sum(r["personal"] for r in scores if r["personal"] is not None)
    weighted_total = None
    weight = rule["weight_percent"]
    if stage_total is not None and not restricted and all(r["personal"] is not None for r in scores):
        weighted_total = round((stage_total * (100 - weight) + min(subtotal, rule["score_cap"]) * weight) / 100, 2)
    return {"research_scores": scores, "research_restricted": restricted,
            "research_confirmed_points": subtotal, "research_weighted_total": weighted_total,
            "research_weight": weight, "research_cap": rule["score_cap"], "research_version": rule["version"]}
