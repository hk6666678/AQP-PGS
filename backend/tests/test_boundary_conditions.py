"""Boundary regression tests: empty DB, 0.0-vs-None, input limits, export params, non-admin access."""
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from aqp.accounts import create_user
from aqp.app import create_app
from aqp.store import connection, migrate
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from test_accounts import client, login_admin  # noqa: F401

ADMIN_PASSWORD = "Synthetic-boundary-pass1!"
MEMBER_PASSWORD = "Synthetic-member-pass1!"


@pytest.fixture
def demo_db(tmp_path: Path) -> tuple[Path, int, list[int]]:
    database = tmp_path / "aqp.sqlite3"
    with ZipFile(Path(__file__).resolve().parents[2] / "demo/aqp-demo.zip") as archive:
        database.write_bytes(archive.read("aqp.sqlite3"))
    migrate(database)
    with connection(database) as db:
        admin = create_user(db, "boundary-admin", ADMIN_PASSWORD, ["platform_admin"])
        db.execute("UPDATE users SET school_full=1,school_view=1 WHERE id=?", (admin,))
        db.commit()
        student_ids = [int(r[0]) for r in db.execute("SELECT id FROM students ORDER BY id")]
    return database, admin, student_ids


def _demo_login(database: Path) -> tuple[TestClient, dict[str, str]]:
    demo = TestClient(create_app(database))
    login = demo.post("/api/login", json={"username": "boundary-admin", "password": ADMIN_PASSWORD})
    assert login.status_code == 200, login.text
    return demo, {"X-CSRF-Token": login.json()["csrf_token"]}


def _insert_course(db, student_id: int, student_number: str, code: str, payload: dict,
                   uploaded_by: int, term: str = "2024-2025-1") -> None:
    source = int(db.execute(
        "INSERT INTO import_rows(batch_id,sheet,row_number,raw_json,normalized_json,state) VALUES (?,?,?,?,?,?)",
        (_course_batch(db, uploaded_by), "Sheet1", 1, "{}", "{}", "confirmed"),
    ).lastrowid)
    db.execute(
        """INSERT INTO course_records(student_number,course_code,term,attempt,student_id,payload,state,source_row_id)
           VALUES (?,?,?,?,?,?,?,?)""",
        (student_number, code, term, 1, student_id, json.dumps(payload, ensure_ascii=False), "linked", source),
    )


def _course_batch(db, uploaded_by: int) -> int:
    row = db.execute("SELECT id FROM import_batches WHERE category='courses' LIMIT 1").fetchone()
    if row is not None:
        return int(row[0])
    return int(db.execute(
        """INSERT INTO import_batches(category,template_version,source_department,filename,file_hash,
                                      original_file,uploaded_by,created_at)
           VALUES (?,?,?,?,?,?,?,?)""",
        ("courses", "v1", "合成", "courses.xlsx", "hash", b"x", uploaded_by, 0),
    ).lastrowid)


# ---------------------------------------------------------------------------
# Empty database: read endpoints degrade gracefully, training refuses
# ---------------------------------------------------------------------------


def grant_triclass_export(client, headers):
    user = client.get("/api/me").json()["user"]
    response = client.put(f"/api/users/{user['id']}/grants", headers=headers, json={
        "expected_version": user["version"], "request_id": "boundary-triclass-export",
        "grants": [{"category": "talent_evaluation", "operation": "export", "college": "测试学院"}],
    })
    assert response.status_code == 200


def test_empty_database_returns_graceful_boundaries(client):  # noqa: F811
    headers = login_admin(client)

    train = client.post("/api/triclass/train", headers=headers, json={})
    assert train.status_code == 400
    assert "不足" in train.json()["detail"]

    assert client.get("/api/triclass/export.xlsx").status_code == 403
    grant_triclass_export(client, headers)
    export = client.get("/api/triclass/export.xlsx")
    assert export.status_code == 200
    sheet = load_workbook(io.BytesIO(export.content)).active
    header = [cell.value for cell in sheet[1]]
    assert "学号" in header and "自训练小模型" in header
    assert sheet.max_row == 1

    results = client.get("/api/triclass/llm-results")
    assert results.status_code == 200
    assert results.json() == {"items": {}}

    search = client.get("/api/knowledge/search", params={"q": "qzzz9527xyz"})
    assert search.status_code == 200
    assert search.json() == {"query": "qzzz9527xyz", "items": [], "total": 0}

    assert client.get("/api/process-insights/students/1").status_code == 404


# ---------------------------------------------------------------------------
# Knowledge document input limits
# ---------------------------------------------------------------------------


