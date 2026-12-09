"""Security hardening regressions: upload auth-first + size limits, origin config,
model-output recheck (TOCTOU), feedback audit trail, scope-change confirmation gate."""
import json
from pathlib import Path

import pytest
from aqp.accounts import create_user
from aqp.app import create_app
from aqp.store import connection
from aqp.triclass_model import _extract_cohort
from fastapi.testclient import TestClient
from test_accounts import client as client_fixture  # noqa: F401
from test_accounts import login_admin
from test_boundary_conditions import _demo_login
from test_boundary_conditions import demo_db as demo_db_fixture  # noqa: F401

BIG = b"a" * (10 * 1024 * 1024 + 100)


def test_upload_endpoints_reject_unauthenticated_before_parsing(tmp_path: Path) -> None:
    browser = TestClient(create_app(tmp_path / "uploads.sqlite3"))
    for url in (
        "/api/import-wizard/students",
        "/api/import-wizard/mentors",
        "/api/journal-knowledge/import",
    ):
        response = browser.post(
            url, files={"file": ("data.csv", b"a,b\n1,2\n", "text/csv")}
        )
        assert response.status_code == 401, (url, response.status_code)
    preview = browser.post(
        "/api/patents/preview",
        data={"source_department": "合成培养办"},
        files={"file": ("data.xlsx", b"not-a-workbook", "application/octet-stream")},
    )
    assert preview.status_code == 401


