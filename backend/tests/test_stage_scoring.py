"""Public stage portrait in the bundled synthetic student archive."""
from pathlib import Path
from zipfile import ZipFile

from aqp.accounts import create_user
from aqp.app import create_app
from aqp.store import connection, migrate
from fastapi.testclient import TestClient


def test_stage_portraits_through_student_archive(tmp_path):
    database = tmp_path / "aqp.sqlite3"
    with ZipFile(Path(__file__).resolve().parents[2] / "demo/aqp-demo.zip") as archive:
        database.write_bytes(archive.read("aqp.sqlite3"))
    migrate(database)
    with connection(database) as db:
        admin = create_user(db, "stage-admin", "Synthetic-stage-pass1!", ["platform_admin"])
        db.execute("UPDATE users SET school_full=1,school_view=1 WHERE id=?", (admin,))
    with TestClient(create_app(database)) as client:
        url = "/api/students/{}/stage-evaluation"
        assert client.get(url.format(73)).status_code == 401
        assert client.post("/api/login", json={
            "username": "stage-admin", "password": "Synthetic-stage-pass1!"
        }).status_code == 200
        portraits = []
        for student in (73, 74, 49, 50):
            response = client.get(url.format(student))
            assert response.status_code == 200, response.text
            portraits.append(response.json())
        first, peer, missing, complete = portraits
        assert first["mode"] == "simulation" and first["rule_version"] == "stage-demo-v1"
        assert first["total"] == 82 and peer["total"] == 74
        assert first["items"][0] == peer["items"][0]
        assert first["items"][0]["score"] == 90
        assert first["items"][2]["status"] == "本阶段不适用"
        assert missing["total"] is None and missing["items"][2]["status"] == "必需材料待补"
        assert complete["total"] == 85
        assert client.get(url.format(73), params={"mode": "official"}).status_code == 422
        with connection(database) as db:
            db.execute("UPDATE users SET school_full=0 WHERE id=?", (admin,))
        assert client.get(url.format(73)).status_code == 403
        with connection(database) as db:
            db.execute("UPDATE users SET school_view=0 WHERE id=?", (admin,))
            for category in ("basic", "mentor_groups", "talent_evaluation"):
                for operation in ("view", "identity", "analyze"):
                    db.execute(
                        "INSERT INTO grants SELECT ?,?,?,college,major FROM students WHERE id=73",
                        (admin, category, operation),
                    )
        assert client.get(url.format(73)).status_code == 200
        with connection(database) as db:
            db.execute("UPDATE research_groups SET major='外部专业' WHERE group_number='RG101'")
        assert client.get(url.format(73)).status_code == 403
