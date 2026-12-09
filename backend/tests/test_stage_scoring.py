"""Public stage portrait and browser rendering over the bundled synthetic student archive."""
import json
import socket
import threading
import time
from pathlib import Path
from zipfile import ZipFile

import uvicorn
from aqp.accounts import create_user
from aqp.app import create_app
from aqp.store import connection, migrate
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright
from pytest import MonkeyPatch


def test_stage_portraits_through_student_archive(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    database = tmp_path / "aqp.sqlite3"
    with ZipFile(Path(__file__).resolve().parents[2] / "demo/aqp-demo.zip") as archive:
        database.write_bytes(archive.read("aqp.sqlite3"))
    migrate(database)
    with connection(database) as db:
        admin = create_user(db, "stage-admin", "Synthetic-stage-pass1!", ["platform_admin"])
        db.execute("UPDATE users SET school_full=1,school_view=1 WHERE id=?", (admin,))
    with TestClient(create_app(database)) as client:
        url = "/api/students/{}/stage-evaluation"
        assert client.get(url.format(1)).status_code == 401
        login = client.post("/api/login", json={
            "username": "stage-admin", "password": "Synthetic-stage-pass1!"
        })
        assert login.status_code == 200
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}
        portraits = []
        for student in (1, 2, 6):
            response = client.get(url.format(student))
            assert response.status_code == 200, response.text
            portraits.append(response.json())
        first, peer, complete = portraits
        for portrait in portraits:
            comparison = portrait["review_comparison"]
            assert portrait["score_tier"] == comparison["rule_tier"]
            assert comparison["rule_threshold"] == 90
            assert comparison["rule_pass_threshold"] == 60
        review_url = url.format(1) + "/reviews"
        explanation_url = url.format(1) + "/explanation"

        # Disable review purpose first to verify 503 guard.
        version = client.get("/api/model/config").json()["version"]
        assert client.put("/api/model/config", headers=headers, json={
            "expected_version": version,
            "enabled": False, "approved": False, "approval_reference": "",
            "endpoint": "", "model": "", "external_authorized": False, "allowed_purposes": [],
        }).status_code == 200
        assert client.post(explanation_url, headers=headers).status_code == 503

        def explain(config: object, prompt: str) -> str:
            assert "stage-admin" not in prompt and "徐望舒" not in prompt
            assert "2325001001" not in prompt
            _, raw_facts = prompt.rsplit("\n", 1)
            facts = json.loads(raw_facts)
            if config.endpoint.startswith("https://"):
                assert set(facts) == {"comparison", "dimensions"}
                assert all(set(item) == {"name", "score", "weight_percent"} for item in facts["dimensions"])
            assert "comparison" in facts
            return "两项模拟结果采用不同判定依据。"

        monkeypatch.setattr("aqp.model_connection.default_runner", explain)
        version = client.get("/api/model/config").json()["version"]
        config = {
            "expected_version": version,
            "enabled": True, "approved": True, "approval_reference": "模拟解释测试",
            "endpoint": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "model": "qwen3.8-max-0902", "external_authorized": True, "allowed_purposes": ["review"],
        }
        assert client.put("/api/model/config", headers=headers, json=config).status_code == 200
        monkeypatch.delenv("AQP_BAILIAN_AGENT_DB", raising=False)
        assert client.post(explanation_url, headers=headers).status_code == 403
        monkeypatch.setenv("AQP_BAILIAN_AGENT_DB", str(database.resolve()))
        assert client.post(explanation_url, headers=headers).json()["review_explanation"] == "两项模拟结果采用不同判定依据。"
        monkeypatch.delenv("AQP_BAILIAN_AGENT_DB", raising=False)
        config.update(endpoint="http://127.0.0.1:1234/v1", expected_version=version + 1)
        assert client.put("/api/model/config", headers=headers, json=config).status_code == 200
        explanation = client.post(explanation_url, headers=headers)
        assert explanation.json()["review_explanation"] == "两项模拟结果采用不同判定依据。"
        body = {"decision": "建议列为候选", "reason": "结合培养进展复核",
                "context": first["review_context"]}
        assert client.post(review_url, json=body).status_code == 403
        assert client.post(review_url, json={**body, "reason": " "}, headers=headers).status_code == 422
        assert client.post(review_url, json={**body, "context": "stale"}, headers=headers).status_code == 409
        for reason in ("结合培养进展复核", "已补充复核依据"):
            assert client.post(review_url, json={**body, "reason": reason}, headers=headers).status_code == 201
        history = client.get(url.format(1)).json()["review_history"]
        assert [entry["reason"] for entry in history[:2]] == ["已补充复核依据", "结合培养进展复核"]
        assert history[0]["reviewer"] == "stage-admin" and history[0]["reviewed_at"]
        assert history[0]["snapshot"]["comparison"] == first["review_comparison"]
        assert client.post(explanation_url, headers=headers).status_code == 200
        assert first["candidate_mode"] == first["warning_mode"] == "simulation"
        assert first["mode"] == "simulation"
        assert first["items"][3]["status"] == "本阶段不适用"
        assert complete["total"] is not None
        assert client.get(url.format(1), params={"mode": "official"}).status_code == 422
        with connection(database) as db:
            db.execute("UPDATE users SET school_full=0 WHERE id=?", (admin,))
        assert client.get(url.format(1)).status_code == 403
        with connection(database) as db:
            db.execute("UPDATE users SET school_view=0 WHERE id=?", (admin,))
            for category in ("basic", "mentor_groups", "talent_evaluation"):
                for operation in ("view", "identity", "analyze"):
                    db.execute(
                        "INSERT INTO grants SELECT ?,?,?,college,major FROM students WHERE id=1",
                        (admin, category, operation),
                    )
        assert client.get(url.format(1)).status_code == 200
        assert client.get(f"{url.format(1)}/dossier").status_code == 403
        assert client.post(review_url, json=body, headers=headers).status_code == 403


