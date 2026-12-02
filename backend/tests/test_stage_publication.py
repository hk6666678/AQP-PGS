from pathlib import Path
from zipfile import ZipFile

import pytest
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


def test_corrections_recalculate_and_preserve_source_scores(tmp_path: Path) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "pub-admin")
    url = "/api/students/50/stage-evaluation"
    database = tmp_path / "aqp.sqlite3"
    query = "SELECT progress_score, thesis_score FROM stage_simulation_students WHERE student_id=50"
    with connection(database) as db:
        source = db.execute(query).fetchall()
    for correction in (
        {"corrected_thesis_score": 0},
        {"corrected_progress_score": 100},
    ):
        response = client.post(
            url + "/publications",
            headers={"x-csrf-token": csrf},
            json={"mode": "simulation", "reason": "复核", **correction},
        )
        assert response.status_code == 201
        snapshot = response.json()["publication_current"]["snapshot"]
        items = {item["name"]: item for item in snapshot["items"]}
        assert items["学位论文"]["score"] == 0
        if "corrected_progress_score" in correction:
            assert items["培养进展"]["score"] == 100
        assert snapshot["total"] == round(sum(item["score"] * item["weight"] / 100 for item in items.values()), 2)
    portrait = client.get(url).json()
    assert portrait["items"] == snapshot["items"]
    assert portrait["total"] == snapshot["total"]
    with connection(database) as db:
        assert db.execute(query).fetchall() == source


@pytest.mark.parametrize("field", ["corrected_progress_score", "corrected_thesis_score"])
@pytest.mark.parametrize("value", [-1, 101, "NaN", "Infinity", "-Infinity"])
def test_invalid_correction_scores_are_rejected(tmp_path: Path, field: str, value: int | str) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "pub-admin")
    response = client.post(
        "/api/students/50/stage-evaluation/publications",
        headers={"x-csrf-token": csrf},
        json={"mode": "simulation", field: value},
    )
    assert response.status_code == 422


@pytest.mark.parametrize("restricted", ["thesis_restricted", "research_restricted"])
def test_restricted_portrait_withholds_publication_versions(tmp_path: Path, restricted: str) -> None:
    client = _client(tmp_path)
    csrf = _login(client, "pub-admin")
    url = "/api/students/50/stage-evaluation"
    baseline = client.get(url).json()
    for reason in ("", "复核"):
        response = client.post(
            url + "/publications",
            headers={"x-csrf-token": csrf},
            json={"mode": "simulation", "reason": reason, "corrected_progress_score": 0},
        )
        assert response.status_code == 201
    published = client.get(url).json()
    assert len(published["publication_history"]) == 2
    assert published["total"] != baseline["total"]

    categories = ["basic", "mentor_groups", "talent_evaluation"]
    categories += ["research_papers", "patents"] if restricted == "thesis_restricted" else ["papers"]
    with connection(tmp_path / "aqp.sqlite3") as db:
        viewer = db.execute("SELECT id FROM users WHERE username='pub-admin'").fetchone()["id"]
        db.execute("UPDATE users SET school_view=0, school_full=0 WHERE id=?", (viewer,))
        for category in categories:
            for operation in ("view", "identity", "analyze"):
                db.execute(
                    "INSERT INTO grants SELECT ?,?,?,college,major FROM students WHERE id=50",
                    (viewer, category, operation),
                )
    response = client.get(url)
    assert response.status_code == 200
    portrait = response.json()
    assert portrait[restricted]
    other = "research_restricted" if restricted == "thesis_restricted" else "thesis_restricted"
    assert not portrait[other]
    assert portrait["publication_current"] is None
    assert portrait["publication_history"] == []
    assert portrait["research_weighted_total"] is None
    assert portrait["items"][1] == baseline["items"][1]
    if restricted == "thesis_restricted":
        assert portrait["total"] is None
        assert portrait["items"][2]["score"] is None
    else:
        assert portrait["total"] == baseline["total"]
