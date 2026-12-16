"""Business directories never confer account access or student bindings."""

import json
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from openpyxl import Workbook, load_workbook
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from aqp.account_sync import sync_person_accounts
from aqp.authorization import allowed, has_category_grant, student_allowed
from aqp.exports import table_excel_report
from aqp.import_headers import STUDENT_COLUMNS, map_headers
from aqp.research_outputs import current_participant
from aqp.store import audit, connection, memo


class DirectoryEntry(BaseModel):
    number: str = Field(min_length=1, max_length=100, pattern=r".*\S.*")
    name: str = Field(min_length=1, max_length=100, pattern=r".*\S.*")
    college: str = Field(min_length=1, max_length=100, pattern=r".*\S.*")
    major: str = Field(min_length=1, max_length=100, pattern=r".*\S.*")


class DirectoryUpdate(DirectoryEntry):
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500, pattern=r".*\S.*")


class MentorProfile(BaseModel):
    effective_on: date
    direction: str = Field(min_length=1, max_length=100, pattern=r"^\S.*$")
    title: str = Field(min_length=1, max_length=100, pattern=r"^\S.*$")


class RelationDetails(BaseModel):
    mentor_id: int = Field(ge=1)
    group_id: int = Field(ge=1)
    start_date: str
    end_date: str | None = None
    source_department: str = Field(min_length=1, max_length=100, pattern=r".*\S.*")
    reason: str = Field(min_length=1, max_length=500, pattern=r".*\S.*")

    @field_validator("start_date", "end_date")
    @classmethod
    def valid_date(cls, value: str | None) -> str | None:
        if value is not None:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError("日期必须为YYYY-MM-DD")
            date.fromisoformat(value)
        return value

    @model_validator(mode="after")
    def ordered_dates(self) -> "RelationDetails":
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("结束日期不能早于开始日期")
        return self


class RelationInput(RelationDetails):
    student_id: int = Field(ge=1)


class BatchAssignInput(RelationDetails):
    student_ids: list[Annotated[int, Field(ge=1)]] = Field(min_length=1, max_length=200)
    source_department: str = Field(default="研究生院培养办", min_length=1, max_length=100, pattern=r".*\S.*")
    reason: str = Field(default="管理员批量分配导师与课题组", min_length=1, max_length=500, pattern=r".*\S.*")
    auto_close_existing: bool = True

    @field_validator("student_ids")
    @classmethod
    def unique_students(cls, value: list[int]) -> list[int]:
        return list(dict.fromkeys(value))


class AutoMatchApplyInput(BaseModel):
    items: list[dict[str, Any]] | None = None


class RelationUpdate(RelationInput):
    expected_version: int = Field(ge=1)


def relation_allowed(
    db: sqlite3.Connection, actor: int, op: str, relation: Any
) -> bool:
    key = ("relation_allowed", actor, op, relation["student_id"], relation["mentor_id"], relation["group_id"])
    return memo(db, key, lambda: _relation_allowed(db, actor, op, relation))


def _relation_allowed(db: sqlite3.Connection, actor: int, op: str, relation: Any) -> bool:
    student = memo(db, ("active_student_row", relation["student_id"]), lambda: db.execute(
        "SELECT * FROM students WHERE id=? AND active=1", (relation["student_id"],)
    ).fetchone())
    if student is None or not student_allowed(db, actor, student["id"]):
        return False
    scopes = [student]
    for table, key in [
        ("mentor_directory", "mentor_id"),
        ("research_groups", "group_id"),
    ]:
        row = memo(db, ("id_row", table, relation[key]), lambda table=table, key=key: db.execute(
            f"SELECT * FROM {table} WHERE id=?", (relation[key],)
        ).fetchone())
        if row is None:
            return False
        scopes.append(row)
    return all(
        allowed(db, actor, "mentor_groups", op, scope["college"], scope["major"])
        for scope in scopes
    )