def test_stage_portrait_browser_view_in_evaluation_and_archive(tmp_path: Path) -> None:
    database = tmp_path / "aqp.sqlite3"
    with ZipFile(Path(__file__).resolve().parents[2] / "demo/aqp-demo.zip") as archive:
        database.write_bytes(archive.read("aqp.sqlite3"))
    migrate(database)
    with connection(database) as db:
        admin = create_user(db, "stage-browser", "Synthetic-stage-pass1!", ["platform_admin"])
        db.execute("UPDATE users SET school_full=1,school_view=1 WHERE id=?", (admin,))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_app(database), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15
        while not server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("fixture server timeout")
            time.sleep(0.05)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{port}")
            page.get_by_label("学号 / 工号 / 管理员账号", exact=True).fill("stage-browser")
            page.get_by_label("密码", exact=True).fill("Synthetic-stage-pass1!")
            page.get_by_role("button", name="登录平台").click()
            expect(page.get_by_role("heading", name="拔尖人才评价")).to_be_visible()

            institute = page.get_by_role("region", name="研究院总体画像").filter(visible=True)
            expect(institute).to_be_visible()
            institute.get_by_label("统计范围").select_option("due")
            expect(institute.get_by_role("row").filter(has_text="论文评阅期")).to_be_visible()

            select = page.get_by_label("学生研究编号", exact=True)
            timeline_requests = []
            def empty_timeline(route):
                timeline_requests.append(route.request.url)
                route.fulfill(json={"timeline": []})
            page.route("**/api/process-insights/students/**", empty_timeline)
            select.select_option("1")
            expect(page.get_by_text("暂无成长时间线记录。")).to_be_visible()
            assert "include_attribution=false" in timeline_requests[-1]
            page.unroute("**/api/process-insights/students/**")
            page.route("**/api/process-insights/students/**", lambda route: route.fulfill(status=503))
            select.select_option("2")
            expect(page.get_by_text("成长时间线加载失败，请刷新后重试。")).to_be_visible()
            select.select_option("1")
            portrait = page.get_by_role("region", name="阶段评分与个人画像")
            expect(portrait).to_be_visible()
            from docx import Document

            with page.expect_download() as download:
                portrait.get_by_role("link", name="导出评审意见书（Word）").click()
            assert download.value.suggested_filename.startswith("专家评审意见书_")
            output = tmp_path / "review.docx"
            download.value.save_as(output)
            assert any("研究生阶段专家评审意见书" in p.text for p in Document(output).paragraphs)
            review = portrait.get_by_role("region", name="专家复核")
            review.get_by_label("复核理由").fill("浏览器模拟复核依据")
            review.get_by_role("button", name="保存专家复核").click()
            expect(review.get_by_text("浏览器模拟复核依据", exact=True)).to_be_visible()
            page.evaluate("history.replaceState(null, '', location.pathname)")
            page.evaluate("location.hash = '/reports'")
            expect(page.get_by_role("heading", level=1)).not_to_have_text("拔尖人才评价")
            page.go_back()
            expect(page.get_by_role("heading", level=1)).to_have_text("拔尖人才评价")
            page.evaluate("location.hash = '/triclass'")
            expect(page.get_by_role("img", name="概率校准可靠性曲线图（Reliability Diagram）")).to_be_visible()
            page.route("**/api/triclass/train", lambda route: route.fulfill(json={"metrics": {}}))
            page.reload()
            expect(page.get_by_text("训练接口缺少验证字段，无法展示或导出完整报告。")).to_be_visible()
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
