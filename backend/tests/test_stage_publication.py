from pathlib import Path
from zipfile import ZipFile

from aqp.accounts import create_user
from aqp.app import create_app
from aqp.store import connection, migrate
from fastapi.testclient import TestClient


def _client(tmp_path: Path) -> TestClient:
    database = tmp_path / "aqp.sqlite3"
    with ZipFile(Path(__file__).resolve().parents[2] / "demo/aqp-demo.zip") as archive:
        database.write_bytes(archive.read("aqp.sqlite3"))
    migrate(database)
    with connection(database) as db:
        admin = create_user(db, "pub-admin", "Synthetic-pub-pass1!", ["platform_admin"])
        db.execute("UPDATE users SET school_full=1,school_view=1 WHERE id=?", (admin,))
        viewer = create_user(db, "pub-viewer", "Synthetic-pub-pass1!", ["mentor"])
        db.execute("UPDATE users SET school_view=1 WHERE id=?", (viewer,))
    return TestClient(create_app(database))


def _login(client: TestClient, username: str) -> str:
    response = client.post("/api/login", json={"username": username, "password": "Synthetic-pub-pass1!"})
    assert response.status_code == 200
    return str(response.json()["csrf_token"])


def test_formal_publication_requires_approved_rules_and_marks_simulation(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "pub-admin")

    portrait = client.get("/api/students/73/stage-evaluation")
    assert portrait.status_code == 200
    body = portrait.json()
    assert body["publication_caliber"] == "模拟口径"
    assert body["publication_missing_rules"]

    resp = client.post(
        "/api/students/73/stage-evaluation/publications",
        headers={"x-csrf-token": csrf},
        json={"mode": "formal"},
    )
    assert resp.status_code == 422
    assert "缺少已批准的正式规则版本" in resp.json()["detail"]


def test_simulation_publication_correction_and_institute_no_double_count(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "pub-admin")

    before_profile = client.get("/api/evaluation/institute-profile?scope=due").json()
    before_stage = before_profile["stages"][0]
    stage_name = before_stage["stage"]
    before_due = before_stage["due"]

    # Publish v1 (simulation)
    pub1 = client.post(
        "/api/students/73/stage-evaluation/publications",
        headers={"x-csrf-token": csrf},
        json={"mode": "simulation"},
    )
    assert pub1.status_code == 201
    v1 = pub1.json()["publication_current"]
    assert v1["version"] == 1
    assert v1["caliber"] == "模拟口径"
    assert v1["is_current"] is True

    # Correct & publish v2
    pub2 = client.post(
        "/api/students/73/stage-evaluation/publications",
        headers={"x-csrf-token": csrf},
        json={
            "mode": "simulation",
            "reason": "补充核验培养进展评分",
            "corrected_progress_score": 95.0,
        },
    )
    assert pub2.status_code == 201
    data2 = pub2.json()
    v2 = data2["publication_current"]
    assert v2["version"] == 2
    assert v2["is_current"] is True
    assert v2["correction_reason"] == "补充核验培养进展评分"
    assert v2["corrected_by"] == "pub-admin"
    assert v2["corrected_at"]
    assert v2["diff_summary"]["before_total"] == v1["total"]
    assert v2["diff_summary"]["after_total"] == v2["total"]
    assert v2["total"] != v1["total"]

    # History retains both v2 (current) and v1 (superseded)
    history = data2["publication_history"]
    assert [item["version"] for item in history] == [2, 1]
    assert history[0]["is_current"] is True
    assert history[1]["is_current"] is False

    # Personal portrait uses current effective version
    portrait = client.get("/api/students/73/stage-evaluation").json()
    assert portrait["publication_current"]["version"] == 2
    assert portrait["total"] == v2["total"]

    # Institute profile uses current effective version and does NOT double-count student 73
    after_profile = client.get("/api/evaluation/institute-profile?scope=due").json()
    after_stage = next(s for s in after_profile["stages"] if s["stage"] == stage_name)
    assert after_stage["due"] == before_due


def test_publication_requires_write_permission(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "pub-viewer")
    resp = client.post(
        "/api/students/73/stage-evaluation/publications",
        headers={"x-csrf-token": csrf},
        json={"mode": "simulation"},
    )
    assert resp.status_code == 403