def test_knowledge_document_input_boundaries(client):  # noqa: F811
    headers = login_admin(client)

    def post(data: dict | None = None, files: dict | None = None):
        payload = {"title": "边界测试文档", "category": "评审标准", "source": "测试来源", "content": "知识正文"}
        payload.update(data or {})
        return client.post("/api/knowledge/documents", headers=headers, data=payload, files=files)

    assert post({"title": "   "}).status_code == 400
    assert post({"title": "长" * 201}).status_code == 400
    assert post({"category": "分" * 101}).status_code == 400
    assert post({"source": "来" * 101}).status_code == 400
    assert post({"content": ""}).status_code == 400
    assert post({"content": "x" * 200_001}).status_code == 400

    corrupt = post(
        {"content": ""},
        files={"file": ("bad.docx", b"not-a-real-docx", "application/octet-stream")},
    )
    assert corrupt.status_code == 400
    oversized = post(files={"file": ("big.txt", b"x" * 2_000_001, "text/plain")})
    assert oversized.status_code == 400

    created = post()
    assert created.status_code == 201, created.text
    doc_id = created.json()["id"]
    assert created.json()["title"] == "边界测试文档"
    assert client.delete(f"/api/knowledge/documents/{doc_id}", headers=headers).status_code == 204


# ---------------------------------------------------------------------------
# Triclass request/query parameter validation
# ---------------------------------------------------------------------------


def test_triclass_request_and_export_param_validation(client):  # noqa: F811
    headers = login_admin(client)

    long_prompt = client.post(
        "/api/triclass/llm-classify/1", headers=headers, json={"custom_prompt": "x" * 1201}
    )
    assert long_prompt.status_code == 422
    for body in (
        {"algorithm": "bogus"},
        {"train_ratio": 0.3},
        {"train_ratio": 0.9},
        {"seed": 0},
        {"seed": 10000},
        {"unknown_field": 1},
    ):
        assert client.post("/api/triclass/train", headers=headers, json=body).status_code == 422, body

    for params in (
        {"algorithm": "bogus"},
        {"train_ratio": 0.3},
        {"train_ratio": 0.9},
        {"seed": 0},
        {"seed": 10000},
    ):
        assert client.get("/api/triclass/export.xlsx", params=params).status_code == 422, params

    grant_triclass_export(client, headers)
    ok = client.get(
        "/api/triclass/export.xlsx",
        params={"algorithm": "decision_tree", "train_ratio": 0.85, "seed": 7},
    )
    assert ok.status_code == 200


# ---------------------------------------------------------------------------
# Non-admin accounts cannot mutate knowledge bases
# ---------------------------------------------------------------------------


def test_non_admin_cannot_mutate_knowledge_or_journals(client, tmp_path):  # noqa: F811
    headers = login_admin(client)
    doc = client.post(
        "/api/knowledge/documents", headers=headers, data={"title": "权限测试文档", "content": "正文"}
    )
    assert doc.status_code == 201, doc.text
    journal = client.post("/api/journal-knowledge", headers=headers, json={"name": "权限测试期刊"})
    assert journal.status_code in (200, 201), journal.text
    journal_id = journal.json()["id"]

    with connection(tmp_path / "accounts.sqlite3") as db:
        create_user(db, "boundary-member", MEMBER_PASSWORD, ["college_analyst"])
        db.commit()
    member = TestClient(client.app)
    login = member.post("/api/login", json={"username": "boundary-member", "password": MEMBER_PASSWORD})
    assert login.status_code == 200, login.text
    member_headers = {"X-CSRF-Token": login.json()["csrf_token"]}

    assert member.post(
        "/api/knowledge/documents", headers=member_headers, data={"title": "越权文档", "content": "正文"}
    ).status_code == 403
    assert member.delete(f"/api/knowledge/documents/{doc.json()['id']}", headers=member_headers).status_code == 403
    assert member.post("/api/journal-knowledge", headers=member_headers, json={"name": "越权期刊"}).status_code == 403
    assert member.delete(f"/api/journal-knowledge/{journal_id}", headers=member_headers).status_code == 403

    assert client.delete(f"/api/knowledge/documents/{doc.json()['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/journal-knowledge/{journal_id}", headers=headers).status_code == 204


# ---------------------------------------------------------------------------
# Triclass export must reflect the page-selected algorithm/params
# ---------------------------------------------------------------------------


