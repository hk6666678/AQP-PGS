import asyncio
import hashlib
import json
import sqlite3
import time
import uuid
from collections import Counter
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any
from zipfile import ZipFile

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from openpyxl import Workbook, load_workbook

from aqp.account_sync import sync_person_accounts
from aqp.authorization import (
    allowed,
    compatible_scope,
    grants_for,
    school_operation_allowed,
    student_allowed,
)
from aqp.exports import table_excel_report
from aqp.import_headers import STUDENT_COLUMNS, map_headers
from aqp.store import audit, connection

BASIC_REQUIRED = ["学号", "姓名", "所属学院", "专业", "培养层次", "入学年份"]
PROGRESS_FIELDS = [
    "盲审送审批次",
    "盲审论文应交日期",
    "盲审论文实际提交日期",
    "盲审论文提交状态",
    "预计毕业日期",
    "实际毕业日期",
    "毕业去向",
    "成果核对起始学期",
    "成果核对截止学期",
]
BASIC_OPTIONAL = [
    "前置院校",
    "入学日期",
    "学制",
    "入学方式",
    "学习形式",
    "学位类型",
    "学籍状态",
    "导师标识",
    "导师姓名",
    "研究方向",
    "学籍异动类型",
    "学籍异动时间",
    *PROGRESS_FIELDS,
]
SAFE_FIELDS = {
    "所属学院",
    "专业",
    "培养层次",
    "入学年份",
    "学制",
    "入学方式",
    "学习形式",
    "学位类型",
    "学籍状态",
    "研究方向",
    "学籍异动类型",
}


def scope(
    db: sqlite3.Connection,
    actor: int,
    op: str,
    payload: dict[str, object],
    student_id: int | None = None,
) -> bool:
    if student_id is None:
        student = db.execute(
            "SELECT id FROM students WHERE student_number=?", (payload.get("学号", ""),)
        ).fetchone()
        student_id = student["id"] if student else None
    if not student_allowed(db, actor, student_id):
        return False
    if op == "maintain" and (not payload.get("所属学院") or not payload.get("专业")):
        return compatible_scope(db, actor, "basic", payload)
    return allowed(
        db,
        actor,
        "basic",
        op,
        str(payload.get("所属学院", "")),
        str(payload.get("专业", "")),
    )


def masked(
    db: sqlite3.Connection,
    actor: int,
    payload: dict[str, object],
    student_id: int | None = None,
) -> dict[str, object]:
    return (
        payload
        if scope(db, actor, "identity", payload, student_id)
        else {k: v for k, v in payload.items() if k in SAFE_FIELDS}
    )


def classify_basic(
    db: sqlite3.Connection, payload: dict[str, object]
) -> tuple[str, str]:
    if any(not str(payload.get(k, "")).strip() for k in BASIC_REQUIRED):
        return "invalid", "必要字段为空"
    if not isinstance(payload["学号"], str):
        return "invalid", "学号必须为文本，避免丢失前导零"
    try:
        year = int(str(payload["入学年份"]))
        if not 1900 <= year <= 2100:
            raise ValueError
    except ValueError:
        return "invalid", "入学年份须为1900～2100的整数"
    existing = db.execute(
        "SELECT * FROM students WHERE student_number=?", (payload["学号"],)
    ).fetchone()
    if existing:
        return (
            ("duplicate", "")
            if json.loads(existing["payload"]) == payload
            else ("conflict", "身份或内容变化，需人工确认")
        )
    return "ready", ""