def test_upload_size_and_row_limits_rejected(client: TestClient) -> None:
    headers = login_admin(client)
    for url in ("/api/import-wizard/students", "/api/journal-knowledge/import"):
        response = client.post(
            url, headers=headers, files={"file": ("big.csv", BIG, "text/csv")}
        )
        assert response.status_code == 413, (url, response.status_code)
    assessment = client.post(
        "/api/external-assessments/import/preview",
        headers=headers,
        files={"file": ("big.xlsx", BIG, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert assessment.status_code == 413
    many_rows = "学号\n" + "".join(f"2026{i:06d}\n" for i in range(20001))
    response = client.post(
        "/api/import-wizard/students",
        headers=headers,
        files={"file": ("rows.csv", many_rows.encode("utf-8"), "text/csv")},
    )
    assert response.status_code == 422
    oversized = client.post(
        "/api/import-wizard/students",
        headers={**headers, "Content-Length": str(26 * 1024 * 1024)},
        content=b"",
    )
    assert oversized.status_code == 413


def test_allowed_origins_env_permits_reverse_proxy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AQP_ALLOWED_ORIGINS", "https://portal.example.edu")
    browser = TestClient(create_app(tmp_path / "origin.sqlite3"))
    payload = {"username": "ghost-user", "password": "Synthetic-unknown-pass1!"}
    denied = browser.post(
        "/api/login", json=payload, headers={"Origin": "https://evil.example.com"}
    )
    assert denied.status_code == 403
    allowed = browser.post(
        "/api/login", json=payload, headers={"Origin": "https://portal.example.edu"}
    )
    assert allowed.status_code == 401


def test_explanation_recheck_discards_output_when_access_revoked(
    demo_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    database, _admin, student_ids = demo_db
    demo, headers = _demo_login(database)
    sid = student_ids[0]

    def fake_invoke(_path: str, _purpose: str, _prompt: str, **_kwargs: object) -> str:
        # 模拟模型生成期间学籍停用、授权失效。
        with connection(database) as db:
            db.execute("UPDATE students SET active=0 WHERE id=?", (sid,))
            db.commit()
        return "1. 综合定档与同届定位：合成\n2. 四维得分拆解与贡献：合成\n3. 核心优势与代表成果：合成\n4. 短板风险与分歧核查：合成\n5. 分阶段导师指导清单：合成"

    monkeypatch.setattr("aqp.evaluation.invoke_model", fake_invoke)
    response = demo.post(
        f"/api/students/{sid}/stage-evaluation/explanation", headers=headers
    )
    assert response.status_code == 403
    with connection(database) as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM stage_explanations WHERE student_id=?", (sid,)
            ).fetchone()[0]
            == 0
        )


def test_llm_classify_recheck_and_name_masking(
    demo_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    database, admin, _student_ids = demo_db
    demo, headers = _demo_login(database)
    with connection(database) as db:
        cohort = _extract_cohort(db, admin)
    assert cohort, "demo 库应包含阶段评价样本"
    sid = cohort[0]["student_id"]

    def revoke_invoke(_path: str, _purpose: str, _prompt: str, **_kwargs: object) -> str:
        with connection(database) as db:
            db.execute("UPDATE students SET active=0 WHERE id=?", (sid,))
            db.commit()
        return '{"label": "拔尖学生", "confidence": "高", "reason": "合成"}'

    monkeypatch.setattr("aqp.triclass_model.invoke_model", revoke_invoke)
    response = demo.post(
        f"/api/triclass/llm-classify/{sid}", headers=headers, json={"custom_prompt": ""}
    )
    assert response.status_code == 403
    with connection(database) as db:
        assert (
            db.execute(
                "SELECT COUNT(*) FROM triclass_llm_results WHERE student_id=?", (sid,)
            ).fetchone()[0]
            == 0
        )

    with connection(database) as db:
        db.execute("UPDATE students SET active=1 WHERE id=?", (sid,))
        db.commit()
        row = db.execute(
            "SELECT research_id, name FROM students WHERE id=?", (sid,)
        ).fetchone()

    def ok_invoke(_path: str, _purpose: str, _prompt: str, **_kwargs: object) -> str:
        return '{"label": "拔尖学生", "confidence": "高", "reason": "合成"}'

    monkeypatch.setattr("aqp.triclass_model.invoke_model", ok_invoke)
    response = demo.post(
        f"/api/triclass/llm-classify/{sid}", headers=headers, json={"custom_prompt": ""}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == row["research_id"]
    assert body["name"] != row["name"]


def test_feedback_writes_leave_audit_trail(demo_db) -> None:
    database, _admin, student_ids = demo_db
    with connection(database) as db:
        student = db.execute(
            "SELECT id FROM students WHERE id=?", (student_ids[0],)
        ).fetchone()
        uid = create_user(
            db, "stu-feedback-01", "Synthetic-student-pass1!", ["student"]
        )
        db.execute(
            "UPDATE users SET student_id=? WHERE id=?", (student["id"], uid)
        )
        db.commit()
    portal = TestClient(create_app(database))
    login = portal.post(
        "/api/login",
        json={"username": "stu-feedback-01", "password": "Synthetic-student-pass1!"},
    )
    assert login.status_code == 200, login.text
    submitted = portal.post(
        "/api/student/me/feedback",
        headers={"X-CSRF-Token": login.json()["csrf_token"]},
        json={"message": "成绩登记存在异议"},
    )
    assert submitted.status_code == 200, submitted.text
    feedback_id = submitted.json()["id"]
    demo, admin_headers = _demo_login(database)
    handled = demo.patch(
        f"/api/feedback/{feedback_id}",
        headers=admin_headers,
        json={"reply": "已核实并更正"},
    )
    assert handled.status_code == 200, handled.text
    with connection(database) as db:
        actions = [
            r[0]
            for r in db.execute(
                "SELECT action FROM audit WHERE action LIKE 'student_feedback%' ORDER BY id"
            )
        ]
    assert actions == ["student_feedback.submit", "student_feedback.handle"]


def test_scope_change_requires_identity_confirmation(demo_db) -> None:
    from aqp.students import BASIC_OPTIONAL, BASIC_REQUIRED

    database, _admin, student_ids = demo_db
    demo, headers = _demo_login(database)
    sid = student_ids[0]
    with connection(database) as db:
        row = db.execute(
            "SELECT payload, version FROM students WHERE id=?", (sid,)
        ).fetchone()
    payload = json.loads(row["payload"])
    data = {k: payload.get(k, "") for k in BASIC_REQUIRED + BASIC_OPTIONAL}
    data["专业"] = "迁移后专业"
    denied = demo.post(
        f"/api/records/basic/{sid}/preview",
        headers=headers,
        json={
            "expected_version": row["version"],
            "identity_confirmed": False,
            "reason": "学院调整",
            "data": data,
        },
    )
    assert denied.status_code == 409, denied.text
    confirmed = demo.post(
        f"/api/records/basic/{sid}/preview",
        headers=headers,
        json={
            "expected_version": row["version"],
            "identity_confirmed": True,
            "reason": "学院调整文件",
            "data": data,
        },
    )
    assert confirmed.status_code == 200, confirmed.text


def test_stage_explanation_requires_current_evaluation_facts(demo_db, monkeypatch):
    database, _, students = demo_db
    demo, headers = _demo_login(database)
    sid = students[0]

    def update_score(*_args, **_kwargs):
        with connection(database) as db:
            db.execute(
                "UPDATE stage_simulation_students SET progress_score=10 WHERE student_id=?",
                (sid,),
            )
        return "review based on the previous score"

    monkeypatch.setattr("aqp.evaluation.invoke_model", update_score)
    response = demo.post(f"/api/students/{sid}/stage-evaluation/explanation?force=true", headers=headers)
    assert response.status_code == 409
    with connection(database) as db:
        assert db.execute(
            "SELECT COUNT(*) FROM stage_explanations WHERE explanation=?",
            ("review based on the previous score",),
        ).fetchone()[0] == 0


def test_dossier_uses_only_current_review(demo_db, monkeypatch):
    from io import BytesIO

    from docx import Document

    database, _, students = demo_db
    demo, headers = _demo_login(database)
    sid = students[0]
    url = f"/api/students/{sid}/stage-evaluation"
    marker = "review of original evaluation"
    monkeypatch.setattr("aqp.evaluation.invoke_model", lambda *_args, **_kwargs: marker)
    assert demo.post(f"{url}/explanation?force=true", headers=headers).status_code == 200

    def document_text():
        response = demo.get(f"{url}/dossier")
        assert response.status_code == 200
        return "\n".join(p.text for p in Document(BytesIO(response.content)).paragraphs)

    assert marker in document_text()
    with connection(database) as db:
        db.execute("UPDATE stage_simulation_students SET progress_score=10 WHERE student_id=?", (sid,))
    assert marker not in document_text()
