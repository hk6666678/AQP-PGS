"""Score visible individual contributions under the research-demo-v1 trial rules."""
import json
import sqlite3
from typing import Any

from aqp.authorization import allowed
from aqp.research_outputs import current_participant
from aqp.store import memo


def normalize_issn(value: str) -> str:
    compact = value.strip().upper().replace(" ", "").replace("-", "")
    return f"{compact[:4]}-{compact[4:]}" if len(compact) == 8 else value.strip().upper()


def authorship_factor(db: sqlite3.Connection, rule: sqlite3.Row, rank: int) -> float:
    return memo(db, ("authorship_factor", rule["version"], rank), lambda: _authorship_factor(db, rule, rank))


def _authorship_factor(db: sqlite3.Connection, rule: sqlite3.Row, rank: int) -> float:
    row = db.execute(
        "SELECT factor FROM simulation_authorship_factors WHERE version=? AND rank=?",
        (rule["version"], rank),
    ).fetchone()
    if row is not None:
        return float(row["factor"])
    return 1.0 if rank == 1 else float(rule["other_author_factor"])


def paper_band(db: sqlite3.Connection, details: dict[str, str], unlisted: float) -> tuple[str, float | None, str, list[str]]:
    key = (
        details.get("发表年份", "").strip(),
        details.get("期刊名称", "").strip(),
        normalize_issn(details.get("ISSN", "")),
        unlisted,
    )
    status, base, label, matches = memo(db, ("paper_band",) + key, lambda: _paper_band(db, details, unlisted))
    return status, base, label, list(matches)


