"""Public API coverage for evaluation parameter validation and live portraits."""

from copy import deepcopy
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient

from aqp.accounts import create_user
from aqp.app import create_app
from aqp.store import connection, migrate


def test_evaluation_params_update_both_portraits(tmp_path: Path) -> None:
    database = tmp_path / "aqp.sqlite3"
    with ZipFile(Path(__file__).resolve().parents[2] / "demo/aqp-demo.zip") as archive:
        database.write_bytes(archive.read("aqp.sqlite3"))
    migrate(database)
    password = "Synthetic-params-pass1!"
    with connection(database) as db:
        admin = create_user(db, "params-admin", password, ["platform_admin"])
        create_user(db, "params-mentor", password, ["mentor"])
        db.execute("UPDATE users SET school_full=1,school_view=1 WHERE id=?", (admin,))
        student_id = db.execute(
            """SELECT student_id FROM stage_simulation_students
               WHERE stage='培养中期' AND progress_score IS NOT NULL ORDER BY student_id LIMIT 1"""
        ).fetchone()[0]

    url = "/api/evaluation/params"
    student_url = f"/api/students/{student_id}/stage-evaluation"
    with TestClient(create_app(database)) as client:
        assert client.get(url).status_code == 401

        def login(username: str) -> dict[str, str]:
            response = client.post("/api/login", json={"username": username, "password": password})
            assert response.status_code == 200
            return {"X-CSRF-Token": response.json()["csrf_token"]}

        login("params-mentor")
        assert client.get(url).status_code == 403
        headers = login("params-admin")
        initial = client.get(url).json()
        assert (initial["top_threshold"], initial["warning_threshold"]) == (90, 60)
        body = deepcopy({key: initial[key] for key in ("weights", "top_threshold", "warning_threshold")})
        body["weights"]["培养中期"]["mentor_weight"] = 0
        mentor_headers = login("params-mentor")
        assert client.put(url, json=body, headers=mentor_headers).status_code == 403
        headers = login("params-admin")
        assert client.put(url, json=body).status_code == 403
        invalid = client.put(url, json=body, headers=headers)
        assert invalid.status_code == 400 and "100%" in invalid.json()["detail"]

        body["weights"]["培养中期"].update(progress_weight=100, research_weight=0)
        body["weights"]["论文评阅期"]["thesis_weight"] = 31
        invalid = client.put(url, json=body, headers=headers)
        assert invalid.status_code == 400 and "论文评阅期" in invalid.json()["detail"]
        body["weights"]["论文评阅期"].update(research_weight=34, thesis_weight=31)
        body["warning_threshold"] = body["top_threshold"]
        assert client.put(url, json=body, headers=headers).status_code == 400
        assert client.get(url).json() == initial

        publication = client.post(
            f"{student_url}/publications", headers=headers,
            json={"mode": "simulation", "corrected_progress_score": 77},
        )
        assert publication.status_code == 201, publication.text
        before = client.get(student_url).json()
        progress = next(item["score"] for item in before["items"] if item["weight"] == 35)
        body.update(top_threshold=100, warning_threshold=99)
        updated = client.put(url, json=body, headers=headers)
        assert updated.status_code == 200, updated.text
        config = updated.json()
        assert config["version"] != initial["version"]
        assert config["history"][0]["version"] == config["version"]
        assert config["history"][1]["weights"] == initial["weights"]
        assert client.get(url).json() == config
        with connection(database) as db:
            assert db.execute(
                "SELECT thesis_weight FROM stage_simulation_unified_weights WHERE stage='论文评阅期'"
            ).fetchone()[0] == 31
            assert db.execute(
                "SELECT COUNT(*) FROM audit WHERE actor_id=? AND action='evaluation.params.update'",
                (admin,),
            ).fetchone()[0] == 1

        personal = client.get(student_url).json()
        assert personal["total"] == progress
        assert personal["score_tier"] == "预警学生"
        assert personal["review_comparison"]["rule_threshold"] == 100
        assert personal["publication_current"] == before["publication_current"]

        profile = client.get("/api/evaluation/institute-profile").json()
        assert profile["warning_threshold"] == 99
        student = next(
            row for stage in profile["stages"] for row in stage["tier_students"] if row["id"] == student_id
        )
        assert (student["total"], student["tier"]) == (personal["total"], personal["score_tier"])

        body.update(top_threshold=77, warning_threshold=0)
        latest = client.put(url, json=body, headers=headers).json()
        assert latest["version"] == config["version"] + 1
        personal = client.get(student_url).json()
        assert personal["total"] == 77
        assert personal["score_tier"] == "拔尖学生"
        assert personal["review_comparison"]["rule_pass_threshold"] == 0
