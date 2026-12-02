"""Public stage portrait and browser rendering over the bundled synthetic student archive."""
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


def test_stage_portraits_through_student_archive(tmp_path: Path) -> None:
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
        assert client.get(url.format(73), params={"mode": "official"}).status_code == 422
        with connection(database) as db:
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
            expect(page.get_by_role("heading", name="Agent 智能问答")).to_be_visible()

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
            expect(portrait.get_by_text("建议列为候选", exact=True)).to_be_visible()
            expect(portrait.get_by_role("heading", name="培养进度预警 · 模拟口径")).to_be_visible()
            expect(portrait.get_by_text("中期检查 · 截止 2025-06-20 · 逾期未完成")).to_be_visible()

            select.select_option("74")
            expect(portrait.get_by_text("计入科研后的综合试算 69.4")).to_be_visible()
            expect(portrait.get_by_role("row", name="模拟合著论文：联合实验 论文 · stage-demo-shared 第2位 · 第二作者 已计分 8 4 2024 · 模拟信息研究 · 采用 模拟 SCI 目录 8分 · 署名折算 0.5 倍 目录命中 · 模拟 SCI 目录 8分、模拟核心目录 6分")).to_be_visible()

            select.select_option("49")
            expect(portrait.get_by_role("cell", name="目录待补齐", exact=True).first).to_be_visible()
            expect(portrait.get_by_text("评阅状态：必需材料待补（权重 40% · 暂缓阶段总分）")).to_be_visible()

            select.select_option("50")
            expect(portrait.get_by_text("阶段综合分 85 · 规则版本 stage-demo-v1")).to_be_visible()
            expect(portrait.get_by_text("评阅状态：已计分 · 评阅得分 82.5（权重 40%） · 标准版本 thesis-demo-v1")).to_be_visible()
            expect(portrait.get_by_role("cell", name="选题与研究意义", exact=True)).to_be_visible()
            expect(portrait.get_by_text("原文摘录：“1 Introduction”")).to_be_visible()

            page.get_by_role("button", name="基础导入与学生档案", exact=True).click()
            page.get_by_label("查找学生档案", exact=True).fill("陈知夏")
            page.get_by_role("button", name="查找学生", exact=True).click()
            page.get_by_role("row").filter(has_text="陈知夏").get_by_role("button", name="查看来源").click()
            archive_portrait = page.get_by_role("region", name="阶段评分与个人画像")
            expect(archive_portrait.get_by_text("可见成果已核定小计 22 分 · research-demo-v1")).to_be_visible()
            expect(archive_portrait.get_by_text("学位论文评阅状态：本阶段不适用（权重 0%）")).to_be_visible()

            page.get_by_label("查找学生档案", exact=True).fill("林一帆")
            page.get_by_role("button", name="查找学生", exact=True).click()
            page.get_by_role("row").filter(has_text="林一帆").get_by_role("button", name="查看来源").click()
            expect(archive_portrait.get_by_text("评阅状态：已计分 · 评阅得分 82.5（权重 40%） · 标准版本 thesis-demo-v1")).to_be_visible()
            browser.close()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