def group_facts(
    db: sqlite3.Connection,
    actor: int,
    as_of: str,
    mentor_id: int | None = None,
    group_id: int | None = None,
    citation_threshold: int | None = None,
) -> dict[str, Any]:
    """Current-authority group facts for an as-of date; shared by the
    mentor-group panel and the three-level reports."""
    students: dict[int, sqlite3.Row] = {}
    relation_ids = []
    for row in db.execute("SELECT * FROM mentor_group_relations ORDER BY id"):
        if (mentor_id is not None and mentor_id != row["mentor_id"]) or (
            group_id is not None and group_id != row["group_id"]
        ):
            continue
        if not (row["start_date"] <= as_of <= (row["end_date"] or "9999-12-31")):
            continue
        if not relation_allowed(
            db, actor, "view", row
        ) or not relation_allowed(db, actor, "analyze", row):
            continue
        student = db.execute(
            "SELECT * FROM students WHERE id=? AND active=1", (row["student_id"],)
        ).fetchone()
        assert student is not None
        students[student["id"]] = student
        relation_ids.append(row["id"])
    destinations: Counter[str] = Counter()
    completed = due = late = on_time = unknown = 0
    for member in students.values():
        if not all(allowed(db, actor, "basic", op, member["college"], member["major"])
                   for op in ("view", "analyze")):
            continue
        data = json.loads(member["payload"])
        try:
            expected_date = date.fromisoformat(str(data.get("预计毕业日期") or "").split(" ")[0])
        except ValueError:
            continue
        if expected_date.isoformat() > as_of:
            continue
        due += 1
        try:
            graduated = date.fromisoformat(str(data.get("实际毕业日期") or "").split(" ")[0])
        except ValueError:
            unknown += 1
            continue
        if graduated.isoformat() <= as_of:
            completed += 1
            destination = str(data.get("毕业去向") or "未登记")
            destinations[destination] += 1
        if graduated > expected_date:
            late += 1
        else:
            on_time += 1
    categories = {}
    cited_students: set[int] = set()
    highly_cited: set[int] = set()
    for category, table in [
        ("research_papers", "research"),
        ("patents", "patents"),
        ("awards", "awards"),
        ("conferences", "conferences"),
    ]:
        participants: set[int] = set()
        outputs = []
        for output in db.execute(f"SELECT * FROM {table}_outputs WHERE active=1"):
            payload = json.loads(output["payload"])
            output_students: set[int] = set()
            for participant in payload["participants"]:
                viewable, student = current_participant(
                    db, actor, category, "view", participant
                )
                analyzable, _ = current_participant(
                    db, actor, category, "analyze", participant
                )
                if (
                    viewable
                    and analyzable
                    and student is not None
                    and student["id"] in students
                ):
                    output_students.add(student["id"])
            if output_students:
                participants.update(output_students)
                if category == "research_papers" and citation_threshold is not None:
                    citation = db.execute(
                        "SELECT count FROM research_citations WHERE output_id=? AND snapshot_date<=? ORDER BY snapshot_date DESC,version DESC LIMIT 1",
                        (output["id"], as_of),
                    ).fetchone()
                    if citation is not None:
                        cited_students.update(output_students)
                        if citation["count"] >= citation_threshold:
                            highly_cited.update(output_students)
                raw = payload.get("details", {}).get(
                    {
                        "patents": "申请日期",
                        "awards": "获奖年份",
                        "conferences": "会议日期",
                    }.get(category, "发表年份")
                ) or payload.get(
                    {
                        "patents": "申请日期",
                        "awards": "获奖年份",
                        "conferences": "会议日期",
                    }.get(category, "发表年份"),
                    "",
                )
                outputs.append(
                    {
                        "id": output["id"],
                        "version": output["version"],
                        "business_key": output["business_key"],
                        "title": payload["title"],
                        "year": (
                            str(raw)[:4]
                            if re.fullmatch(r"\d{4}(?:-\d{2}-\d{2})?", str(raw))
                            else None
                        ),
                        "participant_count": len(output_students),
                    }
                )
        coverage = bool(students) and all(
            allowed(db, actor, category, op, member["college"], member["major"])
            for member in students.values()
            for op in ("view", "analyze")
        )
        categories[category] = {
            "student_count": len(participants),
            "distinct_outputs": len(outputs),
            "participations_per_student": (
                sum(output["participant_count"] for output in outputs) / len(students)
                if coverage else None
            ),
            "items": outputs,
        }
    return {
        "as_of": as_of,
        "student_count": len(students),
        "relation_ids": relation_ids,
        "categories": categories,
        **({"highly_cited": {
            "threshold": citation_threshold, "students": len(students),
            "covered": len(cited_students), "matched": len(highly_cited),
            "share": round(100 * len(highly_cited) / len(students), 2)
            if cited_students and categories["research_papers"]["participations_per_student"] is not None else None,
        }} if citation_threshold is not None else {}),
        "graduation": {
            "status": "descriptive" if due else "missing",
            "reason": "" if due else "没有可核查且已到预计毕业日期的授权记录",
            "due": due, "completed": completed, "destinations": dict(destinations),
        },
        "delay": {
            "status": "descriptive" if due else "missing",
            "reason": "" if due else "缺少适用的预计毕业日期",
            "late": late, "on_time": on_time, "unknown": unknown,
        },
        "basis": "指定日期有效关系；学生按当前授权去重；成果按当前有效业务记录去重，参与者须匹配当前学生身份与院系专业并具有对应查看及分析权限。关系日期不代表成果发生日期，不作优劣排名。",
    }


