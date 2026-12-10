"""Isolated browser fixture: synthetic accounts, no production database."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

import uvicorn

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from aqp.accounts import create_user
from aqp.app import create_app
from aqp.store import connection, migrate

if __name__ == "__main__":
    os.environ["AQP_MODEL_KEY_BROWSER_TEST"] = "synthetic-browser-test"
    with tempfile.TemporaryDirectory(prefix="aqp-browser-") as directory:
        database = Path(directory) / "fixture.sqlite3"
        if os.environ.get("AQP_BROWSER_DEMO") == "1":
            with ZipFile(ROOT / "demo" / "aqp-demo.zip") as archive:
                database.write_bytes(archive.read("aqp.sqlite3"))
            migrate(database)
            with connection(database) as db:
                actor = create_user(db, "synthetic-admin", "Synthetic-password-123!", ["platform_admin"])
                db.execute("UPDATE users SET school_view=1, school_full=1 WHERE id=?", (actor,))
        else:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "aqp.cli",
                    "bootstrap",
                    "--username",
                    "synthetic-admin",
                ],
                input="Synthetic-password-123!\nSynthetic-password-123!\n",
                text=True,
                encoding="utf-8",
                check=True,
                cwd=ROOT,
                env={
                    **os.environ,
                    "AQP_DB": str(database),
                    "PYTHONPATH": str(ROOT / "backend"),
                    "PYTHONUTF8": "1",
                },
            )
        worker = subprocess.Popen(
            [sys.executable, "-m", "aqp.paper_worker"],
            cwd=ROOT,
            env={
                **os.environ,
                "AQP_DB": str(database),
                "PYTHONPATH": str(ROOT / "backend"),
                "PYTHONUTF8": "1",
            },
        )
        try:
            uvicorn.run(
                create_app(database),
                host="127.0.0.1",
                port=int(os.environ.get("AQP_TEST_PORT", "8011")),
            )
        finally:
            worker.terminate()
            worker.wait(timeout=10)