def test_triclass_export_labels_match_training_params(demo_db):
    database, _, _ = demo_db
    demo, headers = _demo_login(database)
    for body, params in (
        ({}, {}),
        ({"algorithm": "decision_tree", "train_ratio": 0.85, "seed": 7},
         {"algorithm": "decision_tree", "train_ratio": 0.85, "seed": 7}),
    ):
        train = demo.post("/api/triclass/train", headers=headers, json=body)
        assert train.status_code == 200, train.text
        expected = {
            str(p["student_number"]): str(p["model_label"])
            for p in train.json()["predictions"]
        }
        assert expected

        export = demo.get("/api/triclass/export.xlsx", params=params)
        assert export.status_code == 200
        sheet = load_workbook(io.BytesIO(export.content)).active
        header = [cell.value for cell in sheet[1]]
        number_col = header.index("学号")
        label_col = header.index("自训练小模型")
        actual = {}
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if row[number_col] is None:
                continue
            actual[str(row[number_col])] = str(row[label_col])
        assert actual == expected, (body, params)


# ---------------------------------------------------------------------------
# Process insights: 0.0 vs None, missing fields, NULL/garbage dates
# ---------------------------------------------------------------------------


def test_process_insights_zero_mean_missing_fields_and_bad_dates(demo_db):
    database, admin, student_ids = demo_db
    demo, _ = _demo_login(database)
    sid = student_ids[0]
    number = None
    entry_year = 0
    with connection(database) as db:
        row = db.execute("SELECT student_number, entry_year FROM students WHERE id=?", (sid,)).fetchone()
        number, entry_year = str(row[0]), int(row[1])
        db.execute("DELETE FROM course_records WHERE student_id=?", (sid,))
        _insert_course(db, sid, number, "C-ZERO", {"课程名称": "零分课", "原始成绩": 0}, admin)
        db.commit()

    timeline = demo.get(f"/api/process-insights/students/{sid}")
    assert timeline.status_code == 200, timeline.text
    course_events = [e["title"] for e in timeline.json()["timeline"] if e["type"] == "课程修读"]
    assert course_events == ["累计修读 1 门课程，均分 0.0"]

    with connection(database) as db:
        db.execute("UPDATE course_records SET payload=? WHERE student_id=?",
                   (json.dumps({"课程名称": "无成绩课"}, ensure_ascii=False), sid))
        db.commit()
    timeline = demo.get(f"/api/process-insights/students/{sid}")
    assert timeline.status_code == 200
    course_events = [e["title"] for e in timeline.json()["timeline"] if e["type"] == "课程修读"]
    assert course_events == ["累计修读 1 门课程"]

    with connection(database) as db:
        db.execute("UPDATE course_records SET payload='not-json', term='' WHERE student_id=?", (sid,))
        db.commit()
    response = demo.get(f"/api/process-insights/students/{sid}")
    assert response.status_code == 200, response.text
    events = [e for e in response.json()["timeline"] if e["type"] == "课程修读"]
    assert events and events[0]["date"] == f"{entry_year + 1}-01"

    with connection(database) as db:
        db.execute("UPDATE students SET entry_year='20X4' WHERE id=?", (sid,))
        db.commit()
    response = demo.get(f"/api/process-insights/students/{sid}")
    assert response.status_code == 200
    assert response.json()["timeline"][0]["date"] == ""
    events = [e for e in response.json()["timeline"] if e["type"] == "课程修读"]
    assert events and events[0]["date"] == ""


def test_security_headers_and_configurable_trusted_hosts(tmp_path: Path, monkeypatch) -> None:
    from aqp.app import create_app

    browser = TestClient(create_app(tmp_path / "hosts.sqlite3"))
    rejected = browser.get("/api/me", headers={"Host": "review.example.edu"})
    assert rejected.status_code == 400
    ok = browser.get("/api/me")
    assert ok.status_code == 401
    assert ok.headers["X-Content-Type-Options"] == "nosniff"
    assert ok.headers["X-Frame-Options"] == "DENY"
    assert ok.headers["Referrer-Policy"] == "no-referrer"
    assert ok.headers["Cache-Control"] == "no-store"

    monkeypatch.setenv("AQP_ALLOWED_HOSTS", "review.example.edu")
    extended = TestClient(create_app(tmp_path / "hosts2.sqlite3"))
    response = extended.get("/api/me", headers={"Host": "review.example.edu"})
    assert response.status_code == 401

@pytest.mark.parametrize("endpoint", ["import-wizard/students", "import-wizard/mentors", "journal-knowledge/import"])
def test_invalid_workbook_returns_input_error(client, endpoint):
    headers = login_admin(client)
    response = client.post(
        f"/api/{endpoint}", headers=headers,
        files={"file": ("notes.xlsx", b"ordinary text", "application/octet-stream")},
    )
    assert response.status_code == 422
    assert "Excel" in response.json()["detail"]