def register_mentor_groups(
    app: FastAPI, path: Path, current: Callable[..., Any],
    snapshot_loader: Callable[..., dict[str, Any]],
) -> None:
    from aqp.mentor_effectiveness import effectiveness
    tables = {
        "mentors": ("mentor_directory", "mentor_number"),
        "groups": ("research_groups", "group_number"),
    }

    def directory_name(db: sqlite3.Connection, actor: int, table: str, entry_id: int) -> str | None:
        row = memo(db, ("id_row", table, entry_id), lambda: db.execute(
            f"SELECT * FROM {table} WHERE id=?", (entry_id,)
        ).fetchone())
        if allowed(db, actor, "mentor_groups", "identity", row["college"], row["major"]):
            return row["name"]
        return None

    @app.get("/api/mentor-groups/students")
    def student_options(request: Request) -> list[dict[str, Any]]:
        with connection(path) as db:
            actor, _ = current(db, request)
            result = []
            active = {}
            for relation in select_relations(db, actor["id"], date.today()):
                sid = relation["student_id"]
                if sid not in active or (relation["start_date"], relation["id"]) > (
                    active[sid]["start_date"], active[sid]["id"]
                ):
                    active[sid] = relation
            for row in db.execute("SELECT * FROM students WHERE active=1 ORDER BY id"):
                if not student_allowed(db, actor["id"], row["id"]) or not allowed(
                    db,
                    actor["id"],
                    "mentor_groups",
                    "view",
                    row["college"],
                    row["major"],
                ):
                    continue
                identity = allowed(
                    db,
                    actor["id"],
                    "mentor_groups",
                    "identity",
                    row["college"],
                    row["major"],
                )
                relation = active.get(row["id"])
                mentor_id = relation["mentor_id"] if relation else None
                group_id = relation["group_id"] if relation else None
                result.append(
                    {
                        "college": row["college"],
                        "major": row["major"],
                        "entry_year": row["entry_year"],
                        "has_active_relation": relation is not None,
                        "active_mentor_id": mentor_id,
                        "active_group_id": group_id,
                        "active_mentor_name": directory_name(db, actor["id"], "mentor_directory", mentor_id)
                        if mentor_id is not None else None,
                        "active_group_name": directory_name(db, actor["id"], "research_groups", group_id)
                        if group_id is not None else None,
                        "id": row["id"],
                        "label": f"{row['student_number']} · {row['name']}"
                        if identity
                        else row["research_id"],
                    }
                )
            return result

    @app.get("/api/mentor-groups/directory/{kind}")
    def directory(
        kind: Literal["mentors", "groups"], request: Request
    ) -> list[dict[str, Any]]:
        table, number = tables[kind]
        with connection(path) as db:
            actor, _ = current(db, request)
            result = []
            members = defaultdict(set)
            counterparts = defaultdict(set)
            key, counterpart = ("mentor_id", "group_id") if kind == "mentors" else ("group_id", "mentor_id")
            for relation in select_relations(db, actor["id"], date.today()):
                members[relation[key]].add(relation["student_id"])
                counterparts[relation[key]].add(relation[counterpart])
            for row in db.execute(f"SELECT * FROM {table} ORDER BY id"):
                if not allowed(
                    db,
                    actor["id"],
                    "mentor_groups",
                    "view",
                    row["college"],
                    row["major"],
                ):
                    continue
                item = dict(row)
                if not allowed(
                    db,
                    actor["id"],
                    "mentor_groups",
                    "identity",
                    row["college"],
                    row["major"],
                ):
                    item.pop("name")
                    item.pop(number)
                    item.pop("user_id", None)
                item["active_student_count"] = len(members[row["id"]])
                if kind == "mentors":
                    item["group_names"] = sorted({
                        name for group_id in counterparts[row["id"]]
                        if (name := directory_name(db, actor["id"], "research_groups", group_id)) is not None
                    })
                else:
                    item["active_mentor_count"] = len(counterparts[row["id"]])
                result.append(item)
            return result

    @app.post("/api/mentor-groups/directory/{kind}")
    def create_entry(
        kind: Literal["mentors", "groups"], body: DirectoryEntry, request: Request
    ) -> dict[str, int]:
        table, number = tables[kind]
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            if not allowed(
                db, actor["id"], "mentor_groups", "maintain", body.college, body.major
            ):
                raise HTTPException(403, "缺少导师课题组维护权限")
            try:
                cursor = db.execute(
                    f"INSERT INTO {table}({number},name,college,major) VALUES (?,?,?,?)",
                    (body.number, body.name, body.college, body.major),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "业务编号已存在") from exc
            assert cursor.lastrowid is not None
            audit(
                db,
                actor["id"],
                "mentor_groups.directory.create",
                f"{kind}:{cursor.lastrowid}",
            )
            return {"id": cursor.lastrowid, "version": 1}

    @app.post("/api/mentor-groups/directory/mentors/{entry_id}/profile")
    def save_profile(entry_id: int, body: MentorProfile, request: Request) -> dict[str, str]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            row = db.execute("SELECT college,major FROM mentor_directory WHERE id=?", (entry_id,)).fetchone()
            if row is None or not allowed(db, actor["id"], "mentor_groups", "maintain", row["college"], row["major"]):
                raise HTTPException(403, "当前无法维护导师资料")
            effective = body.effective_on.isoformat()
            old = db.execute(
                "SELECT direction,title FROM mentor_profiles WHERE mentor_id=? AND effective_on=?",
                (entry_id, effective),
            ).fetchone()
            data = (body.direction.strip(), body.title.strip())
            if old is not None and tuple(old) != data:
                raise HTTPException(409, "该生效日已有资料，请使用新的生效日期")
            if old is None:
                db.execute("INSERT INTO mentor_profiles VALUES(?,?,?,?)", (entry_id, effective, *data))
                audit(db, actor["id"], "mentor_groups.profile", f"{entry_id}/{effective}")
            return {"effective_on": effective}

    relation_fields = ("student_id", "mentor_id", "group_id", "start_date", "end_date", "source_department")

    def overlapping_relation(db: sqlite3.Connection, body: RelationInput, relation_id: int = -1) -> bool:
        return db.execute(
            "SELECT id FROM mentor_group_relations WHERE student_id=? AND mentor_id=? AND group_id=? "
            "AND id!=? AND start_date<=? AND COALESCE(end_date,'9999-12-31')>=?",
            (body.student_id, body.mentor_id, body.group_id, relation_id,
             body.end_date or "9999-12-31", body.start_date),
        ).fetchone() is not None

    def save_relation(
        db: sqlite3.Connection,
        actor: int,
        body: RelationInput,
        relation_id: int | None = None,
        *,
        sync: bool = True,
    ) -> dict[str, object]:
        data = body.model_dump(exclude={"reason", "expected_version"})
        if not relation_allowed(db, actor, "maintain", data):
            raise HTTPException(403, "缺少目录或学生当前范围的维护权限")
        version = 1
        if relation_id is not None:
            old = db.execute(
                "SELECT * FROM mentor_group_relations WHERE id=?", (relation_id,)
            ).fetchone()
            if old is None or not relation_allowed(db, actor, "maintain", old):
                raise HTTPException(404, "关系不存在或无权维护")
            if (
                not isinstance(body, RelationUpdate)
                or body.expected_version != old["version"]
            ):
                raise HTTPException(409, "关系版本已变化，请重新加载")
            version = old["version"] + 1
        if overlapping_relation(db, body, relation_id or -1):
            raise HTTPException(409, "同学生、导师与课题组的日期重叠，需人工确认")
        if relation_id is None:
            cursor = db.execute(
                "INSERT INTO mentor_group_relations(student_id,mentor_id,group_id,start_date,end_date,source_department) VALUES (?,?,?,?,?,?)",
                tuple(data[key] for key in relation_fields),
            )
            assert cursor.lastrowid is not None
            relation_id = cursor.lastrowid
        else:
            db.execute(
                "UPDATE mentor_group_relations SET student_id=?,mentor_id=?,group_id=?,start_date=?,end_date=?,source_department=?,version=? WHERE id=?",
                (*(data[key] for key in relation_fields), version, relation_id),
            )
        db.execute(
            "INSERT INTO mentor_group_history(relation_id,version,payload,actor_id,reason) VALUES (?,?,?,?,?)",
            (relation_id, version, json.dumps(data), actor, body.reason),
        )
        sync_result = sync_person_accounts(db, actor) if sync else {}
        audit(
            db,
            actor,
            "mentor_groups.relation.save",
            str(relation_id),
            details={"version": version, "reason": body.reason},
        )
        return {"id": relation_id, "version": version, "account_sync": sync_result}

    @app.post("/api/mentor-groups/relations")
    def create_relation(body: RelationInput, request: Request) -> dict[str, object]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            return save_relation(db, actor["id"], body)

    @app.post("/api/mentor-groups/relations/batch-assign")
    def batch_assign(body: BatchAssignInput, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            user, _ = current(db, request)
            actor = user["id"]
            for table, entry_id in (("mentor_directory", body.mentor_id), ("research_groups", body.group_id)):
                row = db.execute(f"SELECT * FROM {table} WHERE id=?", (entry_id,)).fetchone()
                if row is None or not allowed(db, actor, "mentor_groups", "maintain", row["college"], row["major"]):
                    raise HTTPException(403, "导师或课题组不存在或无维护权限")

            start = date.fromisoformat(body.start_date)
            prev_day = (start - timedelta(days=1)).isoformat() if start > date.min else ""
            details = body.model_dump(exclude={"student_ids", "auto_close_existing"})
            created = transferred = 0
            skipped = []
            for student_id in body.student_ids:
                student = db.execute("SELECT * FROM students WHERE id=? AND active=1", (student_id,)).fetchone()
                name = None
                if student and student_allowed(db, actor, student_id) and all(
                    allowed(db, actor, "mentor_groups", op, student["college"], student["major"])
                    for op in ("view", "identity")
                ):
                    name = student["name"]
                candidate = RelationInput(student_id=student_id, **details)
                data = candidate.model_dump(exclude={"reason"})
                reason = ""
                old_rows = []
                if not relation_allowed(db, actor, "maintain", data):
                    reason = "无该学生的维护权限或学生不存在"
                elif overlapping_relation(db, candidate):
                    reason = "已存在该导师与课题组的有效指导关系"
                elif body.auto_close_existing:
                    old_rows = db.execute(
                        "SELECT * FROM mentor_group_relations WHERE student_id=? "
                        "AND COALESCE(end_date,'9999-12-31')>=? AND NOT (mentor_id=? AND group_id=?)",
                        (student_id, body.start_date, body.mentor_id, body.group_id),
                    ).fetchall()
                    if any(not relation_allowed(db, actor, "maintain", old) for old in old_rows):
                        reason = "存在无权维护的旧指导关系，请联系有权限的管理员"
                    elif any(old["start_date"] > prev_day for old in old_rows):
                        reason = "存在开始日期不早于新关系起始日的旧指导关系，请人工调整"
                if reason:
                    skipped.append({"student_id": student_id, "student_name": name, "reason": reason})
                    continue

                for old in old_rows:
                    version = old["version"] + 1
                    payload = {key: old[key] for key in relation_fields}
                    payload["end_date"] = prev_day
                    history_reason = f"转入新导师自动结束原指导关系：{body.reason}"
                    db.execute(
                        "UPDATE mentor_group_relations SET end_date=?,version=? WHERE id=?",
                        (prev_day, version, old["id"]),
                    )
                    db.execute(
                        "INSERT INTO mentor_group_history(relation_id,version,payload,actor_id,reason) VALUES (?,?,?,?,?)",
                        (old["id"], version, json.dumps(payload), actor, history_reason),
                    )
                    audit(db, actor, "mentor_groups.relation.auto_close", str(old["id"]),
                          details={"version": version, "reason": history_reason})
                save_relation(db, actor, candidate, sync=False)
                if old_rows:
                    transferred += 1
                else:
                    created += 1
            return {"created": created, "transferred": transferred, "skipped": skipped,
                    "account_sync": sync_person_accounts(db, actor) if created or transferred else {}}

    @app.put("/api/mentor-groups/relations/{relation_id}")
    def update_relation(
        relation_id: int, body: RelationUpdate, request: Request
    ) -> dict[str, object]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            return save_relation(db, actor["id"], body, relation_id)

    def visible_relation(
        db: sqlite3.Connection, actor: int, row: Any
    ) -> dict[str, Any]:
        item = dict(row)
        if not relation_allowed(db, actor, "identity", row):
            item.pop("student_id", None)
        return item

    @app.get("/api/mentor-groups/relations")
    def relations(request: Request, as_of: date | None = None) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            return {"items": [visible_relation(db, actor["id"], row)
                              for row in select_relations(db, actor["id"], as_of)]}

    def select_relations(
        db: sqlite3.Connection, actor: int, as_of: date | None,
        mentor_id: int | None = None, group_id: int | None = None,
    ) -> list[sqlite3.Row]:
        day = as_of.isoformat() if as_of else None
        return [
            row for row in db.execute("SELECT * FROM mentor_group_relations ORDER BY id")
            if (mentor_id is None or row["mentor_id"] == mentor_id)
            and (group_id is None or row["group_id"] == group_id)
            and (day is None or row["start_date"] <= day <= (row["end_date"] or "9999-12-31"))
            and relation_allowed(db, actor, "view", row)
        ]

    @app.get("/api/mentor-groups/export.xlsx")
    def export_relations(
        request: Request, as_of: date | None = None,
        mentor_id: int | None = None, group_id: int | None = None,
    ) -> Response:
        with connection(path) as db:
            user, _ = current(db, request)
            actor = user["id"]
            operations = ("view", "export", "analyze") if as_of else ("view", "export")
            if not all(has_category_grant(db, actor, "mentor_groups", op) for op in operations):
                raise HTTPException(403, "指导关系查看、统计或导出授权不足")
            groups = defaultdict(set)
            rows = []
            mentors = {r["id"]: r for r in db.execute("SELECT * FROM mentor_directory")}
            directories = {r["id"]: r for r in db.execute("SELECT * FROM research_groups")}

            def label(entry: sqlite3.Row) -> str | None:
                if allowed(db, actor, "mentor_groups", "identity", entry["college"], entry["major"]):
                    return str(entry["name"])
                return None

            for row in select_relations(db, actor, as_of, mentor_id, group_id):
                if not relation_allowed(db, actor, "export", row) or (
                    as_of and not relation_allowed(db, actor, "analyze", row)
                ):
                    continue
                key = row["mentor_id"], row["group_id"]
                groups[key].add(row["student_id"])
                rows.append((key, [
                    row["id"], key[0], label(mentors[key[0]]), key[1], label(directories[key[1]]),
                    visible_relation(db, actor, row).get("student_id"), row["start_date"], row["end_date"],
                ]))
            audit(db, actor, "mentor_groups.export", "relations")
        return table_excel_report(
            "导师与课题组",
            ["关系编号", "导师目录编号", "导师", "课题组目录编号", "课题组", "学生档案编号", "开始日期", "结束日期", "组合去重成员数"],
            ([*values, len(groups[key])] for key, values in rows),
            "mentor-groups",
        )

    @app.get("/api/mentor-groups/relations/{relation_id}/history")
    def history(relation_id: int, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            current_row = db.execute(
                "SELECT * FROM mentor_group_relations WHERE id=?", (relation_id,)
            ).fetchone()
            if current_row is None or not relation_allowed(
                db, actor["id"], "view", current_row
            ):
                raise HTTPException(404, "关系不存在或无权查看")
            items = []
            for row in db.execute(
                "SELECT * FROM mentor_group_history WHERE relation_id=? ORDER BY version",
                (relation_id,),
            ):
                data = json.loads(row["payload"])
                if relation_allowed(db, actor["id"], "view", data):
                    items.append(
                        {
                            "version": row["version"],
                            "data": visible_relation(db, actor["id"], data),
                            "reason": row["reason"],
                            "created_at": row["created_at"],
                        }
                    )
            return {"items": items}

    @app.get("/api/mentor-groups/facts")
    def facts(
        request: Request,
        as_of: date,
        mentor_id: int | None = None,
        group_id: int | None = None,
        citation_threshold: int | None = Query(default=None, ge=0),
    ) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            if not all(has_category_grant(db, actor["id"], "mentor_groups", op) for op in ("view", "analyze")):
                raise HTTPException(403, "指导关系统计需要查看和分析权限")
            result = group_facts(
                db, actor["id"], as_of.isoformat(), mentor_id, group_id, citation_threshold
            )
            if mentor_id is not None and group_id is None:
                result["effectiveness"] = effectiveness(db, actor["id"], as_of, "mentor_id", mentor_id, snapshot_loader)
            elif group_id is not None and mentor_id is None:
                result["effectiveness"] = effectiveness(db, actor["id"], as_of, "group_id", group_id, snapshot_loader)
            return result

    @app.put("/api/mentor-groups/directory/{kind}/{entry_id}")
    def update_entry(
        kind: Literal["mentors", "groups"],
        entry_id: int,
        body: DirectoryUpdate,
        request: Request,
    ) -> dict[str, int]:
        table, number = tables[kind]
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            old = db.execute(
                f"SELECT * FROM {table} WHERE id=?", (entry_id,)
            ).fetchone()
            if old is None or not allowed(
                db,
                actor["id"],
                "mentor_groups",
                "maintain",
                old["college"],
                old["major"],
            ):
                raise HTTPException(404, "目录不存在或无权维护")
            if not allowed(
                db, actor["id"], "mentor_groups", "maintain", body.college, body.major
            ):
                raise HTTPException(403, "缺少目标院系专业维护权限")
            if old["version"] != body.expected_version:
                raise HTTPException(409, "目录版本已变化")
            try:
                db.execute(
                    f"UPDATE {table} SET {number}=?,name=?,college=?,major=?,version=version+1 WHERE id=?",
                    (body.number, body.name, body.college, body.major, entry_id),
                )
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "业务编号已存在") from exc
            audit(
                db,
                actor["id"],
                "mentor_groups.directory.update",
                f"{kind}:{entry_id}",
                details={
                    "before": dict(old),
                    "after": body.model_dump(),
                    "version": old["version"] + 1,
                },
            )
            return {"id": entry_id, "version": old["version"] + 1}

    headers_by_kind = {
        "mentors": ["导师业务编号", "导师姓名", "所属学院", "专业"],
        "groups": ["课题组编号", "课题组名称", "所属学院", "专业"],
        "relations": [
            "学号",
            "导师业务编号",
            "课题组编号",
            "开始日期",
            "结束日期",
            "来源部门",
            "说明",
        ],
    }

    @app.get("/api/mentor-groups/templates/{kind}")
    def template(
        kind: Literal["mentors", "groups", "relations"], request: Request
    ) -> Response:
        with connection(path) as db:
            current(db, request)
        book = Workbook()
        sheet = book.active
        assert sheet is not None
        sheet.append(["AQP-PGS", "mentor_groups", kind, "1"])
        sheet.append(headers_by_kind[kind])
        stream = BytesIO()
        book.save(stream)
        return Response(
            stream.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f'attachment; filename="mentor-groups-{kind}.xlsx"'
            },
        )

    @app.post("/api/mentor-groups/import/{kind}")
    async def import_excel(
        kind: Literal["mentors", "groups", "relations"],
        request: Request,
        file: Annotated[UploadFile, File()],
        source_department: Annotated[str, Form(min_length=1, max_length=100)],
        dry_run: Annotated[bool, Form()] = True,
        preview_id: Annotated[int | None, Form()] = None,
    ) -> dict[str, Any]:
        raw = await file.read(5 * 1024 * 1024 + 1)
        if len(raw) > 5 * 1024 * 1024:
            raise HTTPException(413, "文件超过5MB")
        try:
            book = load_workbook(BytesIO(raw), read_only=True, data_only=False)
            sheet = book.active
            assert sheet is not None
            rows = list(sheet.values)
            headers, column_mapping = map_headers(rows[1], {
                **STUDENT_COLUMNS, "导师编号": "导师业务编号", "课题组代码": "课题组编号",
            })
            if (
                list(rows[0])[:4] != ["AQP-PGS", "mentor_groups", kind, "1"]
                or list(headers) != headers_by_kind[kind]
            ):
                raise ValueError("模板版本或列名不匹配")
            records: list[tuple[int, list[str]]] = []
            for index, row in enumerate(rows[2:], 3):
                if not any(value is not None for value in row):
                    continue
                if len(records) >= 2000:
                    raise ValueError("每次最多2000行")
                values = [
                    str(value).strip() if value is not None else "" for value in row
                ]
                if any(value.startswith("=") for value in values):
                    raise ValueError(f"第{index}行含公式")
                records.append((index, values))
        except Exception as exc:
            raise HTTPException(422, "Excel无法读取或模板不匹配") from exc
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            state = json.dumps(
                {
                    table: [
                        dict(row)
                        for row in db.execute(f"SELECT * FROM {table} ORDER BY id")
                    ]
                    for table in [
                        "students",
                        "mentor_directory",
                        "research_groups",
                        "mentor_group_relations",
                    ]
                },
                sort_keys=True,
            )
            if not dry_run:
                preview = db.execute(
                    "SELECT * FROM mentor_group_imports WHERE id=? AND actor_id=? AND kind=?",
                    (preview_id, actor["id"], kind),
                ).fetchone()
                if (
                    preview is None
                    or preview["confirmed"]
                    or preview["original_file"] != raw
                    or preview["source_department"] != source_department
                    or preview["state"] != state
                ):
                    raise HTTPException(
                        409, "预览不存在、已确认或数据已变化，请重新预览"
                    )
            db.execute("SAVEPOINT imported_rows")
            imported = []
            errors: list[tuple[int, str]] = []
            for row_number, values in records:
                if dry_run:
                    db.execute("SAVEPOINT directory_row")
                try:
                    if kind == "relations":
                        student = db.execute(
                            "SELECT id FROM students WHERE student_number=? AND active=1",
                            (values[0],),
                        ).fetchone()
                        mentor = db.execute(
                            "SELECT id FROM mentor_directory WHERE mentor_number=?",
                            (values[1],),
                        ).fetchone()
                        group = db.execute(
                            "SELECT id FROM research_groups WHERE group_number=?",
                            (values[2],),
                        ).fetchone()
                        if student is None or mentor is None or group is None:
                            raise HTTPException(422, "学生或目录编号不存在")
                        body = RelationInput(
                            student_id=student["id"],
                            mentor_id=mentor["id"],
                            group_id=group["id"],
                            start_date=values[3],
                            end_date=values[4] or None,
                            source_department=values[5] or source_department,
                            reason=values[6],
                        )
                        imported.append(save_relation(db, actor["id"], body))
                    else:
                        entry = DirectoryEntry(
                            number=values[0],
                            name=values[1],
                            college=values[2],
                            major=values[3],
                        )
                        if not allowed(
                            db,
                            actor["id"],
                            "mentor_groups",
                            "maintain",
                            entry.college,
                            entry.major,
                        ):
                            raise HTTPException(403, "缺少目录维护权限")
                        table, number = tables[kind]
                        cursor = db.execute(
                            f"INSERT INTO {table}({number},name,college,major) VALUES (?,?,?,?)",
                            (entry.number, entry.name, entry.college, entry.major),
                        )
                        assert cursor.lastrowid is not None
                        imported.append({"id": cursor.lastrowid, "version": 1})
                except HTTPException as exc:
                    message = f"第{row_number}行：{exc.detail}"
                    if not dry_run or exc.status_code not in (409, 422):
                        raise HTTPException(exc.status_code, message) from exc
                    errors.append((exc.status_code, message))
                    db.execute("ROLLBACK TO directory_row")
                except (ValueError, sqlite3.IntegrityError, IndexError) as exc:
                    reason = "编号已存在" if isinstance(exc, sqlite3.IntegrityError) else "必填字段、编号或日期格式无效"
                    message = f"第{row_number}行：{reason}"
                    if not dry_run:
                        raise HTTPException(409, message + "。整批未写入。") from exc
                    errors.append((409, message))
                    db.execute("ROLLBACK TO directory_row")
                finally:
                    if dry_run:
                        db.execute("RELEASE directory_row")
            if errors:
                detail = "；".join(message for _, message in errors[:20])
                more = "，仅显示前 20 行" if len(errors) > 20 else ""
                raise HTTPException(errors[0][0], f"{len(errors)} 行需修正{more}。整批未写入。{detail}")
            if dry_run:
                db.execute("ROLLBACK TO imported_rows")
                db.execute("RELEASE imported_rows")
                cursor = db.execute(
                    "INSERT INTO mentor_group_imports(actor_id,kind,source_department,original_file,state) VALUES (?,?,?,?,?)",
                    (actor["id"], kind, source_department, raw, state),
                )
                audit(
                    db,
                    actor["id"],
                    "mentor_groups.import.preview",
                    str(cursor.lastrowid),
                    details={
                        "kind": kind,
                        "source_department": source_department,
                        "rows": len(imported),
                    },
                )
                return {
                    "id": cursor.lastrowid,
                    "row_count": len(imported),
                    "column_mapping": column_mapping,
                    "source_department": source_department,
                    "status": "ready",
                    "items": [],
                }
            db.execute("RELEASE imported_rows")
            db.execute(
                "UPDATE mentor_group_imports SET confirmed=1 WHERE id=?", (preview_id,)
            )
            sync_result = sync_person_accounts(db, actor["id"])
            audit(
                db,
                actor["id"],
                "mentor_groups.import",
                kind,
                details={
                    "source_department": source_department,
                    "rows": len(imported),
                    "batch_id": preview_id,
                    "items": imported,
                },
            )
            return {"items": imported, "source_department": source_department, "account_sync": sync_result}

    @app.post("/api/mentor-groups/previews/{preview_id}/confirm")
    async def confirm_import(preview_id: int, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            preview = db.execute(
                "SELECT * FROM mentor_group_imports WHERE id=? AND actor_id=?",
                (preview_id, actor["id"]),
            ).fetchone()
            if preview is None:
                raise HTTPException(404, "预览不存在")
            kind = preview["kind"]
            source = preview["source_department"]
            raw = preview["original_file"]
        return await import_excel(
            kind,
            request,
            UploadFile(BytesIO(raw), filename="preview.xlsx"),
            source,
            False,
            preview_id,
        )

    @app.post("/api/mentor-groups/import-auto")
    async def import_excel_auto(
        request: Request,
        file: Annotated[UploadFile, File()],
        source_department: Annotated[str, Form(min_length=1, max_length=100)] = "研究生院培养办",
    ) -> dict[str, Any]:
        raw = await file.read(5 * 1024 * 1024 + 1)
        if len(raw) > 5 * 1024 * 1024:
            raise HTTPException(413, "文件超过5MB")
        detected: Literal["mentors", "groups", "relations"] | None = None
        try:
            book = load_workbook(BytesIO(raw), read_only=True, data_only=False)
            sheet = book.active
            assert sheet is not None
            rows = list(sheet.values)
            if rows:
                marker = list(rows[0])[:4]
                if (
                    len(marker) >= 3
                    and marker[0] == "AQP-PGS"
                    and marker[1] == "mentor_groups"
                    and marker[2] in ("mentors", "groups", "relations")
                ):
                    detected = marker[2]  # type: ignore[assignment]
            if detected is None and len(rows) >= 2:
                mapped, _ = map_headers(
                    rows[1],
                    {**STUDENT_COLUMNS, "导师编号": "导师业务编号", "课题组代码": "课题组编号"},
                )
                for candidate_kind, expected in headers_by_kind.items():
                    if list(mapped) == expected:
                        detected = candidate_kind  # type: ignore[assignment]
                        break
        except Exception as exc:
            raise HTTPException(422, "Excel 无法读取，请确认上传的是标准的 .xlsx 文件") from exc
        if detected is None:
            raise HTTPException(
                422,
                "未能识别此 Excel 属于「导师名录」「课题组」还是「学生指导关系」，请使用页面提供的任一标准模板。",
            )
        result = await import_excel(
            detected,
            request,
            UploadFile(BytesIO(raw), filename=file.filename or "upload.xlsx"),
            source_department,
            True,
            None,
        )
        return {**result, "detected_kind": detected}

    def _compute_auto_matches(
        db: sqlite3.Connection, actor: int
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        today = date.today().isoformat()
        active_student_ids = {
            r["student_id"] for r in db.execute(
                "SELECT student_id FROM mentor_group_relations "
                "WHERE start_date <= ? AND (end_date IS NULL OR end_date >= ?)", (today, today),
            )
        }

        def visible_entries(table: str) -> list[dict[str, Any]]:
            return [
                dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")
                if all(allowed(db, actor, "mentor_groups", op, row["college"], row["major"])
                       for op in ("view", "identity", "maintain"))
            ]

        mentors = visible_entries("mentor_directory")
        groups = visible_entries("research_groups")
        mentor_by_num = {str(m["mentor_number"]).strip().upper(): m for m in mentors if m.get("mentor_number")}
        group_by_id = {int(g["id"]): g for g in groups}
        mentor_default_group: dict[int, int] = {}
        last_ended: dict[int, str] = {}
        scheduled: set[tuple[int, int, int]] = set()
        for row in select_relations(db, actor, None):
            sid, mid, gid = row["student_id"], row["mentor_id"], row["group_id"]
            if row["end_date"] and row["end_date"] < today:
                last_ended[sid] = max(last_ended.get(sid, ""), row["end_date"])
            elif row["start_date"] > today:
                scheduled.add((sid, mid, gid))
            elif gid in group_by_id:
                mentor_default_group[mid] = gid

        matched: list[dict[str, Any]] = []
        unmatched: list[dict[str, Any]] = []
        for s in db.execute("SELECT * FROM students WHERE active=1 ORDER BY id"):
            sid = int(s["id"])
            if sid in active_student_ids or not student_allowed(db, actor, sid) or not allowed(
                db, actor, "mentor_groups", "view", s["college"], s["major"]
            ):
                continue
            identity = allowed(db, actor, "mentor_groups", "identity", s["college"], s["major"])
            student = {
                "student_id": sid,
                "student_number": s["student_number"] if identity else s["research_id"],
                "student_name": s["name"] if identity else "",
            }
            if not identity or not allowed(db, actor, "mentor_groups", "maintain", s["college"], s["major"]):
                unmatched.append({**student, "reason": "当前账号无法自动维护该学生的指导关系"})
                continue
            payload = json.loads(s["payload"]) if s["payload"] else {}
            m_code = str(payload.get("导师标识") or "").strip().upper()
            m_name = str(payload.get("导师姓名") or "").strip()
            entry_date = str(payload.get("入学日期") or "").strip()
            try:
                RelationDetails.valid_date(entry_date)
            except ValueError:
                entry_year = str(s["entry_year"] or "").strip()
                entry_date = f"{entry_year}-09-01" if re.fullmatch(r"\d{4}", entry_year) and entry_year != "0000" else today

            mentor: dict[str, Any] | None = None
            if m_code and m_code in mentor_by_num:
                mentor = mentor_by_num[m_code]
            elif m_name:
                same_scope = [
                    m for m in mentors
                    if str(m["name"]).strip() == m_name
                    and m["college"] == s["college"]
                    and m["major"] == s["major"]
                ]
                if len(same_scope) == 1:
                    mentor = same_scope[0]
                else:
                    any_name = [m for m in mentors if str(m["name"]).strip() == m_name]
                    if len(any_name) == 1:
                        mentor = any_name[0]

            if mentor is None:
                reason = (
                    "学生基础档案未填写导师标识或姓名"
                    if not (m_code or m_name)
                    else f"档案中导师（{m_code or m_name}）尚未录入「导师名录」"
                )
                unmatched.append({
                    "student_id": sid,
                    "student_number": s["student_number"],
                    "student_name": s["name"],
                    "college": s["college"],
                    "major": s["major"],
                    "reason": reason,
                })
                continue

            gid = mentor_default_group.get(int(mentor["id"]))
            group = group_by_id.get(gid) if gid else None
            same_major: list[dict[str, Any]] = []
            same_college: list[dict[str, Any]] = []
            if group is None:
                same_major = [
                    g for g in groups
                    if g["college"] == mentor["college"] and g["major"] == mentor["major"]
                ]
                same_college = [g for g in groups if g["college"] == mentor["college"]]
                if len(same_major) == 1:
                    group = same_major[0]
                elif not same_major and len(same_college) == 1:
                    group = same_college[0]

            if group is None:
                if len(same_major) > 1:
                    reason = f"已找到导师 {mentor['name']}，但同专业存在多个候选课题组（{len(same_major)} 个），请人工选择"
                elif len(same_college) > 1:
                    reason = f"已找到导师 {mentor['name']}，但同学院存在多个候选课题组（{len(same_college)} 个），请人工选择"
                else:
                    reason = f"已找到导师 {mentor['name']}，但同学院暂无可用课题组"
                unmatched.append({
                    "student_id": sid,
                    "student_number": s["student_number"],
                    "student_name": s["name"],
                    "college": s["college"],
                    "major": s["major"],
                    "reason": reason,
                })
                continue

            if (sid, mentor["id"], group["id"]) in scheduled:
                unmatched.append({**student, "reason": "该导师与课题组已有尚未生效的指导关系，请人工核对"})
                continue
            if entry_date <= last_ended.get(sid, ""):
                entry_date = today

            matched.append({
                "student_id": sid,
                "student_number": s["student_number"],
                "student_name": s["name"],
                "mentor_id": int(mentor["id"]),
                "mentor_number": mentor["mentor_number"],
                "mentor_name": mentor["name"],
                "group_id": int(group["id"]),
                "group_number": group["group_number"],
                "group_name": group["name"],
                "start_date": entry_date,
            })
        return matched, unmatched

    @app.get("/api/mentor-groups/auto-match/preview")
    def auto_match_preview(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            matched, unmatched = _compute_auto_matches(db, actor["id"])
            return {"matched": matched, "unmatched": unmatched, "unassigned_total": len(matched) + len(unmatched)}

    @app.post("/api/mentor-groups/auto-match/apply")
    def auto_match_apply(request: Request, body: AutoMatchApplyInput | None = None) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            matched, unmatched = _compute_auto_matches(db, actor["id"])
            created = 0
            skipped: list[dict[str, Any]] = []
            eligible = {item["student_id"] for item in matched + unmatched}
            items = matched if body is None or body.items is None else body.items
            for item in items:
                try:
                    candidate = RelationInput(
                        student_id=item.get("student_id"),
                        mentor_id=item.get("mentor_id"),
                        group_id=item.get("group_id"),
                        start_date=item.get("start_date"),
                        source_department="智能自动关联",
                        reason="依据学生基础档案导师信息自动匹配关联",
                    )
                    if candidate.student_id not in eligible:
                        raise HTTPException(409, "学生已绑定指导关系或无权查看")
                    if not relation_allowed(db, actor["id"], "view", candidate.model_dump()):
                        raise HTTPException(403, "无权查看所选导师或课题组的指导关系")
                    save_relation(db, actor["id"], candidate, sync=False)
                    eligible.remove(candidate.student_id)
                    created += 1
                except ValidationError:
                    skipped.append({"student_id": item.get("student_id"), "reason": "指导关系字段或日期无效"})
                except HTTPException as exc:
                    skipped.append({"student_id": item.get("student_id"), "reason": str(exc.detail)})
            if created:
                sync_person_accounts(db, actor["id"])
            return {
                "created": created,
                "skipped": skipped,
                "unmatched": unmatched,
            }
