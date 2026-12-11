"""Real Excel reports. Strings are always literal cells, including formula prefixes."""

from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any
from unicodedata import east_asian_width

from fastapi import FastAPI
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def table_excel_report(
    title: str, columns: Sequence[str], rows: Iterable[Sequence[Any]], filename: str
) -> Response:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = title
    ws.append(list(columns))
    for row in rows:
        ws.append(list(row))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    alignment = Alignment(vertical="top", wrap_text=True)
    for index, column in enumerate(ws.columns, 1):
        width = 0
        for cell in column:
            if isinstance(cell.value, str):
                cell.data_type = "s"
            for line in str(cell.value if cell.value is not None else "").splitlines():
                width = max(width, sum(2 if east_asian_width(char) in "WF" else 1 for char in line))
            cell.alignment = alignment
        header = column[0]
        header.font = Font(bold=True, color="FFFFFF")
        header.fill = PatternFill("solid", fgColor="376452")
        ws.column_dimensions[get_column_letter(index)].width = min(60, max(12, width + 4))
    return workbook_response(wb, filename)


def excel_report(data: dict[str, Any], filename: str) -> Response:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "分析与证据"
    ws.append(["字段路径", "值"])

    def emit(key: str, value: Any) -> None:
        if isinstance(value, dict):
            if not value:
                emit(key, "{}")
            for k, v in value.items():
                emit(f"{key}.{k}" if key else str(k), v)
        elif isinstance(value, list):
            if not value:
                emit(key, "[]")
            for i, v in enumerate(value):
                emit(f"{key}[{i}]", v)
        else:
            ws.append([key, value])
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, str):
                    cell.data_type = "s"

    emit("generated_at", datetime.now(UTC).isoformat())
    for key, value in data.items():
        emit(key, value)
    ws.freeze_panes = "B2"
    ws.column_dimensions["A"].width = 65
    ws.column_dimensions["B"].width = 90
    return workbook_response(wb, filename)


def workbook_response(wb: Workbook, filename: str) -> Response:
    output = BytesIO()
    wb.save(output)
    return Response(
        output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}.xlsx"',
            "Cache-Control": "no-store",
        },
    )


# Original uploads never inherit report export or uploader privileges.
def register_original_downloads(
    app: FastAPI, path: Path, current: Callable[..., Any]
) -> None:
    import json

    from fastapi import HTTPException, Request
    from openpyxl import load_workbook

    from aqp.authorization import allowed, student_allowed
    from aqp.store import audit, connection

    @app.get("/api/imports/{batch_id}/download")
    def download(batch_id: int, request: Request) -> Response:
        with connection(path) as db:
            actor, _ = current(db, request)
            batch = db.execute(
                "SELECT * FROM import_batches WHERE id=?", (batch_id,)
            ).fetchone()
            if batch is None:
                raise HTTPException(404, "原始文件不存在")

            def deny() -> None:
                audit(db, actor["id"], "import.download", "restricted", "denied")
                db.commit()
                raise HTTPException(403, "原始文件涉及的全体范围或身份权限不足")

            rows = db.execute(
                "SELECT * FROM import_rows WHERE batch_id=?", (batch_id,)
            ).fetchall()
            if not rows:
                deny()
            known = {(r["sheet"], r["row_number"]) for r in rows}
            original = bytes(batch["original_file"])
            wb = load_workbook(BytesIO(original), read_only=False, data_only=False)
            try:
                if wb.defined_names:
                    deny()
                for ws in wb:
                    if getattr(ws, "_charts", []) or getattr(ws, "_images", []):
                        deny()
                    for row in ws.iter_rows():
                        for cell in row:
                            if cell.comment is not None or cell.hyperlink is not None:
                                deny()
                known_sheets = {r["sheet"] for r in rows}
                for ws in wb:
                    if ws.title not in known_sheets and any(
                        v is not None
                        for values in ws.iter_rows(values_only=True)
                        for v in values
                    ):
                        deny()
                    for number, values in enumerate(
                        ws.iter_rows(min_row=3, values_only=True), 3
                    ):
                        if (
                            any(v is not None for v in values)
                            and (ws.title, number) not in known
                        ):
                            deny()
            finally:
                wb.close()
            for row in rows:
                p = json.loads(row["normalized_json"])
                raw = json.loads(row["raw_json"] or "{}")
                scopes = [(p.get("所属学院", ""), p.get("专业", ""))]
                raw_scope = (
                    str(raw.get("所属学院", "")).strip(),
                    str(raw.get("专业", "")).strip(),
                )
                if raw_scope != scopes[0]:
                    scopes.append(raw_scope)
                student = db.execute(
                    "SELECT * FROM students WHERE id=? OR student_number=?",
                    (row["student_id"], p.get("学号", "")),
                ).fetchone()
                if not student_allowed(
                    db, actor["id"], student["id"] if student else None
                ):
                    deny()
                if student:
                    scopes.append((student["college"], student["major"]))
                raw_number = str(raw.get("学号", "")).strip()
                if raw_number and raw_number != str(p.get("学号", "")).strip():
                    orig_student = db.execute(
                        "SELECT * FROM students WHERE student_number=?", (raw_number,)
                    ).fetchone()
                    if not student_allowed(
                        db, actor["id"], orig_student["id"] if orig_student else None
                    ):
                        deny()
                    if orig_student:
                        scopes.append((orig_student["college"], orig_student["major"]))
                for college, major in scopes:
                    if (
                        not college
                        or not major
                        or not all(
                            allowed(
                                db, actor["id"], batch["category"], op, college, major
                            )
                            for op in ("download", "identity")
                        )
                    ):
                        deny()
            audit(db, actor["id"], "import.download", str(batch_id))
            return Response(
                original,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={
                    "Content-Disposition": f'attachment; filename="import-{batch_id}.xlsx"',
                    "Cache-Control": "no-store",
                },
            )
