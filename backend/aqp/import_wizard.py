"""Multi-step Excel/CSV import wizard with idempotent deduplication and completeness audit."""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile

from aqp.account_sync import sync_person_accounts
from aqp.accounts import require_admin
from aqp.store import audit, connection
from aqp.tabular import excel_rows


def _extract_table_rows(
    raw_rows: list[tuple[int, list[str]]],
    required: dict[str, tuple[str, ...]],
) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    if not raw_rows:
        return [], []
    header_idx: int | None = None
    for idx in range(min(5, len(raw_rows))):
        candidate = raw_rows[idx][1]
        if all(not set(candidate).isdisjoint(aliases) for aliases in required.values()):
            header_idx = idx
            break
    if header_idx is None:
        first_nonempty = next((c for c in raw_rows[0][1] if c), "")
        header_idx = 1 if first_nonempty.upper() == "AQP-PGS" and len(raw_rows) > 1 else 0
    header = raw_rows[header_idx][1]
    rows: list[tuple[int, dict[str, str]]] = []
    for number, vals in raw_rows[header_idx + 1 :]:
        item = {
            header[i]: vals[i] if i < len(vals) else ""
            for i in range(len(header))
            if header[i]
        }
        if any(item.values()):
            rows.append((number, item))
            if len(rows) > 20000:
                raise HTTPException(422, "数据行数超过20000")
    return header, rows


def read_import_table(
    filename: str, raw: bytes, required: dict[str, tuple[str, ...]],
) -> list[tuple[int, dict[str, str]]]:
    lower = (filename or "").lower()
    raw_rows: list[tuple[int, list[str]]] = []
    if lower.endswith(".csv"):
        text = raw.decode("utf-8-sig", errors="replace")
        for number, vals in enumerate(csv.reader(io.StringIO(text)), 1):
            cleaned = [str(c or "").strip() for c in vals]
            if any(cleaned):
                raw_rows.append((number, cleaned))
                if len(raw_rows) > 20010:
                    raise HTTPException(422, "数据行数超过20000")
    elif lower.endswith(".xlsx"):
        with excel_rows(raw) as it:
            for number, vals in enumerate(it, 1):
                cleaned = [str(c if c is not None else "").strip() for c in vals]
                if any(cleaned):
                    raw_rows.append((number, cleaned))
                    if len(raw_rows) > 20010:
                        raise HTTPException(422, "数据行数超过20000")
    else:
        raise HTTPException(400, "仅支持 .xlsx 或 .csv 文件")
    header, rows = _extract_table_rows(raw_rows, required)
    if not header or not any(header):
        raise HTTPException(422, "文件为空，请使用带表头和数据行的模板")
    missing = [label for label, aliases in required.items() if set(header).isdisjoint(aliases)]
    if missing:
        raise HTTPException(422, f"表头缺少必填列：{'、'.join(missing)}")
    if not rows:
        raise HTTPException(422, "文件只有表头或空白行，没有可导入的数据")
    return rows


def _pick(row: dict[str, str], *keys: str) -> str:
    for k in keys:
        if row.get(k):
            return row[k]
    return ""


async def read_limited(file: UploadFile, limit: int = 10 * 1024 * 1024) -> bytes:
    """鉴权后按上限读取上传体，防止未过滤的上传耗尽内存。"""
    raw = await file.read(limit + 1)
    if len(raw) > limit:
        raise HTTPException(413, "文件超过10MB")
    return raw


def completeness_report(db: sqlite3.Connection) -> dict[str, Any]:
    counts = {
        "students": int(db.execute("SELECT COUNT(*) FROM students").fetchone()[0]),
        "mentors": int(db.execute("SELECT COUNT(*) FROM mentor_directory").fetchone()[0]),
        "groups": int(db.execute("SELECT COUNT(*) FROM research_groups").fetchone()[0]),
        "relations": int(db.execute("SELECT COUNT(*) FROM mentor_group_relations").fetchone()[0]),
        "courses": int(db.execute("SELECT COUNT(*) FROM course_records WHERE active=1").fetchone()[0]),
        "milestones": int(db.execute("SELECT COUNT(*) FROM milestone_records WHERE active=1").fetchone()[0]),
        "outputs": int(db.execute("SELECT COUNT(*) FROM research_outputs WHERE active=1").fetchone()[0]),
    }

    dup_students = [
        {"student_number": r["student_number"], "count": int(r["cnt"])}
        for r in db.execute(
            "SELECT student_number, COUNT(*) AS cnt FROM students GROUP BY student_number HAVING COUNT(*) > 1"
        )
    ]

    no_mentor = [
        {"id": int(r["id"]), "student_number": r["student_number"], "name": r["name"]}
        for r in db.execute(
            """SELECT s.id, s.student_number, s.name FROM students s
               LEFT JOIN mentor_group_relations r ON r.student_id = s.id
               WHERE r.id IS NULL ORDER BY s.id"""
        )
    ]

    no_courses = [
        {"id": int(r["id"]), "student_number": r["student_number"], "name": r["name"]}
        for r in db.execute(
            """SELECT s.id, s.student_number, s.name FROM students s
               LEFT JOIN course_records c ON c.student_id = s.id AND c.active = 1
               WHERE c.id IS NULL ORDER BY s.id"""
        )
    ]

    no_milestones = [
        {"id": int(r["id"]), "student_number": r["student_number"], "name": r["name"]}
        for r in db.execute(
            """SELECT s.id, s.student_number, s.name FROM students s
               LEFT JOIN milestone_records m ON m.student_id = s.id AND m.active = 1
               WHERE m.id IS NULL ORDER BY s.id"""
        )
    ]

    if counts["students"] == 0:
        score = 0.0
    else:
        total_stu = counts["students"]
        score = round(
            (
                (1.0 - len(no_mentor) / total_stu) * 0.4
                + (1.0 - len(no_courses) / total_stu) * 0.3
                + (1.0 - len(no_milestones) / total_stu) * 0.3
            )
            * 100.0,
            1,
        )

    return {
        "counts": counts,
        "completeness_score": score,
        "checks": {
            "duplicate_student_numbers": {"count": len(dup_students), "samples": dup_students[:10]},
            "students_without_mentor": {"count": len(no_mentor), "samples": no_mentor[:10]},
            "students_without_courses": {"count": len(no_courses), "samples": no_courses[:10]},
            "students_without_milestones": {"count": len(no_milestones), "samples": no_milestones[:10]},
        },
    }


