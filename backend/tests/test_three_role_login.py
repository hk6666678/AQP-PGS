import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from aqp.app import create_app
from aqp.store import connection
from fastapi.testclient import TestClient

COLLEGE = "计算机科学与技术学院"
MAJOR = "计算机科学与技术"
STUDENT_A_NUMBER = "2024100001"
STUDENT_B_NUMBER = "2024100002"
MENTOR_NUMBER = "T2024001"
DATABASE_NAME = "three-roles.sqlite3"


def student_payload(number: str, name: str) -> str:
    return json.dumps(
        {
            "学号": number,
            "姓名": name,
            "所属学院": COLLEGE,
            "专业": MAJOR,
            "培养层次": "硕士",
            "入学年份": "2024",
        },
        ensure_ascii=False,
    )


def seed_people(db_path: Path) -> dict[str, int]:
    with connection(db_path) as db:
        cursor = db.execute(
            "INSERT INTO students(research_id,student_number,name,college,major,level,entry_year,payload) VALUES (?,?,?,?,?,?,?,?)",
            (
                "R-STUDENT-A",
                STUDENT_A_NUMBER,
                "甲同学",
                COLLEGE,
                MAJOR,
                "硕士",
                2024,
                student_payload(STUDENT_A_NUMBER, "甲同学"),
            ),
        )
        student_a = cursor.lastrowid
        cursor = db.execute(
            "INSERT INTO students(research_id,student_number,name,college,major,level,entry_year,payload) VALUES (?,?,?,?,?,?,?,?)",
            (
                "R-STUDENT-B",
                STUDENT_B_NUMBER,
                "乙同学",
                COLLEGE,
                MAJOR,
                "硕士",
                2024,
                student_payload(STUDENT_B_NUMBER, "乙同学"),
            ),
        )
        student_b = cursor.lastrowid
        cursor = db.execute(
            "INSERT INTO mentor_directory(mentor_number,name,college,major,version) VALUES (?,?,?,?,1)",
            (MENTOR_NUMBER, "丙导师", COLLEGE, MAJOR),
        )
        mentor = cursor.lastrowid
        cursor = db.execute(
            "INSERT INTO research_groups(group_number,name,college,major,version) VALUES (?,?,?,?,1)",
            ("RG-TEST", "测试课题组", COLLEGE, MAJOR),
        )
        group = cursor.lastrowid
        db.execute(
            "INSERT INTO mentor_group_relations(student_id,mentor_id,group_id,start_date,source_department) VALUES (?,?,?,?,'培养办')",
            (student_a, mentor, group, "2024-09-01"),
        )
        return {"student_a": student_a, "student_b": student_b, "mentor": mentor}


