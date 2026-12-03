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
        assert client.get(url.format(73)).status_code == 401
        login = client.post("/api/login", json={
            "username": "stage-admin", "password": "Synthetic-stage-pass1!"
        })
        assert login.status_code == 200
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}
        portraits = []
        for student in (73, 74, 49, 50):
            response = client.get(url.format(student))
            assert response.status_code == 200, response.text
            portraits.append(response.json())
        first, peer, missing, complete = portraits
        for portrait, tier in zip(
            portraits, ("普通学生", "普通学生", None, "普通学生"), strict=True
        ):
            comparison = portrait["review_comparison"]
            assert portrait["score_tier"] == comparison["rule_tier"] == tier
            assert comparison["rule_threshold"] == 90
            assert comparison["rule_pass_threshold"] == 60
            assert comparison["rule_recommended"] is (False if tier else None)
        assert first["review_comparison"]["status"] == "存在分歧"
        assert first["review_comparison"]["candidate_evidence"]["progress_score"] == 80
        assert missing["review_comparison"]["status"] == "原因待核"
        review_url = url.format(73) + "/reviews"
        explanation_url = url.format(73) + "/explanation"
        assert client.post(explanation_url, headers=headers).status_code == 503

        def explain(config: object, prompt: str) -> str:
            assert "progress_score" in prompt and "stage-admin" not in prompt and "陈知夏" not in prompt
            assert "journal_scoring" in prompt and "rp-23501001" not in prompt and "结合培养进展复核" not in prompt
            assert "23501001" not in prompt and "已补充复核依据" not in prompt
            instructions, raw_facts = prompt.rsplit("\n", 1)
            for heading in ("1. 综合定档：", "2. 优势表现：", "3. 待提升与复核建议："):
                assert heading in instructions
            facts = json.loads(raw_facts)
            assert facts["comparison"] == {
                "rule_total": 82, "rule_tier": "普通学生", "rule_threshold": 90,
                "rule_pass_threshold": 60, "candidate_recommended": True,
                "status": "存在分歧", "progress_score": 80,
            }
            assert facts["overdue_nodes"] == ["中期检查"]
            assert facts["research_confirmed_points"] == 22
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
        history = client.get(url.format(73)).json()["review_history"]
        assert [entry["reason"] for entry in history] == ["已补充复核依据", "结合培养进展复核"]
        assert history[0]["reviewer"] == "stage-admin" and history[0]["reviewed_at"]
        assert history[0]["snapshot"]["comparison"] == first["review_comparison"]
        assert client.get(url.format(74)).json()["review_history"] == []
        assert client.post(explanation_url, headers=headers).status_code == 200
        assert first["candidate_mode"] == first["warning_mode"] == "simulation"
        assert first["candidate_recommended"] is True
        assert set(first["candidate_models"]) == {"decision_tree", "neural_network"}
        assert first["candidate_evidence"]["progress_score"] == 80
        assert first["warning_triggered"] is True
        assert first["warning_nodes"][0]["node"] == "中期检查"
        assert peer["candidate_recommended"] is False
        assert peer["warning_triggered"] is False
        with connection(database) as db:
            db.execute("INSERT INTO simulation_candidate_progress VALUES (73, '2024–2025', '2025-07-01', 0)")
            db.execute("INSERT INTO simulation_warning_completions VALUES (73, '2024–2025', '中期检查', '2025-07-01')")
            db.execute("UPDATE simulation_warning_nodes SET due_on='2025-06-30' WHERE student_id=73")
        updated = client.get(url.format(73)).json()
        assert updated["candidate_evidence"] == first["candidate_evidence"]
        assert updated["candidate_models"] == first["candidate_models"]
        assert updated["warning_triggered"] is False
        with connection(database) as db:
            db.execute("UPDATE simulation_warning_nodes SET due_on='2025-06-29' WHERE student_id=73")
        assert client.get(url.format(73)).json()["warning_triggered"] is True
        with connection(database) as db:
            db.execute("UPDATE simulation_warning_completions SET recorded_on='2025-06-30' WHERE student_id=73")
        assert client.get(url.format(73)).json()["warning_triggered"] is False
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
        for progress, total, tier in (
            (52.5, 60, "普通学生"), (52.49, 59.99, "预警学生"), (90, 90, "拔尖学生"),
        ):
            with connection(database) as db:
                db.execute("UPDATE stage_simulation_students SET progress_score=? WHERE student_id=73", (progress,))
            scored = client.get(url.format(73)).json()
            assert scored["total"] == total
            assert scored["score_tier"] == scored["review_comparison"]["rule_tier"] == tier
            assert scored["review_comparison"]["rule_recommended"] is (total >= 90)
        assert client.get(url.format(73), params={"mode": "official"}).status_code == 422
        with connection(database) as db:
            db.execute("UPDATE stage_simulation_students SET progress_score=80 WHERE student_id=73")
            db.execute("UPDATE simulation_research_rules SET stage_version='other-stage-v1'")
        unconfigured = client.get(url.format(73))
        assert unconfigured.status_code == 200
        assert unconfigured.json()["total"] == 82
        assert unconfigured.json()["research_version"] is None
        assert unconfigured.json()["research_weighted_total"] is None
        with connection(database) as db:
            db.execute("UPDATE simulation_research_rules SET stage_version='stage-demo-v1'")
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
        assert client.post(review_url, json=body, headers=headers).status_code == 403
        with connection(database) as db:
            db.execute("UPDATE research_groups SET major='外部专业' WHERE group_number='RG101'")
        assert client.get(url.format(73)).status_code == 403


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
            page.get_by_label("用户名", exact=True).fill("stage-browser")
            page.get_by_label("密码", exact=True).fill("Synthetic-stage-pass1!")
            page.get_by_role("button", name="登录平台").click()
            expect(page.get_by_role("heading", name="拔尖人才模拟评价")).to_be_visible()

            page.get_by_role("button", name="拔尖人才模拟评价", exact=True).click()
            institute = page.get_by_role("region", name="研究院总体画像").filter(visible=True)
            expect(institute.get_by_text("陈知夏", exact=True)).to_be_visible()
            expect(institute.get_by_text("模拟口径 · 2024–2025", exact=True)).to_be_visible()
            thesis_stage = institute.get_by_role("row").filter(has_text="论文评阅期")
            warning_cell = thesis_stage.get_by_role("cell").nth(5)
            expect(warning_cell).to_have_text("0.0% (0/1)")
            institute.get_by_label("统计范围").select_option("due")
            expect(warning_cell).to_have_text("50.0% (1/2)")
            select = page.get_by_label("学生研究编号", exact=True)
            select.select_option("73")
            portrait = page.get_by_role("region", name="阶段评分与个人画像")
            expect(portrait.get_by_text("阶段综合分 82 · 规则版本 stage-demo-v1")).to_be_visible()
            expect(portrait.get_by_text("可见成果已核定小计 22 分 · research-demo-v1")).to_be_visible()
            expect(portrait.get_by_text("目录命中 · 模拟 SCI 目录 8分、模拟核心目录 6分").first).to_be_visible()
            expect(portrait.get_by_role("cell", name="待人工匹配", exact=True)).to_be_visible()
            expect(portrait.get_by_role("cell", name="确认未收录", exact=True)).to_be_visible()
            expect(portrait.get_by_role("cell", name="已授权", exact=True)).to_be_visible()
            expect(portrait.get_by_role("cell", name="已受理", exact=True)).to_be_visible()
            expect(portrait.get_by_role("heading", name="学位论文评阅 · 模拟口径")).to_be_visible()
            expect(portrait.get_by_text("学位论文评阅状态：本阶段不适用（权重 0%）")).to_be_visible()

            expect(portrait.get_by_role("heading", name="拔尖候选 · 模拟口径")).to_be_visible()
            expect(portrait.get_by_role("paragraph").get_by_text("建议列为候选", exact=True)).to_be_visible()
            expect(portrait.get_by_role("heading", name="培养进度预警 · 模拟口径")).to_be_visible()
            expect(portrait.get_by_text("中期检查 · 截止 2025-06-20 · 逾期未完成")).to_be_visible()
            review = portrait.get_by_role("region", name="专家复核")
            expect(review.get_by_text("存在分歧", exact=True)).to_be_visible()
            review.get_by_label("复核理由").fill("浏览器模拟复核依据")
            review.get_by_role("button", name="保存专家复核").click()
            expect(review.get_by_text("浏览器模拟复核依据", exact=True)).to_be_visible()

            select.select_option("74")
            expect(portrait.get_by_text("计入科研后的综合试算 69.4")).to_be_visible()
            expect(portrait.get_by_role("row", name="模拟合著论文：联合实验 论文 · stage-demo-shared 第2位 · 第二作者 已计分 8 4 2024 · 模拟信息研究 · 采用 模拟 SCI 目录 8分 · 署名折算 0.5 倍 目录命中 · 模拟 SCI 目录 8分、模拟核心目录 6分")).to_be_visible()

            select.select_option("49")
            expect(review.get_by_text("原因待核", exact=True)).to_be_visible()
            expect(portrait.get_by_role("cell", name="目录待补齐", exact=True).first).to_be_visible()
            expect(portrait.get_by_text("评阅状态：必需材料待补（权重 40% · 暂缓阶段总分）")).to_be_visible()

            select.select_option("50")
            expect(portrait.get_by_text("阶段综合分 85 · 规则版本 stage-demo-v1")).to_be_visible()
            expect(portrait.get_by_text("评阅状态：已计分 · 评阅得分 82.5（权重 40%） · 标准版本 thesis-demo-v1")).to_be_visible()
            expect(portrait.get_by_role("cell", name="选题与研究意义", exact=True)).to_be_visible()
            expect(portrait.get_by_text("原文摘录：“1 Introduction”")).to_be_visible()

            page.get_by_role("button", name="数据管理", exact=True).click()
            page.get_by_role("button", name="基础导入与学生档案", exact=True).click()
            page.get_by_label("查找学生档案", exact=True).fill("陈知夏")
            page.get_by_role("button", name="查找学生", exact=True).click()
            page.get_by_role("row").filter(has_text="陈知夏").get_by_role("button", name="查看来源").click()
            archive_portrait = page.get_by_role("region", name="阶段评分与个人画像")
            expect(archive_portrait.get_by_text("可见成果已核定小计 22 分 · research-demo-v1")).to_be_visible()
            expect(archive_portrait.get_by_text("学位论文评阅状态：本阶段不适用（权重 0%）")).to_be_visible()
            expect(archive_portrait.get_by_text("浏览器模拟复核依据", exact=True)).to_be_visible()

            page.get_by_label("查找学生档案", exact=True).fill("林一帆")
            page.get_by_role("button", name="查找学生", exact=True).click()
            page.get_by_role("row").filter(has_text="林一帆").get_by_role("button", name="查看来源").click()
            expect(archive_portrait.get_by_text("评阅状态：已计分 · 评阅得分 82.5（权重 40%） · 标准版本 thesis-demo-v1")).to_be_visible()
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
