import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

from aqp.app import create_app
from fastapi.testclient import TestClient


def test_release_contains_migrated_sixty_student_cohort(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    path = tmp_path / "release.sqlite3"
    with ZipFile(backend.parent / "demo" / "aqp-demo.zip") as archive:
        path.write_bytes(archive.read("aqp.sqlite3"))
    with sqlite3.connect(path) as db:
        assert {r[0] for r in db.execute("SELECT version FROM migrations")} == {
            p.name for p in (backend / "aqp" / "migrations").glob("*.sql")
        }
        assert db.execute("SELECT COUNT(*) FROM users WHERE active=1").fetchone() == (0,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute(
            "SELECT entry_year,COUNT(*) FROM students WHERE active=1 GROUP BY entry_year ORDER BY entry_year"
        ).fetchall() == [(2022, 20), (2023, 20), (2024, 20)]
        groups = db.execute(
            """SELECT g.group_number,COUNT(DISTINCT m.student_id)
               FROM mentor_group_relations m JOIN research_groups g ON g.id=m.group_id
               JOIN stage_simulation_students s ON s.student_id=m.student_id
               JOIN stage_simulation_rules r USING(cycle,stage)
               WHERE m.start_date<=r.cutoff AND (m.end_date IS NULL OR m.end_date>=r.cutoff)
               GROUP BY g.group_number ORDER BY g.group_number"""
        ).fetchall()
        assert groups == [(f"RG{n}", 10) for n in range(101, 107)]


def test_first_start_with_demo(tmp_path, monkeypatch):
    env = dict(
        os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]), PYTHONUTF8="1"
    )

    def initialize(password):
        return subprocess.run(
            [sys.executable, "-m", "aqp.demo"],
            cwd=tmp_path,
            env=env,
            input=(password + "\n") * 2,
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
        )

    password = "Synthetic-demo-test-2026"
    assert initialize("short").returncode != 0
    target = tmp_path / "data" / "demo" / "aqp.sqlite3"
    assert not target.exists()
    run = initialize(password)
    assert run.returncode == 0, run.stderr
    with sqlite3.connect(target) as db:
        db.execute("UPDATE users SET username='local-admin' WHERE username='admin'")
    assert initialize("another-password").returncode == 0
    monkeypatch.setenv("AQP_DB", str(target))
    monkeypatch.delenv("AQP_MODEL_KEY_BAILIAN", raising=False)
    with TestClient(create_app()) as client:
        login = client.post(
            "/api/login", json={"username": "local-admin", "password": password}
        )
        assert login.status_code == 200
        students = client.get("/api/students").json()
        assert students["total"] == 60
        train = client.post(
            "/api/triclass/train", json={}, headers={"X-CSRF-Token": login.json()["csrf_token"]}
        )
        assert train.status_code == 200
        report = train.json()
        assert (report["train_size"], report["test_size"]) == (42, 18)
        temporal = report["temporal_validation"]
        assert (temporal["train_size"], temporal["test_size"]) == (40, 20)
        assert [row["support"] for row in temporal["metrics"]["per_class"]] == [5, 10, 5]
        student = students["items"][0]
        report = client.get(f"/api/reports/students/{student['id']}")
        assert report.status_code == 200
        answer = client.post(
            "/api/agent/query",
            json={"question": "学生人数"},
            headers={"X-CSRF-Token": login.json()["csrf_token"]},
        )
        assert answer.status_code == 503
