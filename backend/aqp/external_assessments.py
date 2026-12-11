"""Independent blind-review and defense records; no candidate-label coupling."""

import io
import json
import math
import re
import sqlite3
import statistics
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import Response
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, Field

from aqp.authorization import allowed, student_allowed
from aqp.import_headers import map_headers
from aqp.milestones import scope as milestone_scope
from aqp.store import audit, connection

REVIEW_TOPICS = {
    "创新性表述": ("创新", "新颖", "原创"),
    "主要问题": ("不足", "欠缺", "缺少", "不充分", "存在问题"),
    "修改建议": ("建议", "应补充", "可补充", "需完善", "可改进"),
}
QUOTE_LIMIT = 200


def score_buckets(scores: list[float], limit: float | None) -> list[dict[str, Any]]:
    if limit is None or limit <= 0:
        return []
    width = max(10, math.ceil(limit / 100))
    buckets: list[dict[str, Any]] = []
    for low in range(0, math.ceil(limit), width):
        high = min(low + width, limit)
        buckets.append({"low": low, "high": high, "includes_high": high == limit, "count": 0})
    for score in scores:
        if 0 <= score <= limit:
            buckets[min(int(score // width), len(buckets) - 1)]["count"] += 1
    return buckets


class AssessmentInput(BaseModel):
    category: Literal["blind_reviews", "defenses"]
    paper_version_id: int
    batch: str = Field(min_length=1, max_length=100)
    anonymous_code: str = Field(min_length=1, max_length=100)
    template_version: str = Field(default="simulation-v1", min_length=1, max_length=100)
    scores: dict[str, float]
    comment: str = Field(max_length=10000)
    source: str = Field(min_length=1, max_length=1000)


class TemplateInput(BaseModel):
    version: str = Field(min_length=1, max_length=100)
    category: Literal["blind_reviews", "defenses"]
    college: str = Field(min_length=1, max_length=100)
    major: str = Field(min_length=1, max_length=100)
    items: dict[str, float]
    simulation: bool = True


class TemplateActivation(BaseModel):
    confirmed_by: str = Field(min_length=1, max_length=100)
    basis: str = Field(min_length=1, max_length=1000)


def register_external_assessments(
    app: FastAPI, path: Path, current: Callable[..., Any]
) -> Callable[..., dict[str, Any]]:
    def template(db: sqlite3.Connection, version: str) -> dict[str, Any]:
        row = db.execute(
            "SELECT * FROM external_assessment_templates WHERE version=?", (version,)
        ).fetchone()
        return {
            "version": row["version"],
            "simulation": bool(row["simulation"]),
            "items": json.loads(row["items"]),
        }

    def permitted(db: sqlite3.Connection, actor: int, row: Any, operation: str) -> bool:
        paper = db.execute(
            "SELECT covered_student_ids FROM paper_versions WHERE id=?",
            (row["paper_version_id"],),
        ).fetchone()
        if not paper:
            return False
        ids = json.loads(paper["covered_student_ids"])
        if not ids:
            return False
        for student_id in ids:
            student = db.execute(
                "SELECT college,major FROM students WHERE id=? AND active=1",
                (student_id,),
            ).fetchone()
            if (
                not student
                or not student_allowed(db, actor, student_id)
                or not allowed(
                    db,
                    actor,
                    row["category"],
                    operation,
                    student["college"],
                    student["major"],
                )
            ):
                return False
        return True

    @app.get("/api/external-assessments/template")
    def workbook_template(request: Request) -> Response:
        with connection(path) as db:
            actor, _ = current(db, request)
            book = Workbook()
            sheet = book.active
            assert sheet is not None
            sheet.title = "考核记录"
            sheet.append(list(AssessmentInput.model_fields))
            instructions = book.create_sheet("说明")
            instructions.append(
                ["模拟评分模板 simulation-v1；quality范围0至100；不代表正式业务标准"]
            )
            instructions.append(
                [
                    "category填写blind_reviews或defenses；paper_version_id填写已上传论文版本ID"
                ]
            )
            instructions.append(
                [
                    'scores填写JSON，例如 {"quality":85}；batch、anonymous_code、source必填'
                ]
            )
            output = io.BytesIO()
            book.save(output)
            audit(db, actor["id"], "external_assessment.template", "simulation-v1")
            return Response(
                output.getvalue(),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={
                    "Content-Disposition": 'attachment; filename="assessment-simulation-v1.xlsx"'
                },
            )

    @app.get("/api/external-assessments")
    def listing(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            items = []
            for row in db.execute(
                "SELECT e.*,p.student_id,s.college,s.major,s.student_number,s.name FROM external_assessments e JOIN paper_versions p ON p.id=e.paper_version_id JOIN students s ON s.id=p.student_id WHERE s.active=1 ORDER BY e.id DESC"
            ):
                if not permitted(db, actor["id"], row, "view"):
                    continue
                item = {
                    k: row[k]
                    for k in (
                        "id",
                        "category",
                        "paper_version_id",
                        "batch",
                        "anonymous_code",
                        "template_version",
                    )
                }
                item["scores"] = json.loads(row["scores"])
                if permitted(db, actor["id"], row, "download"):
                    item["comment"] = row["comment"]
                    item["source"] = row["source"]
                if permitted(db, actor["id"], row, "identity"):
                    item.update(student_no=row["student_number"], name=row["name"])
                items.append(item)
            audit(db, actor["id"], "external_assessment.list", "external_assessments")
            return {
                "items": items,
                "count": len(items),
                "template": template(db, "simulation-v1"),
            }

    @app.get("/api/external-assessments/distribution")
    def distribution(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            groups: dict[tuple[str, str, str], list[float]] = defaultdict(list)
            limits = {
                row["version"]: json.loads(row["items"])
                for row in db.execute("SELECT version,items FROM external_assessment_templates")
            }
            for row in db.execute("SELECT category,template_version,paper_version_id,scores FROM external_assessments"):
                if not permitted(db, actor["id"], row, "view"):
                    continue
                for item, score in json.loads(row["scores"]).items():
                    groups[row["category"], row["template_version"], item].append(score)
            items = []
            for (category, version, item), scores in sorted(groups.items()):
                limit = limits.get(version, {}).get(item)
                items.append({
                    "category": category, "template_version": version, "item": item,
                    "limit": limit, "count": len(scores), "mean": statistics.mean(scores),
                    "median": statistics.median(scores), "minimum": min(scores), "maximum": max(scores),
                    "std": statistics.pstdev(scores), "buckets": score_buckets(scores, limit),
                })
            audit(db, actor["id"], "external_assessment.distribution", "external_assessments")
            return {"items": items, "basis": "标准差采用总体标准差。统计仅描述授权记录，不代表正式评价。"}

    def keyword_data(db: sqlite3.Connection, actor: int, terms: str, classify: bool, paper_version_id: int | None = None, quotes: bool = False,
                     source: Literal["blind_reviews", "defenses", "topic", "midterm"] = "blind_reviews") -> dict[str, Any]:
        words = list(
            dict.fromkeys(
                word.strip().casefold() for word in terms.split(",") if word.strip()
            )
        )
        if not 1 <= len(words) <= 30 or any(len(word) > 50 for word in words):
            raise HTTPException(422, "请输入 1～30 个关键词，每词最长 50 字")
        counts = dict.fromkeys(words, 0)
        categories: dict[str, list[dict[str, Any]]] = {topic: [] for topic in REVIEW_TOPICS}
        matched_quotes: list[dict[str, Any]] = []
        truncated = False
        scanned = skipped = 0
        milestone = source in {"topic", "midterm"}
        if milestone and paper_version_id is not None:
            raise HTTPException(422, "选题和中期评语不能按论文版本筛选")
        rows = (
            db.execute("SELECT id,payload FROM milestone_records WHERE category=? AND active=1 ORDER BY id", (source,))
            if milestone else db.execute(
                "SELECT * FROM external_assessments WHERE category=? AND (? IS NULL OR paper_version_id=?) ORDER BY id",
                (source, paper_version_id, paper_version_id),
            )
        )
        for row in rows:
            if milestone:
                payload = json.loads(row["payload"])
                if not milestone_scope(db, actor, "view", payload, source):
                    continue
                if not milestone_scope(db, actor, "identity", payload, source):
                    skipped += 1
                    continue
                original_comment = str(payload.get("评语") or "")
                reference = {"record_id": row["id"], "category": source, "paper_version_id": None}
            else:
                if not permitted(db, actor, row, "view"):
                    continue
                if not permitted(db, actor, row, "download"):
                    skipped += 1
                    continue
                original_comment = row["comment"]
                reference = {"review_id": row["id"], "paper_version_id": row["paper_version_id"]}
            scanned += 1
            comment = original_comment.casefold()
            for word in words:
                counts[word] += comment.count(word)
            if not (classify or quotes):
                continue
            sentences = [
                sentence.strip()
                for sentence in re.split(r"(?<=[。！？；])|\r?\n", original_comment)
                if sentence.strip()
            ]
            if quotes:
                # Each review contributes at most its first matching sentence per
                # word, so the list stays bounded by reviews x words.
                for word in words:
                    sentence = next((text for text in sentences if word in text.casefold()), None)
                    if sentence is None:
                        continue
                    if len(matched_quotes) >= QUOTE_LIMIT:
                        truncated = True
                        break
                    matched_quotes.append({
                        "word": word, **reference, "quote": sentence[:500],
                    })
            if classify:
                for sentence in sentences:
                    for topic, markers in REVIEW_TOPICS.items():
                        if len(categories[topic]) < 20 and any(marker in sentence for marker in markers):
                            categories[topic].append({
                                "review_id": row["id"], "quote": sentence[:500],
                                **({"record_id": row["id"]} if milestone else {}),
                            })
        audit(db, actor, "external_assessment.keywords", source)
        return {"counts": counts, "scanned": scanned, "skipped": skipped,
                **({"categories": categories} if classify else {}),
                **({"quotes": matched_quotes, "quotes_truncated": truncated} if quotes else {})}

    @app.get("/api/external-assessments/keywords")
    def keywords(request: Request, terms: str, classify: bool = False, paper_version_id: int | None = None, quotes: bool = False,
                 source: Literal["blind_reviews", "defenses", "topic", "midterm"] = "blind_reviews") -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            return keyword_data(db, actor["id"], terms, classify, paper_version_id, quotes, source)

    @app.post("/api/external-assessments")
    def create(body: AssessmentInput, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            return persist(db, actor, body)

    def persist(
        db: sqlite3.Connection, actor: Any, body: AssessmentInput
    ) -> dict[str, Any]:
        paper = db.execute(
            "SELECT p.id AS paper_version_id,p.student_id,p.covered_student_ids,s.college,s.major FROM paper_versions p JOIN students s ON s.id=p.student_id WHERE p.id=? AND s.active=1",
            (body.paper_version_id,),
        ).fetchone()
        if not paper or not permitted(
            db, actor["id"], {**dict(paper), "category": body.category}, "maintain"
        ):
            raise HTTPException(403, "无维护权限或学生未绑定")
        configuration = db.execute(
            "SELECT * FROM external_assessment_templates WHERE version=?",
            (body.template_version,),
        ).fetchone()
        if not configuration or configuration["state"] != "active":
            raise HTTPException(422, "评分模板未启用")
        if configuration["category"] is not None:
            covered_ids = json.loads(paper["covered_student_ids"] or "[]") or [paper["student_id"]]
            covered_rows = [
                db.execute("SELECT college,major FROM students WHERE id=? AND active=1", (sid,)).fetchone()
                for sid in covered_ids
            ]
            if (
                configuration["category"] != body.category
                or any(
                    st is None
                    or configuration["college"] != st["college"]
                    or configuration["major"] != st["major"]
                    for st in covered_rows
                )
            ):
                raise HTTPException(422, "评分模板范围不匹配")
        limits = json.loads(configuration["items"])
        if set(body.scores) != set(limits) or any(
            not 0 <= score <= limits[key] for key, score in body.scores.items()
        ):
            raise HTTPException(422, "分项成绩与模板或评分范围不匹配")
        previous = db.execute(
            "SELECT * FROM external_assessments WHERE category=? AND paper_version_id=? AND batch=? AND anonymous_code=?",
            (body.category, body.paper_version_id, body.batch, body.anonymous_code),
        ).fetchone()
        if previous:
            if (
                all(
                    previous[k] == v
                    for k, v in body.model_dump(exclude={"scores"}).items()
                )
                and json.loads(previous["scores"]) == body.scores
            ):
                return {"id": previous["id"], "duplicate": True}
            raise HTTPException(409, "业务键已存在且内容不同，需业务确认更正")
        values = body.model_dump()
        values["scores"] = json.dumps(body.scores)
        cur = db.execute(
            "INSERT INTO external_assessments(category,paper_version_id,batch,anonymous_code,template_version,scores,comment,source,recorded_by) VALUES (?,?,?,?,?,?,?,?,?)",
            (*values.values(), actor["id"]),
        )
        audit(db, actor["id"], "external_assessment.create", str(cur.lastrowid))
        return {"id": cur.lastrowid, "duplicate": False}

    def owned_batch(db: sqlite3.Connection, request: Request, batch_id: str) -> Any:
        actor, _ = current(db, request)
        row = db.execute(
            "SELECT * FROM assessment_import_batches WHERE id=? AND actor_id=?",
            (batch_id, actor["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(404, "批次不存在")
        return actor, row

    @app.post("/api/external-assessments/import/preview")
    def preview(request: Request, file: UploadFile) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
        data = file.file.read(10 * 1024 * 1024 + 1)
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(413, "文件超过10MB")
        try:
            from zipfile import ZipFile

            with ZipFile(io.BytesIO(data)) as archive:
                infos = archive.infolist()
                if len(infos) > 2000 or sum(i.file_size for i in infos) > 40 * 1024 * 1024:
                    raise ValueError("解压大小超限")
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
            sheet = (
                book["考核记录"] if "考核记录" in book.sheetnames else book.active
            )
            assert sheet is not None
            if (sheet.max_column or 0) > 32:
                book.close()
                raise ValueError("列数超限")
            values: list[tuple[Any, ...]] = []
            text_chars = 0
            for row in sheet.iter_rows(max_row=20002, values_only=True):
                if len(row) > 32:
                    book.close()
                    raise ValueError("列数超限")
                values.append(row)
                if len(values) > 20000:
                    book.close()
                    raise HTTPException(422, "数据行数超过20000")
                for cell in row:
                    if cell is not None:
                        text_chars += len(str(cell))
                if text_chars > 20 * 1024 * 1024:
                    book.close()
                    raise ValueError("文本体积超限")
            book.close()
            headers, column_mapping = map_headers(values[0] if values else (), {
                "考核类别": "category", "论文版本编号": "paper_version_id", "批次": "batch",
                "匿名编号": "anonymous_code", "评分模板版本": "template_version",
                "分项成绩": "scores", "评语": "comment", "来源": "source",
            })
            if list(headers) != list(AssessmentInput.model_fields):
                raise ValueError("表头不匹配，请下载标准模板")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(422, "无法读取标准Excel模板") from exc
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            rows, errors = [], []
            seen: dict[tuple[Any, ...], dict[str, Any]] = {}
            duplicates = 0
            for number, cells in enumerate(values[1:], 2):
                if not any(v is not None for v in cells):
                    continue
                try:
                    raw: dict[str, Any] = dict(
                        zip(AssessmentInput.model_fields, cells, strict=True)
                    )
                    raw["scores"] = json.loads(raw["scores"])
                    body = AssessmentInput.model_validate(raw)
                    key = (
                        body.category,
                        body.paper_version_id,
                        body.batch,
                        body.anonymous_code,
                    )
                    if key in seen:
                        if seen[key] != body.model_dump():
                            raise ValueError("批内相同业务键内容冲突")
                        duplicates += 1
                        rows.append(body.model_dump())
                        continue
                    db.execute("SAVEPOINT preview_row")
                    try:
                        result = persist(db, actor, body)
                    finally:
                        db.execute("ROLLBACK TO preview_row")
                        db.execute("RELEASE preview_row")
                    seen[key] = body.model_dump()
                    if result["duplicate"]:
                        duplicates += 1
                    rows.append(body.model_dump())
                except (ValueError, TypeError, HTTPException) as exc:
                    if isinstance(exc, HTTPException) and exc.status_code == 403:
                        raise
                    message = (
                        exc.detail
                        if isinstance(exc, HTTPException)
                        else "字段格式或评分无效"
                    )
                    errors.append({"row": number, "message": message})
            batch_id = str(uuid4())
            db.execute(
                "INSERT INTO assessment_import_batches(id,actor_id,rows_json,errors_json) VALUES (?,?,?,?)",
                (batch_id, actor["id"], json.dumps(rows), json.dumps(errors)),
            )
            audit(db, actor["id"], "external_assessment.preview", batch_id)
            return {
                "id": batch_id,
                "valid_count": len(rows) - duplicates,
                "duplicate_count": duplicates,
                "errors": errors,
                "column_mapping": column_mapping,
            }

    @app.get("/api/external-assessments/import/{batch_id}/errors")
    def error_report(batch_id: str, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, batch = owned_batch(db, request, batch_id)
            audit(db, actor["id"], "external_assessment.errors", batch_id)
            return {"id": batch_id, "errors": json.loads(batch["errors_json"])}

    @app.post("/api/external-assessments/import/{batch_id}/confirm")
    def confirm(batch_id: str, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, batch = owned_batch(db, request, batch_id)
            if json.loads(batch["errors_json"]):
                raise HTTPException(422, "请修正错误后重新预览")
            if batch["confirmed"]:
                raise HTTPException(409, "批次已确认")
            results = [
                persist(db, actor, AssessmentInput.model_validate(row))
                for row in json.loads(batch["rows_json"])
            ]
            db.execute(
                "UPDATE assessment_import_batches SET confirmed=1 WHERE id=?",
                (batch_id,),
            )
            audit(db, actor["id"], "external_assessment.confirm", batch_id)
            return {"id": batch_id, "results": results}

    @app.get("/api/external-assessments/templates")
    def templates(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            rows = []
            for row in db.execute(
                "SELECT * FROM external_assessment_templates ORDER BY version"
            ):
                if row["category"] is None or any(
                    allowed(
                        db,
                        actor["id"],
                        row["category"],
                        op,
                        row["college"],
                        row["major"],
                    )
                    for op in ("maintain", "view", "activate_templates")
                ):
                    rows.append({**dict(row), "items": json.loads(row["items"])})
            return {"items": rows}

    @app.post("/api/external-assessments/templates")
    def create_template(body: TemplateInput, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            if not allowed(
                db, actor["id"], body.category, "maintain", body.college, body.major
            ):
                raise HTTPException(403, "需要范围内维护权限")
            if not body.items or any(not 0 < v <= 10000 for v in body.items.values()):
                raise HTTPException(422, "分项上限必须大于0且不超过10000")
            inserted = db.execute(
                "INSERT INTO external_assessment_templates(version,simulation,items,category,college,major,created_by) VALUES (?,?,?,?,?,?,?) ON CONFLICT(version) DO NOTHING",
                (
                    body.version,
                    body.simulation,
                    json.dumps(body.items),
                    body.category,
                    body.college,
                    body.major,
                    actor["id"],
                ),
            )
            if not inserted.rowcount:
                raise HTTPException(409, "模板版本已存在，请创建新版本")
            audit(db, actor["id"], "external_assessment.template.create", body.version)
            return {"version": body.version, "state": "draft"}

    @app.post("/api/external-assessments/templates/{version}/activate")
    def activate_template(
        version: str, body: TemplateActivation, request: Request
    ) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            row = db.execute(
                "SELECT * FROM external_assessment_templates WHERE version=?",
                (version,),
            ).fetchone()
            if (
                not row
                or not row["category"]
                or not allowed(
                    db,
                    actor["id"],
                    row["category"],
                    "activate_templates",
                    row["college"],
                    row["major"],
                )
            ):
                raise HTTPException(403, "需要独立评分模板启用权限")
            if row["state"] != "draft":
                raise HTTPException(409, "模板已启用，修改需创建新版本")
            db.execute(
                "UPDATE external_assessment_templates SET state='active',confirmed_by=?,basis=?,activated_by=?,activated_at=CURRENT_TIMESTAMP WHERE version=?",
                (body.confirmed_by, body.basis, actor["id"], version),
            )
            audit(db, actor["id"], "external_assessment.template.activate", version)
            return {"version": version, "state": "active"}

    return keyword_data
