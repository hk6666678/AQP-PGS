"""Acceptance tests for the public institute profile endpoint."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from aqp.accounts import create_user
from aqp.app import create_app
from aqp.store import connection, migrate
from fastapi.testclient import TestClient
from openpyxl import load_workbook


def test_statistical_excel_exports_match_lists(tmp_path: Path) -> None:
    from test_mentor_research import (
        SCOPE,
        directory,
        import_students,
        relate,
        seed_outputs,
    )

    database = tmp_path / "exports.sqlite3"
    migrate(database)
    password = "Synthetic-exports-pass1!"
    with connection(database) as db:
        admin = create_user(db, "exports-admin", password, ["platform_admin"])
        db.execute("UPDATE users SET school_full=1,school_view=1 WHERE id=?", (admin,))
    with TestClient(create_app(database)) as client:
        for url in (
            "/api/students", "/api/mentor-groups", "/api/research-outputs",
            "/api/evaluation/institute-profile",
        ):
            assert client.get(f"{url}/export.xlsx").status_code == 401
        login = client.post("/api/login", json={"username": "exports-admin", "password": password})
        assert login.status_code == 200
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}
        students = import_students(client, headers, ["EXPORT-1", "EXPORT-2", "EXPORT-3"])
        mentor = directory(client, headers, "mentors", "EXPORT-M", "合成导师")
        group = directory(client, headers, "groups", "EXPORT-G", "合成课题组")
        for number in ("EXPORT-1", "EXPORT-2"):
            relate(client, headers, students[number], mentor, group, "2024-09-01")
        seed_outputs(database, {"EXPORT-3": 2}, oral_reports=["EXPORT-3"])
        with connection(database) as db:
            db.execute("INSERT INTO stage_simulation_group_scores VALUES ('2024–2025', ?, 90, '合成评分')", (group,))
            db.executemany(
                "INSERT INTO stage_simulation_students (student_id, cycle, stage, progress_score) "
                "VALUES (?, '2024–2025', '培养中期', ?)",
                [(students["EXPORT-1"], 80), (students["EXPORT-2"], None)],
            )

        def payload(url, params=None):
            response = client.get(url, params=params)
            assert response.status_code == 200, response.text
            return response.json()

        filters = {**SCOPE, "q": "EXPORT-1"}
        assert payload("/api/students", filters)["total"] == 1
        facts_filters = {"as_of": "2025-06-30", "group_id": group}
        cases = [
            ("/api/students", filters, 1),
            ("/api/mentor-groups", {}, len(payload("/api/mentor-groups/relations")["items"])),
            ("/api/mentor-groups", facts_filters, len(payload("/api/mentor-groups/facts", facts_filters)["relation_ids"])),
        ]
        for category, endpoint in (
            ("research_outputs", "research-outputs"), ("patents", "patents"),
            ("awards", "awards"), ("conferences", "conferences"),
        ):
            cases.append(("/api/research-outputs", {"category": category}, len(payload(f"/api/{endpoint}")["items"])))
        output_filters = {"q": "P-EXPORT-3-1", "voided": False}
        assert len(payload("/api/research-outputs", output_filters)["items"]) == 1
        cases.append(("/api/research-outputs", output_filters, 1))
        url = "/api/evaluation/institute-profile"
        for scope in ("evaluated", "due"):
            params = {"scope": scope}
            stages = payload(url, params)["stages"]
            count = sum(stage["evaluated"]["numerator"] if scope == "evaluated" else stage["due"] for stage in stages)
            # EXPORT-1 is evaluated; EXPORT-2 (pending progress) and EXPORT-3 (imported research outputs) are due.
            assert count == (1 if scope == "evaluated" else 3)
            cases.append((url, params, count))
        for url, params, count in cases:
            response = client.get(f"{url}/export.xlsx", params=params)
            assert response.status_code == 200, response.text
            assert "spreadsheetml" in response.headers["content-type"]
            assert '.xlsx"' in response.headers["content-disposition"]
            with BytesIO(response.content) as content:
                workbook = load_workbook(content)
                sheet = workbook.active
                assert sheet.max_row == count + 1
                assert sheet.freeze_panes == "A2"
                assert all(cell.font.bold for cell in sheet[1])
                if url == "/api/mentor-groups":
                    assert [row[-1] for row in sheet.iter_rows(min_row=2, values_only=True)] == [2, 2]
                workbook.close()

        with connection(database) as db:
            db.execute("UPDATE users SET school_full=0 WHERE id=?", (admin,))
        for url, params, _ in cases:
            assert client.get(f"{url}/export.xlsx", params=params).status_code == 403


def test_institute_profile_scopes_and_permissions(tmp_path: Path) -> None:
    database = tmp_path / "aqp.sqlite3"
    with ZipFile(Path(__file__).resolve().parents[2] / "demo/aqp-demo.zip") as archive:
        database.write_bytes(archive.read("aqp.sqlite3"))
    migrate(database)
    password = "Synthetic-profile-pass1!"
    with connection(database) as db:
        admin = create_user(db, "profile-admin", password, ["platform_admin"])
        mentor = create_user(db, "profile-mentor", password, ["mentor"])
        db.execute("UPDATE users SET school_full=1,school_view=1 WHERE id=?", (admin,))
        mid_row = db.execute(
            "SELECT student_id FROM stage_simulation_students "
            "WHERE stage='培养中期' AND progress_score IS NOT NULL ORDER BY student_id LIMIT 1"
        ).fetchone()
        assert mid_row is not None
        mid_sid = int(mid_row["student_id"])
        db.execute("INSERT INTO user_student_bindings (user_id,student_id) VALUES (?,?)", (mentor, mid_sid))
        for category in ("basic", "mentor_groups", "talent_evaluation"):
            for operation in ("view", "identity", "analyze"):
                db.execute(
                    "INSERT INTO grants SELECT ?,?,?,college,major FROM students WHERE id=?",
                    (mentor, category, operation, mid_sid),
                )
    url = "/api/evaluation/institute-profile"
    with TestClient(create_app(database)) as client:
        assert client.get(url).status_code == 401
        assert client.post("/api/login", json={"username": "profile-admin", "password": password}).status_code == 200
        response = client.get(url)
        assert response.status_code == 200, response.text
        assert response.json()["mode"] == "simulation"
        stages = {row["stage"]: row for row in response.json()["stages"]}
        assert "培养中期" in stages and "论文评阅期" in stages
        middle = stages["培养中期"]
        thesis = stages["论文评阅期"]
        assert middle["due"] == 42
        assert thesis["due"] == 18
        assert middle["evaluated"]["denominator"] == 42
        assert sum(row["numerator"] for row in middle["tier_distribution"]) == middle["evaluated"]["numerator"]
        assert len(middle["tier_students"]) == middle["due"]
        # Sorted descending by total (None last)
        scored_totals = [row["total"] for row in middle["tier_students"] if row["total"] is not None]
        assert scored_totals == sorted(scored_totals, reverse=True)
        response = client.get(url, params={"scope": "due"})
        assert response.status_code == 200, response.text
        thesis_due = next(row for row in response.json()["stages"] if row["stage"] == "论文评阅期")
        assert thesis_due["due"] == 18
        assert client.get(url, params={"scope": "invalid"}).status_code == 422
        before_top = next(r["numerator"] for r in middle["tier_distribution"] if r["key"] == "top")
        with connection(database) as db:
            db.execute("UPDATE stage_simulation_students SET progress_score=100, research_score=100 WHERE stage='培养中期'")
        after_mid = next(row for row in client.get(url).json()["stages"] if row["stage"] == "培养中期")
        after_top = next(r["numerator"] for r in after_mid["tier_distribution"] if r["key"] == "top")
        assert after_top >= before_top
    with TestClient(create_app(database)) as client:
        assert client.post("/api/login", json={"username": "profile-mentor", "password": password}).status_code == 200
        response = client.get(url)
        assert response.status_code == 200, response.text
        stages = response.json()["stages"]
        assert len(stages) == 1 and stages[0]["due"] == 1
        assert [student["id"] for student in stages[0]["tier_students"]] == [mid_sid]
        with connection(database) as db:
            db.execute("DELETE FROM grants WHERE user_id=? AND operation='identity'", (mentor,))
        assert client.get(url).status_code == 403