def _paper_band(db: sqlite3.Connection, details: dict[str, str], unlisted: float) -> tuple[str, float | None, str, list[str]]:
    year = details.get("发表年份", "").strip()
    journal = details.get("期刊名称", "").strip()
    issn = normalize_issn(details.get("ISSN", ""))
    label = f"{year or '年份待核'} · {journal or issn or '缺少期刊信息'}"
    if not journal and not issn:
        return "待人工匹配", None, label, []
    if not year:
        return "发表日期待核", None, label, []
    catalogue_year = memo(db, ("catalogue_year", year), lambda: db.execute(
        "SELECT complete FROM simulation_catalogue_years WHERE year=?", (year,)
    ).fetchone())
    if not catalogue_year or not catalogue_year["complete"]:
        return "目录待补齐", None, label, []
    match = db.execute(
        """SELECT name FROM simulation_journals WHERE (LOWER(name)=LOWER(?) OR UPPER(issn)=?)
           AND (?='' OR LOWER(name)=LOWER(?)) AND (?='' OR UPPER(issn)=?)""",
        (journal, issn, journal, journal, issn, issn),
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


def _active_output_rows(db: sqlite3.Connection, table: str) -> list[tuple[str, dict[str, Any]]]:
    def load() -> list[tuple[str, dict[str, Any]]]:
        rows: list[tuple[str, dict[str, Any]]] = []
        for record in db.execute(f"SELECT business_key,payload FROM {table} WHERE active=1 ORDER BY id"):
            try:
                payload = json.loads(record["payload"]) if isinstance(record["payload"], str) else {}
            except (ValueError, RecursionError):
                payload = None
            if isinstance(payload, dict):
                rows.append((str(record["business_key"]), payload))
        return rows

    return memo(db, ("active_output_rows", table), load)


def research_scores(db: sqlite3.Connection, actor: int, student_id: int, cutoff: str,
                    rule: sqlite3.Row | None, stage_total: float | None) -> dict[str, Any]:
    if rule is None:
        return {"research_scores": [], "research_restricted": [],
                "research_confirmed_points": None, "research_weighted_total": None,
                "research_weight": None, "research_cap": None, "research_version": None}
    student = memo(db, ("student_row_any", student_id), lambda: db.execute(
        "SELECT * FROM students WHERE id=?", (student_id,)
    ).fetchone())
    if student is None:
        return {"research_scores": [], "research_restricted": [],
                "research_confirmed_points": 0, "research_weighted_total": None,
                "research_weight": rule["weight_percent"], "research_cap": rule["score_cap"],
                "research_version": rule["version"]}
    scores = []
    restricted = []
    entry_year = str(student["entry_year"] or "")
    for category, table, label in (("research_papers", "research_outputs", "论文"), ("patents", "patents_outputs", "专利")):
        if not all(allowed(db, actor, category, op, student["college"], student["major"])
                   for op in ("view", "identity", "analyze")):
            restricted.append(label)
            continue
        records = [
            {"business_key": key, "payload": payload}
            for key, payload in _active_output_rows(db, table)
            if any(p.get("student_number") == student["student_number"] for p in payload.get("participants") or [])
        ]
        seen_keys: set[str] = set()
        for record in records:
            if record["business_key"] in seen_keys:
                continue
            seen_keys.add(record["business_key"])
            payload = record["payload"]
            participant = next(p for p in payload["participants"] if p.get("student_number") == student["student_number"])
            permitted, linked = current_participant(db, actor, category, "view", participant)
            if not permitted or linked is None:
                if label not in restricted:
                    restricted.append(label)
                continue
            details = payload.get("details", {})
            role = str(participant.get("role") or "")
            rank_raw = participant.get("order")
            try:
                rank = int(rank_raw) if rank_raw not in (None, "") else 1
            except (TypeError, ValueError):
                rank = 1
            factor = authorship_factor(db, rule, rank)
            if category == "research_papers":
                year = details.get("发表年份", "").strip()
                published = details.get("发表日期", "").strip()
                if (year and year > cutoff[:4]) or (published and published > cutoff):
                    continue
                if entry_year and year and year < entry_year:
                    continue
                status, base, basis, matches = paper_band(db, details, rule["unlisted_points"])
                if status in ("已计分", "确认未收录") and year == cutoff[:4] and not published and cutoff[5:] < "12-31":
                    status, base = "发表日期待核", None
                    basis = f"{year} · {details.get('期刊名称') or details.get('ISSN') or '期刊'} · 仅登记 {year} 年，待核是否不晚于 {cutoff}"
                if role == "共同第一作者":
                    proof = details.get("共一署名依据", "").strip()
                    if proof:
                        factor = 1.0
                        basis += f" · 共一依据 {proof}"
                    elif rank > 1:
                        if status in ("已计分", "确认未收录"):
                            status = "共一依据待补"
                        basis += " · 待补共同第一作者正式标注或官方证明"
            else:
                applied = details.get("申请日期", "").strip()
                if details.get("专利类型") not in ("发明", "发明专利") or (applied and applied > cutoff):
                    continue
                granted = details.get("授权日期", "").strip()
                accepted = details.get("受理日期", "").strip()
                if entry_year and ((granted and granted[:4] < entry_year) or (not granted and applied and applied[:4] < entry_year)):
                    continue
                matches = []
                if granted and granted <= cutoff:
                    base = rule["invention_points"]
                    status, basis = "已授权", f"授权日期 {granted} · 模拟授权档 {base:g} 分"
                elif accepted and accepted <= cutoff:
                    status, base, basis = "已受理", 0, f"受理日期 {accepted} · 截止日尚无授权"
                else:
                    continue
            personal = None if base is None or status == "共一依据待补" else round(base * factor, 2)
            scores.append({"key": record["business_key"], "title": payload.get("title", ""), "kind": label,
                           "base": base, "personal": personal, "role": f"第{rank}位 · {role}",
                           "basis": f"{basis} · 署名折算 {factor:g} 倍" if personal is not None else basis,
                           "matches": matches, "status": status})
    subtotal = round(sum(r["personal"] for r in scores if r["personal"] is not None), 2)
    weighted_total = None
    weight = rule["weight_percent"]
    if stage_total is not None and not restricted and all(r["personal"] is not None for r in scores):
        weighted_total = round((stage_total * (100 - weight) + min(subtotal, rule["score_cap"]) * weight) / 100, 2)
    return {"research_scores": scores, "research_restricted": restricted,
            "research_confirmed_points": subtotal, "research_weighted_total": weighted_total,
            "research_weight": weight, "research_cap": rule["score_cap"], "research_version": rule["version"]}