def register_import_wizard(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    @app.get("/api/import-wizard/completeness")
    def get_completeness(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
            return completeness_report(db)

    @app.post("/api/import-wizard/students")
    async def import_students_idempotent(
        request: Request, file: Annotated[UploadFile, File()]
    ) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
        raw = await read_limited(file)
        columns = {"学号": ("学号", "student_number", "学生学号"), "姓名": ("姓名", "name", "学生姓名")}
        rows = read_import_table(file.filename or "upload.xlsx", raw, columns)
        inserted = 0
        skipped_duplicate = 0
        errors = []
        duplicates: list[str] = []
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            require_admin(actor)
            existing = {
                str(r["student_number"])
                for r in db.execute("SELECT student_number FROM students")
            }
            for number, row in rows:
                sn = _pick(row, *columns["学号"])
                name = _pick(row, *columns["姓名"])
                college = _pick(row, "所属学院", "学院", "college") or "经济与管理学院"
                major = _pick(row, "专业", "major") or "管理科学与工程"
                level = _pick(row, "层次", "培养层次", "level", "degree_level") or "硕士"
                ey_raw = _pick(row, "入学年份", "年级", "entry_year") or "2024"
                if not sn or not name:
                    missing = "、".join(field for field, value in (("学号", sn), ("姓名", name)) if not value)
                    errors.append({"row": number, "message": f"缺少必填字段：{missing}"})
                    continue
                if sn in existing:
                    skipped_duplicate += 1
                    if len(duplicates) < 10:
                        duplicates.append(sn)
                    continue
                try:
                    ey = int(ey_raw)
                except ValueError:
                    errors.append({"row": number, "message": "入学年份须为整数"})
                    continue
                rid = f"R-{uuid.uuid4().hex[:16]}"
                payload_json = json.dumps(row, ensure_ascii=False)
                db.execute(
                    """INSERT INTO students (research_id, student_number, name, college, major, level, entry_year, payload)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (rid, sn, name, college, major, level, ey, payload_json),
                )
                existing.add(sn)
                inserted += 1
            audit(db, actor["id"], "import_wizard.students", "students", details={"inserted": inserted, "skipped_duplicate": skipped_duplicate})
            account_sync = sync_person_accounts(db, actor["id"]) if inserted else {"conflicts": []}
            db.commit()
        return {
            "total": len(rows),
            "inserted": inserted,
            "skipped_duplicate": skipped_duplicate,
            "invalid": len(errors),
            "errors": errors,
            "duplicates": duplicates,
            "account_sync": account_sync,
        }

    @app.post("/api/import-wizard/mentors")
    async def import_mentors_idempotent(
        request: Request, file: Annotated[UploadFile, File()]
    ) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
        raw = await read_limited(file)
        columns = {"导师工号": ("导师工号", "导师业务编号", "工号", "mentor_number"), "姓名": ("姓名", "导师姓名", "name")}
        rows = read_import_table(file.filename or "upload.xlsx", raw, columns)
        inserted = 0
        skipped_duplicate = 0
        errors = []
        duplicates: list[str] = []
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            require_admin(actor)
            existing = {
                str(r["mentor_number"])
                for r in db.execute("SELECT mentor_number FROM mentor_directory")
            }
            for number, row in rows:
                mn = _pick(row, *columns["导师工号"])
                name = _pick(row, *columns["姓名"])
                college = _pick(row, "所属学院", "学院", "college") or "经济与管理学院"
                major = _pick(row, "专业", "major") or "管理科学与工程"
                if not mn or not name:
                    missing = "、".join(field for field, value in (("导师工号", mn), ("姓名", name)) if not value)
                    errors.append({"row": number, "message": f"缺少必填字段：{missing}"})
                    continue
                if mn in existing:
                    skipped_duplicate += 1
                    if len(duplicates) < 10:
                        duplicates.append(mn)
                    continue
                db.execute(
                    """INSERT INTO mentor_directory (mentor_number, name, college, major, version)
                       VALUES (?,?,?,?,1)""",
                    (mn, name, college, major),
                )
                existing.add(mn)
                inserted += 1
            audit(db, actor["id"], "import_wizard.mentors", "mentors", details={"inserted": inserted, "skipped_duplicate": skipped_duplicate})
            account_sync = sync_person_accounts(db, actor["id"]) if inserted else {"conflicts": []}
            db.commit()
        return {
            "total": len(rows),
            "inserted": inserted,
            "skipped_duplicate": skipped_duplicate,
            "invalid": len(errors),
            "errors": errors,
            "duplicates": duplicates,
            "account_sync": account_sync,
        }
