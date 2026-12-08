import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from aqp.app import create_app
from fastapi.testclient import TestClient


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
        assert students["total"] == 30
        student = students["items"][0]
        report = client.get(f"/api/reports/students/{student['id']}")
        assert report.status_code == 200
        answer = client.post(
            "/api/agent/query",
            json={"question": "学生人数"},
            headers={"X-CSRF-Token": login.json()["csrf_token"]},
        )
        assert answer.status_code == 503
