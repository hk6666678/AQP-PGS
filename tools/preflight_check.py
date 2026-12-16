"""10-second defense preflight check for AQP-PGS."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def resolve_db_path() -> Path:
    env_db = os.environ.get("AQP_DB", "").strip()
    if env_db:
        candidate = Path(env_db)
        return candidate if candidate.is_absolute() else (ROOT / candidate)
    for candidate in (
        ROOT / "data" / "linked-business-demo" / "demo.sqlite3",
        ROOT / "data" / "demo" / "aqp.sqlite3",
        ROOT / "data" / "aqp.sqlite3",
    ):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "未找到可用数据库文件；请先启动平台初始化演示库，或设置环境变量 AQP_DB 指定 SQLite 路径。"
    )


def main() -> int:
    t0 = time.perf_counter()
    db_path = resolve_db_path()
    port = int(os.environ.get("AQP_PORT", "8003"))
    base_url = f"http://127.0.0.1:{port}"
    print(f"Preflight target: {base_url} (DB: {db_path})")

    conn = sqlite3.connect(db_path)
    admin_row = conn.execute(
        """SELECT id FROM users
           WHERE active=1 AND (school_full=1 OR roles LIKE '%platform_admin%')
           ORDER BY id LIMIT 1"""
    ).fetchone()
    if admin_row is None:
        conn.close()
        raise RuntimeError("数据库中未找到已启用的管理员账号")
    admin_id = int(admin_row[0])

    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    csrf = secrets.token_urlsafe(16)
    exp = int(time.time()) + 300
    conn.execute(
        "INSERT INTO sessions(token_hash, user_id, csrf, expires_at) VALUES (?, ?, ?, ?)",
        (token_hash, admin_id, csrf, exp),
    )
    conn.commit()
    student_row = conn.execute("SELECT id FROM students WHERE active=1 ORDER BY id LIMIT 1").fetchone()
    if student_row is None:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
        conn.commit()
        conn.close()
        raise RuntimeError("数据库中未找到在册学生记录")
    sid = int(student_row[0])

    headers = {"Cookie": f"aqp_session={token}", "X-CSRF-Token": csrf}

    checks: list[tuple[str, str, str, bytes | None]] = [
        ("首页静态资源", "GET", "/", None),
        ("研究院总体画像", "GET", "/api/evaluation/institute-profile?scope=evaluated", None),
        ("学生个人画像(含导师组+多特征)", "GET", f"/api/students/{sid}/stage-evaluation", None),
        ("Word评审意见书导出", "GET", f"/api/students/{sid}/stage-evaluation/dossier", None),
        ("第1条:导入完整性总检", "GET", "/api/import-wizard/completeness", None),
        ("第2条:评价参数设置", "GET", "/api/evaluation/params", None),
        ("第3条:学生档案Excel导出", "GET", "/api/students/export.xlsx", None),
        ("第4条:评价知识库RAG检索", "GET", "/api/knowledge/search?q=%E5%8D%9A%E5%A3%AB%E8%AE%BA%E6%96%87%E7%9B%B2%E5%AE%A1&top_k=3", None),
        ("第5条:期刊知识库与引用量", "GET", "/api/journal-knowledge", None),
        ("第6条:三分类小模型训练", "POST", "/api/triclass/train", json.dumps({"algorithm": "softmax_logistic", "train_ratio": 0.7, "seed": 42}).encode()),
        ("第7条:三分类三方比对Excel导出", "GET", "/api/triclass/export.xlsx", None),
        ("第8条:盲审反推导师组能力", "GET", "/api/thesis-insights/mentor-groups", None),
        ("第10-11条:单生过程监测与归因", "GET", f"/api/process-insights/students/{sid}", None),
    ]

    passed = 0
    failed = 0
    try:
        # Unauthenticated guard check
        try:
            urllib.request.urlopen(base_url + "/api/import-wizard/completeness", timeout=10)
            print("[FAIL] 权限拦截:未登录访问完整度总检     expected 401, got 200")
            failed += 1
        except urllib.error.HTTPError as he:
            if he.code == 401:
                print("[PASS] 权限拦截:未登录访问完整度总检     401 (blocked)")
                passed += 1
            else:
                print(f"[FAIL] 权限拦截:未登录访问完整度总检     expected 401, got {he.code}")
                failed += 1

        for name, method, path, body in checks:
            req_headers = dict(headers)
            if body is not None:
                req_headers["Content-Type"] = "application/json"
            req = urllib.request.Request(base_url + path, data=body, method=method, headers=req_headers)
            try:
                t_req = time.perf_counter()
                with urllib.request.urlopen(req, timeout=20) as resp:
                    payload = resp.read()
                    ms = (time.perf_counter() - t_req) * 1000
                    print(f"[PASS] {name:<26} {resp.status} ({len(payload):>7} B, {ms:5.0f}ms)")
                    passed += 1
            except (urllib.error.URLError, TimeoutError, OSError) as err:
                print(f"[FAIL] {name:<26} {err}")
                failed += 1
    finally:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
        conn.commit()
        conn.close()

    total_s = time.perf_counter() - t0
    print(f"\nPreflight summary: {passed}/{passed + failed} PASSED in {total_s:.2f}s")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