def seed_student_records(db_path: Path, student_a: int) -> None:
    with connection(db_path) as db:
        cursor = db.execute(
            "INSERT INTO import_batches(category,template_version,source_department,filename,file_hash,original_file,uploaded_by,created_at) VALUES ('courses','v1','培养办','seed.xlsx','hash',?,1,0)",
            (b"",),
        )
        course_source_row = _insert_import_row(db, cursor.lastrowid, student_a, "linked")
        db.execute(
            "INSERT INTO course_records(student_number,course_code,term,attempt,student_id,payload,state,source_row_id) VALUES (?,?,?,?,?,?,?,?)",
            (
                STUDENT_A_NUMBER,
                "CS101",
                "2024-秋",
                1,
                student_a,
                student_payload(STUDENT_A_NUMBER, "甲同学"),
                "linked",
                course_source_row,
            ),
        )
        cursor = db.execute(
            "INSERT INTO import_batches(category,template_version,source_department,filename,file_hash,original_file,uploaded_by,created_at) VALUES ('topic','v1','培养办','seed2.xlsx','hash2',?,1,0)",
            (b"",),
        )
        milestone_source_row = _insert_import_row(db, cursor.lastrowid, student_a, "imported")
        db.execute(
            "INSERT INTO milestone_records(category,student_number,assessment_batch,student_id,payload,source_row_id) VALUES (?,?,?,?,?,?)",
            (
                "topic",
                STUDENT_A_NUMBER,
                "2024-04",
                student_a,
                json.dumps(
                    {
                        "计划日期": "2024-04-10",
                        "实际日期": "2024-04-15",
                        "完成状态": "已完成",
                        "业务通过结果": "通过",
                    },
                    ensure_ascii=False,
                ),
                milestone_source_row,
            ),
        )
        db.execute(
            "INSERT INTO research_outputs(business_key,payload,active) VALUES (?,?,1)",
            (
                "RP-SEED-1",
                json.dumps(
                    {
                        "title": "示例论文题目",
                        "发表年份": "2025-03-01",
                        "participants": [
                            {
                                "student_number": STUDENT_A_NUMBER,
                                "name": "甲同学", "college": COLLEGE, "major": MAJOR,
                                "role": "第一作者",
                                "status": "已核定",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        cursor = db.execute(
            "INSERT INTO paper_versions(student_id,version,title,level,discipline,year,relative_path,sha256,original_filename,size,covered_student_ids,uploaded_by,created_at,status) VALUES (?,1,'示例学位论文','硕士',?,'2025','seed/paper.pdf','sha','paper.pdf',10,?,1,0,'ready')",
            (student_a, MAJOR, json.dumps([student_a])),
        )
        paper = cursor.lastrowid
        db.execute(
            "INSERT INTO external_assessments(category,paper_version_id,batch,anonymous_code,template_version,scores,comment,source,recorded_by) VALUES ('blind',?,'2024-12','A1','simulation-v1',?,?,?,1)",
            (
                paper,
                json.dumps({"quality": 82}, ensure_ascii=False),
                "盲审修改建议样例：请补充消融实验",
                "学位办",
            ),
        )
        db.execute(
            "INSERT INTO paper_thesis_reviews(version_id,rubric_version,actor_id,created_at,status,source,model,model_config_version,parser_config,overall_score,summary,result) VALUES (?,'thesis-demo-v1',1,0,'completed','seed','seed-model',1,'{}',84.5,?,?)",
            (
                paper,
                "论文结构完整，建议补充实验分析",
                json.dumps(
                    {
                        "items": [
                            {"name": "研究方法与论证", "suggestion": "补充对照实验"}
                        ],
                        "reviewer_id": 999,
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        db.execute(
            "INSERT INTO stage_evaluation_publications(student_id,cycle,version,mode,caliber,rule_version,published_by,snapshot) "
            "VALUES (?,'2024',1,'formal','正式','v1','test',json_object('thesis_review_id',last_insert_rowid()))",
            (student_a,),
        )
        db.execute(
            "INSERT INTO stage_simulation_students(student_id,cycle,stage,progress_score,thesis_score) VALUES (?,'2024–2025','培养中期',80,NULL)",
            (student_a,),
        )
        db.execute(
            "INSERT INTO simulation_stage_reviews(student_id,cycle,decision,reason,reviewer_id,reviewer,snapshot) VALUES (?,'2024–2025','拔尖学生','内部复核理由-勿外泄',1,'内部专家','{}')",
            (student_a,),
        )


def _insert_import_row(
    db: sqlite3.Connection, batch_id: int, student_id: int, state: str
) -> int:
    cursor = db.execute(
        "INSERT INTO import_rows(batch_id,sheet,row_number,raw_json,normalized_json,state,student_id) VALUES (?,?,?,?,?,?,?)",
        (batch_id, "Sheet1", 1, "{}", "{}", state, student_id),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    database = tmp_path / DATABASE_NAME
    result = subprocess.run(
        [sys.executable, "-m", "aqp.cli", "bootstrap", "--username", "trial-admin"],
        input="Synthetic-password-123!\nSynthetic-password-123!\n",
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=15,
        check=False,
        env={**os.environ, "AQP_DB": str(database), "PYTHONPATH": "backend"},
    )
    assert result.returncode == 0, result.stderr
    ids = seed_people(database)
    seed_student_records(database, ids["student_a"])
    return TestClient(create_app(database))


def login(
    client: TestClient, username: str, password: str
) -> tuple[dict[str, object], dict[str, str]]:
    response = client.post(
        "/api/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return body["user"], {"X-CSRF-Token": body["csrf_token"]}


def change_password(
    client: TestClient, headers: dict[str, str], old: str, new: str
) -> int:
    response = client.post(
        "/api/change-password",
        headers=headers,
        json={"old_password": old, "new_password": new},
    )
    return response.status_code


def test_student_login_with_number_and_forced_password_change(
    client: TestClient,
) -> None:
    other = TestClient(client.app)
    login(other, STUDENT_A_NUMBER, "100001")
    user, headers = login(client, STUDENT_A_NUMBER, "100001")
    assert user["roles"] == ["student"]
    assert user["must_change_password"] is True
    assert client.get("/api/student/me/portal").status_code == 403

    assert change_password(client, headers, "wrong-initial", "Synthetic-pass-2026!") == 403
    assert change_password(client, headers, "100001", "short") == 422
    assert change_password(client, headers, "100001", "100001") == 422
    assert change_password(client, headers, "100001", "Synthetic-pass-2026!") == 200

    assert other.get("/api/me").status_code == 401
    assert client.get("/api/student/me/portal").status_code == 200
    assert client.get("/api/me").json()["user"]["must_change_password"] is False

    assert client.post("/api/logout", headers=headers).status_code == 204
    assert client.post(
        "/api/login", json={"username": STUDENT_A_NUMBER, "password": "100001"}
    ).status_code == 401
    user, _ = login(client, STUDENT_A_NUMBER, "Synthetic-pass-2026!")
    assert user["must_change_password"] is False


def test_student_portal_is_self_only_and_hides_internal_labels(
    client: TestClient, tmp_path: Path
) -> None:
    with connection(tmp_path / DATABASE_NAME) as db:
        student_b = db.execute(
            "SELECT id FROM students WHERE student_number=?", (STUDENT_B_NUMBER,)
        ).fetchone()["id"]
    _, headers = login(client, STUDENT_A_NUMBER, "100001")
    assert change_password(client, headers, "100001", "Synthetic-pass-2026!") == 200

    portal = client.get("/api/student/me/portal")
    assert portal.status_code == 200
    body = portal.json()
    text = json.dumps(body, ensure_ascii=False)
    assert body["student"]["student_number"] == STUDENT_A_NUMBER
    assert body["courses"]["count"] == 1
    assert body["milestones"]["topic"][0]["overdue"] is True
    assert not body["milestone_alerts"]
    assert body["research_outputs"]["research_papers"][0]["title"] == "示例论文题目"
    papers = body["thesis"]["papers"]
    assert papers[0]["blind_reviews"][0]["comment"] == "盲审修改建议样例：请补充消融实验"
    assert (
        papers[0]["thesis_review"]["result"]["items"][0]["suggestion"]
        == "补充对照实验"
    )
    assert body["suggestions"]
    for forbidden in ("拔尖", "预警", "内部复核理由-勿外泄", "乙同学", "reviewer", "tier"):
        assert forbidden not in text, forbidden
    assert '"total"' not in text

    assert client.get("/api/students").status_code == 403
    assert client.get(f"/api/reports/students/{student_b}").status_code in (403, 404)


def test_mentor_scope_follows_group_relations(
    client: TestClient, tmp_path: Path
) -> None:
    user, headers = login(client, MENTOR_NUMBER, "024001")
    assert user["roles"] == ["mentor"]
    assert change_password(client, headers, "024001", "Synthetic-pass-2026!") == 200

    listing = client.get("/api/students").json()
    assert {item.get("name") for item in listing["items"]} == {"甲同学"}

    with connection(tmp_path / DATABASE_NAME) as db:
        db.execute("UPDATE mentor_group_relations SET end_date='2024-10-01'")
    assert client.get("/api/students").status_code == 403


def test_admin_login_stays_full_scope(client: TestClient) -> None:
    user, headers = login(client, "trial-admin", "Synthetic-password-123!")
    assert user["must_change_password"] is False
    assert client.get("/api/users", headers=headers).status_code == 200
    grants = [
        {"category": "basic", "operation": op, "college": COLLEGE, "major": MAJOR}
        for op in ("view", "identity")
    ]
    assigned = client.put(
        f"/api/users/{user['id']}/grants",
        headers=headers,
        json={
            "expected_version": user["version"],
            "request_id": "admin-grants-000000000001",
            "grants": grants,
        },
    )
    assert assigned.status_code == 200
    listing = client.get("/api/students").json()
    assert {item.get("name") for item in listing["items"]} == {"甲同学", "乙同学"}


def test_feedback_scope_and_password_reset(client: TestClient, tmp_path: Path) -> None:
    user, sh = login(client, STUDENT_A_NUMBER, "100001")
    assert change_password(client, sh, "100001", "Synthetic-pass-2026!") == 200
    endpoint = f"/api/users/{user['id']}/reset-password"
    created = client.post("/api/student/me/feedback", headers=sh, json={"message": "课程记录需核实"})
    assert created.status_code == 200
    item = created.json()["id"]
    assert client.get("/api/feedback").status_code == 403
    staff = TestClient(client.app)
    _, mh = login(staff, MENTOR_NUMBER, "024001")
    assert change_password(staff, mh, "024001", "Synthetic-pass-2026!") == 200
    assert staff.get("/api/feedback").json()[0]["id"] == item
    assert staff.post(endpoint, headers=mh, json={}).status_code == 403
    assert staff.patch(f"/api/feedback/{item}", headers=mh, json={"reply": "已核实"}).status_code == 200
    assert client.get("/api/student/me/portal").json()["feedback"][0]["reply"] == "已核实"
    with connection(tmp_path / DATABASE_NAME) as db:
        db.execute("UPDATE mentor_group_relations SET start_date='2999-01-01'")
        db.execute("UPDATE course_records SET active=0")
    assert client.get("/api/student/me/portal").json()["courses"]["count"] == 0
    assert staff.get("/api/feedback").json() == []
    assert staff.get("/api/triclass/export.xlsx").status_code == 403
    assert staff.patch(f"/api/feedback/{item}", headers=mh, json={"reply": "修改"}).status_code == 404
    _, ah = login(staff, "trial-admin", "Synthetic-password-123!")
    for _ in range(10):
        assert client.post("/api/login", json={"username": STUDENT_A_NUMBER, "password": "wrong"}).status_code == 401
    assert client.post("/api/login", json={"username": STUDENT_A_NUMBER, "password": "wrong"}).status_code == 429
    assert staff.post(endpoint, headers=ah, json={}).status_code == 200
    assert client.get("/api/me").status_code == 401
    assert login(client, STUDENT_A_NUMBER, "100001")[0]["must_change_password"]
    assert staff.post(endpoint, headers=ah, json={"password": "Custom-reset-2026!"}).status_code == 200
    assert client.get("/api/me").status_code == 401
    assert login(client, STUDENT_A_NUMBER, "Custom-reset-2026!")[0]["must_change_password"]


def test_mentor_model_scope_and_role_removal(client: TestClient, tmp_path: Path) -> None:
    mentor, headers = login(client, MENTOR_NUMBER, "024001")
    assert change_password(client, headers, "024001", "Synthetic-pass-2026!") == 200
    with connection(tmp_path / DATABASE_NAME) as db:
        student = db.execute("SELECT id FROM students WHERE student_number=?", (STUDENT_A_NUMBER,)).fetchone()[0]
        db.execute("UPDATE mentor_group_relations SET student_id=(SELECT id FROM students WHERE student_number=?)", (STUDENT_B_NUMBER,))
    assert client.post(f"/api/triclass/llm-classify/{student}", headers=headers, json={}).status_code in (403, 404)
    assert client.get("/api/access/grants").json()
    with connection(tmp_path / DATABASE_NAME) as db:
        db.execute("UPDATE users SET roles=? WHERE id=?", (json.dumps(["college_analyst"]), mentor["id"]))
    assert client.get("/api/access/grants").json() == []
    assert client.get("/api/students").status_code == 403


def test_unpublished_and_shared_paper_visibility(client: TestClient, tmp_path: Path) -> None:
    user, headers = login(client, STUDENT_A_NUMBER, "100001")
    assert change_password(client, headers, "100001", "Synthetic-pass-2026!") == 200
    with connection(tmp_path / DATABASE_NAME) as db:
        db.execute("UPDATE stage_evaluation_publications SET is_current=0")
        db.execute("UPDATE research_outputs SET payload=json_set(payload,'$.participants[0].name','其他姓名')")
    portal = client.get("/api/student/me/portal").json()
    assert portal["thesis"]["papers"][0]["thesis_review"] is None
    assert portal["research_outputs"]["research_papers"] == []
    with connection(tmp_path / DATABASE_NAME) as db:
        db.execute("UPDATE paper_versions SET covered_student_ids=(SELECT json_group_array(id) FROM students)")
    assert not client.get("/api/student/me/portal").json()["thesis"]["papers"]
    with connection(tmp_path / DATABASE_NAME) as db:
        db.execute("UPDATE users SET roles=? WHERE id=?", (json.dumps(["college_analyst"]), user["id"]))
    assert client.get("/api/student/me/portal").status_code == 403


def test_student_number_correction_preserves_login(client: TestClient, tmp_path: Path) -> None:
    with connection(tmp_path / DATABASE_NAME) as db:
        student = db.execute("SELECT id FROM students WHERE student_number=?", (STUDENT_B_NUMBER,)).fetchone()[0]
        user = db.execute("SELECT id,password_hash FROM users WHERE student_id=?", (student,)).fetchone()
        batch = db.execute("SELECT id FROM import_batches LIMIT 1").fetchone()[0]
        db.execute("INSERT INTO import_rows(batch_id,sheet,row_number,raw_json,normalized_json,state,student_id) VALUES (?,'Sheet1',2,'{}','{}','imported',?)", (batch, student))
        db.execute("UPDATE users SET school_view=1,school_full=1 WHERE username='trial-admin'")
    _, headers = login(client, "trial-admin", "Synthetic-password-123!")
    url = f"/api/records/basic/{student}"
    preview = client.post(url + "/preview", headers=headers, json={
        "expected_version": 1, "identity_confirmed": True, "reason": "更正录入错误", "data": {"学号": "2024999999"},
    })
    assert preview.status_code == 200, preview.text
    confirm = client.post(url + "/confirm", headers=headers, json={
        "expected_version": 1, "proposal_id": preview.json()["proposal_id"],
    })
    assert confirm.status_code == 200, confirm.text
    with connection(tmp_path / DATABASE_NAME) as db:
        renamed = db.execute("SELECT id,password_hash FROM users WHERE student_id=?", (student,)).fetchone()
        assert tuple(renamed) == tuple(user)
    assert login(client, "2024999999", "100002")[0]["id"] == user["id"]


def test_legacy_mentor_grants_keep_audited_manual_grants(client: TestClient, tmp_path: Path) -> None:
    from aqp.store import audit

    with connection(tmp_path / DATABASE_NAME) as db:
        mentor = db.execute("SELECT id FROM users WHERE username=?", (MENTOR_NUMBER,)).fetchone()[0]
        db.execute("INSERT INTO grants SELECT * FROM effective_grants WHERE user_id=?", (mentor,))
        assert db.execute("SELECT COUNT(*) FROM grants WHERE user_id=?", (mentor,)).fetchone()[0] == 65
        audit(db, 1, "grants.replace", str(mentor), details={"after": [
            {"category": "basic", "operation": "view", "college": COLLEGE, "major": MAJOR}
        ]})
        migration = Path(__file__).parents[1] / "aqp/migrations/285_mentor_access_and_feedback.sql"
        db.execute(migration.read_text(encoding="utf-8").split(";")[0])
        remaining = db.execute("SELECT category,operation FROM grants WHERE user_id=?", (mentor,)).fetchall()
        assert [tuple(row) for row in remaining] == [("basic", "view")]


def test_concurrent_startup_and_invalid_identifier(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from aqp.store import migrate

    database = tmp_path / "startup.sqlite3"
    migrate(database)
    seed_people(database)
    with connection(database) as db:
        db.execute("UPDATE students SET student_number='bad number' WHERE student_number=?", (STUDENT_B_NUMBER,))
    start = Barrier(2)

    def startup():
        start.wait(timeout=10)
        return create_app(database)

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(startup) for _ in range(2)]
        apps = [future.result(timeout=20) for future in futures]
    with connection(database) as db:
        assert db.execute("SELECT COUNT(*) FROM users WHERE student_id IS NOT NULL").fetchone()[0] == 1
    browser = TestClient(apps[0])
    assert login(browser, STUDENT_A_NUMBER, "100001")[0]["must_change_password"]
    response = browser.post("/api/login", json={"username": "bad number", "password": "unused"})
    assert response.status_code == 422


def test_account_sync_conflicts_are_surfaced(client: TestClient, tmp_path: Path) -> None:
    from aqp.accounts import PASSWORDS

    conflicting = "2024888001"
    with connection(tmp_path / DATABASE_NAME) as db:
        db.execute(
            "INSERT INTO users(username,password_hash,roles,created_at) VALUES (?,?,?,?)",
            (conflicting, PASSWORDS.hash("Synthetic-password-123!"), json.dumps(["college_analyst"]), 0),
        )
        db.commit()
    _, headers = login(client, "trial-admin", "Synthetic-password-123!")
    csv_bytes = (
        f"学号,姓名,学院,专业,层次,入学年份\n{conflicting},冲突同学,{COLLEGE},{MAJOR},硕士,2025\n"
    ).encode()
    response = client.post(
        "/api/import-wizard/students",
        headers=headers,
        files={"file": ("students.csv", csv_bytes, "text/csv")},
    )
    assert response.status_code == 200, response.text
    sync = response.json()["account_sync"]
    assert sync["conflicts"] == [conflicting]
    assert sync["students_created"] == 0


def test_scoped_sync_returns_only_review_status(tmp_path):
    from aqp.account_sync import sync_person_accounts
    from aqp.accounts import create_user
    from aqp.store import migrate

    database = tmp_path / DATABASE_NAME
    migrate(database)
    seed_people(database)
    with connection(database) as db:
        member = create_user(db, STUDENT_A_NUMBER, "Synthetic-member-123!", ["college_data_admin"])
        assert sync_person_accounts(db, member) == {"requires_admin_review": True}