def register_students(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    def require_any(db: sqlite3.Connection, actor: int, operation: str) -> None:
        if not school_operation_allowed(db, actor, operation) and not any(
            g["category"] == "basic" and g["operation"] == operation
            for g in grants_for(db, actor)
        ):
            raise HTTPException(403, "没有基础信息操作权限")

    def batch_view(
        db: sqlite3.Connection, actor: int, batch_id: int
    ) -> dict[str, object]:
        batch = db.execute(
            "SELECT * FROM import_batches WHERE id=?", (batch_id,)
        ).fetchone()
        if not batch or batch["category"] != "basic" or batch["uploaded_by"] != actor:
            raise HTTPException(404, "批次不存在或无权查看")
        rows = []
        for record in db.execute(
            "SELECT * FROM import_rows WHERE batch_id=? ORDER BY row_number",
            (batch_id,),
        ):
            payload = json.loads(record["normalized_json"])
            if not scope(db, actor, "maintain", payload):
                raise HTTPException(403, "批次中存在当前无权维护的范围")
            rows.append(
                {
                    "id": record["id"],
                    "row_number": record["row_number"],
                    "sheet": record["sheet"],
                    "state": record["state"],
                    "error": record["error"],
                    "data": masked(db, actor, payload),
                    "student_id": record["student_id"],
                }
            )
        return {
            "id": batch_id,
            "source_department": batch["source_department"],
            "filename": batch["filename"]
            if all(
                scope(db, actor, "identity", json.loads(r["normalized_json"]))
                for r in db.execute(
                    "SELECT normalized_json FROM import_rows WHERE batch_id=?",
                    (batch_id,),
                )
            )
            else "名称已脱敏",
            "created_at": batch["created_at"],
            "confirmed": bool(batch["confirmed"]),
            "total": len(rows),
            "counts": dict(Counter(str(r["state"]) for r in rows)),
            "rows": rows,
        }

    @app.get("/api/templates/basic")
    def template(request: Request, sample: bool = False) -> Response:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_any(db, actor["id"], "maintain")
        wb = Workbook()
        ws = wb.active
        assert ws is not None
        ws.append(["AQP-PGS", "basic", "1"])
        ws.append(BASIC_REQUIRED + BASIC_OPTIONAL)
        if sample:
            ws.append(["SYN0001", "合成学生甲", "合成学院", "合成专业", "硕士", "2025"])
            ws.append(["SYN0002", "", "合成学院", "合成专业", "硕士", "2025"])
        ws.column_dimensions["A"].width = 22
        for row in range(3, 1003):
            ws.cell(row, 1).number_format = "@"
        stream = BytesIO()
        wb.save(stream)
        return Response(
            stream.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="basic-v1.xlsx"'},
        )

    @app.post("/api/imports/basic/preview")
    async def preview(
        request: Request,
        source_department: Annotated[str, Form()],
        file: Annotated[UploadFile, File()],
    ) -> dict[str, object]:
        content = await file.read(8 * 1024 * 1024 + 1)
        if len(content) > 8 * 1024 * 1024:
            raise HTTPException(413, "文件超过8MB")

        def _process() -> dict[str, object]:
            with connection(path) as db:
                actor, _ = current(db, request)
                require_any(db, actor["id"], "maintain")
                if (
                    not source_department.strip()
                    or len(source_department) > 100
                    or not (file.filename or "").lower().endswith(".xlsx")
                ):
                    raise HTTPException(422, "请填写来源部门并上传标准xlsx")
                try:
                    with ZipFile(BytesIO(content)) as archive:
                        infos = archive.infolist()
                        if (
                            len(infos) > 2000
                            or sum(info.file_size for info in infos) > 40 * 1024 * 1024
                        ):
                            raise ValueError("解压大小超限")
                    wb = load_workbook(BytesIO(content), read_only=True, data_only=False)
                    ws = wb.active
                    assert ws is not None
                    if (ws.max_column or 0) > 100:
                        wb.close()
                        raise ValueError("列数超限")
                    cells = ws.iter_rows(max_row=20005, values_only=True)
                    marker = next(cells)
                    headers, column_mapping = map_headers(next(cells), STUDENT_COLUMNS)
                    if list(marker[:3]) != ["AQP-PGS", "basic", "1"]:
                        raise ValueError("模板类型或版本不符")
                    if any(k not in headers for k in BASIC_REQUIRED) or len(
                        set(headers)
                    ) != len(headers):
                        raise ValueError("必要列缺失或重复")
                    parsed: list[
                        tuple[int, dict[str, str], dict[str, object], str, str]
                    ] = []
                    physical_rows = 0
                    for number, values in enumerate(cells, 3):
                        physical_rows += 1
                        if physical_rows > 20000:
                            raise ValueError("物理行数超过限制")
                        if not any(v is not None for v in values):
                            continue
                        if len(parsed) >= 10000:
                            raise ValueError("超过10000行")
                        raw = {
                            str(k): str(v) if v is not None else ""
                            for k, v in zip(headers, values)
                            if k
                        }
                        payload: dict[str, object] = {
                            k: raw.get(k, "").strip()
                            for k in BASIC_REQUIRED + BASIC_OPTIONAL
                            if k not in PROGRESS_FIELDS or k in raw
                        }
                        if any(k not in raw for k in PROGRESS_FIELDS):
                            previous = db.execute(
                                "SELECT payload FROM students WHERE student_number=? AND active=1",
                                (payload["学号"],),
                            ).fetchone()
                            if previous:
                                current_payload = json.loads(previous["payload"])
                                for field in PROGRESS_FIELDS:
                                    if field not in raw and field in current_payload:
                                        payload[field] = current_payload[field]
                        if not scope(db, actor["id"], "maintain", payload):
                            raise HTTPException(403, "文件包含无维护权限的学院或专业")
                        state, error = classify_basic(db, payload)
                        if not isinstance(values[headers.index("学号")], str):
                            state, error = "invalid", "学号必须为文本"
                        parsed.append((number, raw, payload, state, error))
                    sheet_title = ws.title
                    wb.close()
                except HTTPException:
                    raise
                except Exception as exc:
                    raise HTTPException(
                        422, "无法解析标准模板，请检查版本、必要列或文件内容"
                    ) from exc
                cursor = db.execute(
                    "INSERT INTO import_batches(category,template_version,source_department,filename,file_hash,original_file,uploaded_by,created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (
                        "basic",
                        "1",
                        source_department.strip(),
                        Path(file.filename or "upload.xlsx").name,
                        hashlib.sha256(content).hexdigest(),
                        content,
                        actor["id"],
                        int(time.time()),
                    ),
                )
                batch_id = cursor.lastrowid
                assert batch_id is not None
                seen: dict[str, dict[str, object]] = {}
                for number, raw, payload, state, error in parsed:
                    key = str(payload["学号"])
                    if state == "ready" and key in seen:
                        state, error = (
                            ("duplicate", "")
                            if seen[key] == payload
                            else ("conflict", "同一文件中同号内容冲突")
                        )
                        if state == "conflict":
                            db.execute(
                                "UPDATE import_rows SET state='conflict',error=? WHERE batch_id=? AND json_extract(normalized_json,'$.学号')=?",
                                (error, batch_id, key),
                            )
                    seen[key] = payload
                    db.execute(
                        "INSERT INTO import_rows(batch_id,sheet,row_number,raw_json,normalized_json,state,error) VALUES (?,?,?,?,?,?,?)",
                        (
                            batch_id,
                            sheet_title,
                            number,
                            json.dumps(raw, ensure_ascii=False),
                            json.dumps(payload, ensure_ascii=False),
                            state,
                            error,
                        ),
                    )
                audit(db, actor["id"], "import.preview", str(batch_id))
                return {**batch_view(db, actor["id"], batch_id), "column_mapping": column_mapping}

        return await asyncio.to_thread(_process)

    @app.get("/api/imports/{batch_id}")
    def get_batch(batch_id: int, request: Request) -> dict[str, object]:
        with connection(path) as db:
            actor, _ = current(db, request)
            return batch_view(db, actor["id"], batch_id)

    @app.post("/api/imports/{batch_id}/confirm")
    def confirm(batch_id: int, request: Request) -> dict[str, object]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            batch_view(db, actor["id"], batch_id)
            for row in db.execute(
                "SELECT * FROM import_rows WHERE batch_id=? AND state='ready'",
                (batch_id,),
            ).fetchall():
                payload = json.loads(row["normalized_json"])
                state, error = classify_basic(db, payload)
                if state == "ready":
                    cursor = db.execute(
                        "INSERT INTO students(research_id,student_number,name,college,major,level,entry_year,payload) VALUES (?,?,?,?,?,?,?,?)",
                        (
                            "R-" + uuid.uuid4().hex,
                            payload["学号"],
                            payload["姓名"],
                            payload["所属学院"],
                            payload["专业"],
                            payload["培养层次"],
                            int(payload["入学年份"]),
                            row["normalized_json"],
                        ),
                    )
                    student_id = cursor.lastrowid
                    db.execute(
                        "INSERT INTO student_revisions(student_id,version,payload,source_row_id,created_at,actor_id) VALUES (?,?,?,?,?,?)",
                        (
                            student_id,
                            1,
                            row["normalized_json"],
                            row["id"],
                            int(time.time()),
                            actor["id"],
                        ),
                    )
                    db.execute(
                        "UPDATE import_rows SET state='imported',student_id=? WHERE id=?",
                        (student_id, row["id"]),
                    )
                else:
                    db.execute(
                        "UPDATE import_rows SET state=?,error=? WHERE id=?",
                        (state, error, row["id"]),
                    )
            from aqp.milestones import reconcile_milestones

            reconcile_milestones(db, actor["id"])
            from aqp.courses import reconcile_courses

            reconcile_courses(db, actor["id"])
            account_sync = sync_person_accounts(db, actor["id"])
            db.execute("UPDATE import_batches SET confirmed=1 WHERE id=?", (batch_id,))
            audit(db, actor["id"], "import.confirm", str(batch_id))
            return {**batch_view(db, actor["id"], batch_id), "account_sync": account_sync}

    def student_view(
        db: sqlite3.Connection, actor: int, row: sqlite3.Row
    ) -> dict[str, object]:
        payload = json.loads(row["payload"])
        if not scope(db, actor, "view", payload, row["id"]):
            raise HTTPException(404, "档案不存在或无权查看")
        result: dict[str, object] = {
            "id": row["id"],
            "research_id": row["research_id"],
            "version": row["version"],
            "data": masked(db, actor, payload, row["id"]),
        }
        if scope(db, actor, "identity", payload, row["id"]):
            result.update(student_number=row["student_number"], name=row["name"])
        return result

    @app.get("/api/students")
    def students(
        request: Request,
        major: str = "",
        level: str = "",
        entry_year: int | None = None,
        offset: int = 0,
        limit: int = 50,
        include_filters: bool = False,
        q: str = "",
        college: str = "",
        mobility_only: bool = False,
    ) -> dict[str, object]:
        if offset < 0 or not 1 <= limit <= 200:
            raise HTTPException(422, "分页范围无效")
        with connection(path) as db:
            actor, _ = current(db, request)
            return select_students(db, actor["id"], major, college, level, entry_year, q,
                                   offset, limit, include_filters, mobility_only=mobility_only)

    def select_students(
        db: sqlite3.Connection, actor: int, major: str, college: str, level: str,
        entry_year: int | None, q: str, offset: int = 0, limit: int | None = None,
        include_filters: bool = False, exporting: bool = False, mobility_only: bool = False,
    ) -> dict[str, Any]:
        require_any(db, actor, "view")
        if exporting:
            require_any(db, actor, "export")
        items = []
        total = 0
        majors: set[str] = set()
        years: set[int] = set()
        levels: set[str] = set()
        keyword = q.strip().casefold()
        clauses = ["active=1"]
        params: list[object] = []
        # include_filters 时筛选值要取自全部可见行，不能下推过滤条件。
        if not include_filters:
            for column, value in (
                ("major", major),
                ("college", college),
                ("level", level),
                ("entry_year", entry_year),
            ):
                if value is not None and value != "":
                    clauses.append(f"{column}=?")
                    params.append(value)
        window_stop = None if limit is None else offset + limit
        for row in db.execute(
            f"SELECT * FROM students WHERE {' AND '.join(clauses)} ORDER BY id", params
        ):
            payload = json.loads(row["payload"])
            matches = not (
                (major and row["major"] != major)
                or (college and row["college"] != college)
                or (level and row["level"] != level)
                or (entry_year is not None and row["entry_year"] != entry_year)
            )
            if not matches and not include_filters:
                continue
            if not scope(db, actor, "view", payload, row["id"]):
                continue
            if include_filters:
                majors.add(row["major"])
                years.add(row["entry_year"])
                levels.add(row["level"])
            if not matches:
                continue
            if exporting and not scope(db, actor, "export", payload, row["id"]):
                continue
            if mobility_only and not payload.get("学籍异动类型"):
                continue
            if keyword:
                visible_names = [row["research_id"]]
                if scope(db, actor, "identity", payload, row["id"]):
                    visible_names = [row["name"], row["research_id"], row["student_number"]]
                if not any(keyword in str(value).casefold() for value in visible_names):
                    continue
            if offset <= total and (window_stop is None or total < window_stop):
                items.append(student_view(db, actor, row))
            total += 1
        audit(db, actor, "student.export" if exporting else "student.list", "students")
        result: dict[str, object] = {
            "total": total,
            "items": items,
        }
        if include_filters:
            result["filters"] = {
                "majors": sorted(majors),
                "entry_years": sorted(years, reverse=True),
                "levels": sorted(levels),
            }
        return result

    @app.get("/api/students/export.xlsx")
    def export_students(
        request: Request, major: str = "", college: str = "", level: str = "",
        entry_year: int | None = None, q: str = "", mobility_only: bool = False,
    ) -> Response:
        with connection(path) as db:
            actor, _ = current(db, request)
            items = select_students(db, actor["id"], major, college, level, entry_year, q,
                                    exporting=True, mobility_only=mobility_only)["items"]
        fields = [*BASIC_REQUIRED, *BASIC_OPTIONAL]
        return table_excel_report(
            "学生档案", ["研究编号", *fields],
            ([item["research_id"], *(item["data"].get(field) for field in fields)] for item in items),
            "students",
        )

    @app.get("/api/students/{student_id}")
    def student(student_id: int, request: Request) -> dict[str, object]:
        with connection(path) as db:
            actor, _ = current(db, request)
            row = db.execute(
                "SELECT * FROM students WHERE id=? AND active=1", (student_id,)
            ).fetchone()
            if not row:
                raise HTTPException(404, "档案不存在或无权查看")
            result = student_view(db, actor["id"], row)
            visible = masked(db, actor["id"], json.loads(row["payload"]), row["id"])
            tracked = [
                field for field in BASIC_REQUIRED + [
                    "前置院校", "入学日期", "学制", "入学方式", "学习形式",
                    "学位类型", "学籍状态", "研究方向",
                ]
                if "name" in result or field in SAFE_FIELDS
            ]
            result["completeness"] = {
                "checked": len(tracked),
                "missing": [field for field in tracked if not str(visible.get(field) or "").strip()],
            }
            history = []
            for revision in db.execute(
                "SELECT r.*,i.batch_id,i.row_number,i.sheet,i.raw_json FROM student_revisions r JOIN import_rows i ON i.id=r.source_row_id WHERE r.student_id=?",
                (student_id,),
            ):
                history.append(
                    {
                        "version": revision["version"],
                        "batch_id": revision["batch_id"],
                        "row_number": revision["row_number"],
                        "sheet": revision["sheet"],
                        "original_row": masked(
                            db, actor["id"], json.loads(revision["raw_json"])
                        ),
                        "created_at": revision["created_at"],
                        "data": masked(
                            db, actor["id"], json.loads(revision["payload"])
                        ),
                    }
                )
            result["history"] = history
            from aqp.milestones import milestone_details

            result["milestones"] = milestone_details(db, actor["id"], student_id)
            audit(db, actor["id"], "student.detail", str(student_id))
            return result
