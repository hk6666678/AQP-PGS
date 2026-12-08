"""Multi-step Excel/CSV import wizard with idempotent deduplication and completeness audit."""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from openpyxl import load_workbook

from aqp.account_sync import sync_person_accounts
from aqp.accounts import require_admin
from aqp.store import audit, connection


def _read_tabular(filename: str, raw: bytes) -> list[dict[str, str]]:
    lower = (filename or "").lower()
    rows: list[dict[str, str]] = []
    if lower.endswith(".csv"):
        text = raw.decode("utf-8-sig", errors="replace")
        for row in csv.DictReader(io.StringIO(text)):
            cleaned = {str(k).strip(): str(v or "").strip() for k, v in row.items() if k is not None}
            if any(cleaned.values()):
                rows.append(cleaned)
                if len(rows) > 20000:
                    raise HTTPException(422, "数据行数超过20000")
        return rows
    if lower.endswith(".xlsx"):
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        ws = wb.active
        if ws is None:
            return []
        it = ws.iter_rows(values_only=True)
        try:
            header = [str(c or "").strip() for c in next(it)]
        except StopIteration:
            return []
        for vals in it:
            item = {header[i]: str(vals[i] if i < len(vals) and vals[i] is not None else "").strip() for i in range(len(header)) if header[i]}
            if any(item.values()):
                rows.append(item)
                if len(rows) > 20000:
                    raise HTTPException(422, "数据行数超过20000")
        return rows
    raise HTTPException(400, "仅支持 .xlsx 或 .csv 文件")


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
        request: Request, file: UploadFile = File(...)
    ) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
        raw = await read_limited(file)
        rows = _read_tabular(file.filename or "upload.xlsx", raw)
        inserted = 0
        skipped_duplicate = 0
        invalid = 0
        duplicates: list[str] = []
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
            existing = {
                str(r["student_number"])
                for r in db.execute("SELECT student_number FROM students")
            }
            for row in rows:
                sn = _pick(row, "学号", "student_number", "学生学号")
                name = _pick(row, "姓名", "name", "学生姓名")
                college = _pick(row, "学院", "college") or "经济与管理学院"
                major = _pick(row, "专业", "major") or "管理科学与工程"
                level = _pick(row, "层次", "培养层次", "level", "degree_level") or "硕士"
                ey_raw = _pick(row, "入学年份", "年级", "entry_year") or "2024"
                if not sn or not name:
                    invalid += 1
                    continue
                if sn in existing:
                    skipped_duplicate += 1
                    if len(duplicates) < 10:
                        duplicates.append(sn)
                    continue
                try:
                    ey = int(ey_raw)
                except ValueError:
                    ey = 2024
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
            account_sync = sync_person_accounts(db, actor["id"])
            db.commit()
        return {
            "total": len(rows),
            "inserted": inserted,
            "skipped_duplicate": skipped_duplicate,
            "invalid": invalid,
            "duplicates": duplicates,
            "account_sync": account_sync,
        }

    @app.post("/api/import-wizard/mentors")
    async def import_mentors_idempotent(
        request: Request, file: UploadFile = File(...)
    ) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
        raw = await read_limited(file)
        rows = _read_tabular(file.filename or "upload.xlsx", raw)
        inserted = 0
        skipped_duplicate = 0
        invalid = 0
        duplicates: list[str] = []
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
            existing = {
                str(r["mentor_number"])
                for r in db.execute("SELECT mentor_number FROM mentor_directory")
            }
            for row in rows:
                mn = _pick(row, "导师工号", "工号", "mentor_number")
                name = _pick(row, "姓名", "导师姓名", "name")
                college = _pick(row, "学院", "college") or "经济与管理学院"
                major = _pick(row, "专业", "major") or "管理科学与工程"
                if not mn or not name:
                    invalid += 1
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
            account_sync = sync_person_accounts(db, actor["id"])
            db.commit()
        return {
            "total": len(rows),
            "inserted": inserted,
            "skipped_duplicate": skipped_duplicate,
            "invalid": invalid,
            "duplicates": duplicates,
            "account_sync": account_sync,
        }
