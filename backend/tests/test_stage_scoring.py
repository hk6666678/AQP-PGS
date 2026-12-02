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
        papers = {row["key"]: row for row in first["research_scores"]}
        assert papers["rp-23501001-01"]["base"] == 8
        assert len(papers["rp-23501001-01"]["matches"]) == 2
        assert papers["rp-23501001-02"]["status"] == "待人工匹配"
        assert papers["rp-23501001-03"]["status"] == "确认未收录"
        assert missing["research_scores"][0]["status"] == "目录待补齐"
        assert papers["P-23501001"]["personal"] == 6
        assert papers["P-23501001-02"]["status"] == "已受理"
        assert papers["P-23501001-02"]["personal"] == 0
        assert next(r for r in peer["research_scores"] if r["key"] == "stage-demo-shared")["personal"] == 4
        assert papers["stage-demo-shared"]["personal"] == 8
        assert first["research_confirmed_points"] == 22
        assert first["research_weighted_total"] is None
        assert peer["research_weighted_total"] == 69.4
        assert papers["rp-23501001-02"]["personal"] is None
        assert papers["rp-23501001-03"]["base"] == 0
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
