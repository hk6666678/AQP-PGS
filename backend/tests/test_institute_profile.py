"""Acceptance tests for the public institute profile endpoint."""
from pathlib import Path
from zipfile import ZipFile

from aqp.accounts import create_user
from aqp.app import create_app
from aqp.store import connection, migrate
from fastapi.testclient import TestClient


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
        db.execute("INSERT INTO user_student_bindings (user_id,student_id) VALUES (?,73)", (mentor,))
        for category in ("basic", "mentor_groups", "talent_evaluation"):
            for operation in ("view", "identity", "analyze"):
                db.execute(
                    "INSERT INTO grants SELECT ?,?,?,college,major FROM students WHERE id=73",
                    (mentor, category, operation),
                )
    url = "/api/evaluation/institute-profile"
    with TestClient(create_app(database)) as client:
        assert client.get(url).status_code == 401
        assert client.post("/api/login", json={"username": "profile-admin", "password": password}).status_code == 200
        response = client.get(url)
        assert response.status_code == 200, response.text
        assert response.json()["mode"] == "simulation"
        stages = {row["stage"]: row for row in response.json()["stages"]}
        middle = stages["培养中期"]
        thesis = stages["论文评阅期"]
        assert middle["due"] == 2
        assert middle["evaluated"] == {"numerator": 2, "denominator": 2}
        assert middle["candidate"] == middle["warning"] == {"numerator": 1, "denominator": 2}
        assert middle["overlap_students"][0]["id"] == 73
        assert thesis["pending"] == {"numerator": 1, "denominator": 2}
        assert thesis["warning"] == {"numerator": 0, "denominator": 1}
        response = client.get(url, params={"scope": "due"})
        assert response.status_code == 200, response.text
        thesis = next(row for row in response.json()["stages"] if row["stage"] == "论文评阅期")
        assert thesis["pending"] == {"numerator": 1, "denominator": 2}
        assert thesis["missing_materials"] == 1
        assert thesis["warning"] == {"numerator": 1, "denominator": 2}
        assert thesis["score_distribution"] == [{"score": 85, "numerator": 1, "denominator": 2}]
        assert client.get(url, params={"scope": "invalid"}).status_code == 422
    with TestClient(create_app(database)) as client:
        assert client.post("/api/login", json={"username": "profile-mentor", "password": password}).status_code == 200
        response = client.get(url)
        assert response.status_code == 200, response.text
        stages = response.json()["stages"]
        assert len(stages) == 1 and stages[0]["due"] == 1
        assert [student["id"] for student in stages[0]["overlap_students"]] == [73]
        with connection(database) as db:
            db.execute("DELETE FROM grants WHERE user_id=? AND operation='identity'", (mentor,))
        assert client.get(url).status_code == 403
