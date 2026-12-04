"""Public acceptance tests for thesis review scoring, model boundary, and stage integration."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from aqp import model_connection
from aqp.accounts import create_user
from aqp.app import create_app
from aqp.paper_worker import run_once
from aqp.store import connection, migrate
from fastapi.testclient import TestClient
from test_papers import text_pdf


def _extract_demo(tmp_path: Path, with_attachments: bool = False) -> Path:
    database = tmp_path / "aqp.sqlite3"
    bundle = Path(__file__).resolve().parents[2] / "demo/aqp-demo.zip"
    with ZipFile(bundle) as archive:
        database.write_bytes(archive.read("aqp.sqlite3"))
        if with_attachments:
            attachments_dir = tmp_path / "attachments"
            attachments_dir.mkdir(exist_ok=True)
            for member in archive.namelist():
                if member.startswith("attachments/") and not member.endswith("/"):
                    target = attachments_dir / Path(member).name
                    target.write_bytes(archive.read(member))
    migrate(database)
    return database


def _login_admin(client: TestClient, database: Path, username: str = "thesis-admin") -> tuple[int, dict[str, str]]:
    with connection(database) as db:
        admin_id = create_user(db, username, "Synthetic-thesis-pass1!", ["platform_admin"])
        db.execute("UPDATE users SET school_full=1,school_view=1 WHERE id=?", (admin_id,))
    login = client.post(
        "/api/login",
        json={"username": username, "password": "Synthetic-thesis-pass1!"},
    )
    assert login.status_code == 200, login.text
    return admin_id, {"X-CSRF-Token": login.json()["csrf_token"]}


def test_thesis_review_portrait_stages_missing_and_permissions(tmp_path):
    database = _extract_demo(tmp_path)
    with TestClient(create_app(database)) as client:
        admin_id, _ = _login_admin(client, database)
        url = "/api/students/{}/stage-evaluation"

        first = client.get(url.format(73)).json()
        peer = client.get(url.format(74)).json()
        missing = client.get(url.format(49)).json()
        complete = client.get(url.format(50)).json()

        # Existing stage totals for the four demo students must remain unchanged.
        assert first["total"] == 82.5
        assert peer["total"] == 77
        assert peer["research_weighted_total"] == 77
        assert missing["total"] is None
        assert complete["total"] == 84.65

        # Midterm students: thesis review is not applicable at this stage.
        for midterm in (first, peer):
            assert midterm["thesis_status"] == "本阶段不适用"
            assert midterm["thesis_weight"] == 0
            assert midterm["thesis_score"] is None
            assert midterm["thesis_items"] == []
            assert midterm["thesis_paper"]["version_id"] > 0
            assert midterm["thesis_restricted"] is False
            assert midterm["items"][3]["status"] == "本阶段不适用"
            assert "模拟口径" in midterm["thesis_expert_notice"]
            assert "专家确认" in midterm["thesis_expert_notice"]

        # Thesis-review stage with missing review material: deferred total.
        assert missing["thesis_status"] == "必需材料待补"
        assert missing["thesis_weight"] == 30
        assert missing["thesis_score"] is None
        assert missing["thesis_items"] == []
        assert missing["thesis_restricted"] is False
        assert missing["thesis_paper"]["version_id"] == 45
        assert missing["thesis_paper"]["title"] == "面向科学文献的信息抽取研究"
        assert missing["items"][3]["status"] == "必需材料待补"
        assert missing["total"] is None

        # Thesis-review stage with verified simulated review: scored with evidence.
        assert complete["thesis_status"] == "已计分"
        assert complete["thesis_weight"] == 30
        assert complete["thesis_score"] == 82.5
        assert complete["thesis_version"] == "thesis-demo-v1"
        assert complete["thesis_restricted"] is False
        assert complete["thesis_paper"]["version_id"] == 46
        assert complete["thesis_paper"]["title"] == "联邦学习的非独立同分布优化研究"
        assert complete["thesis_review_id"] is not None
        assert "模拟口径" in complete["thesis_source"]
        assert "专家确认" in complete["thesis_source"]
        assert complete["thesis_summary"].strip()
        assert len(complete["thesis_items"]) == 4
        assert sum(item["weight"] for item in complete["thesis_items"]) == 100
        weighted = round(
            sum(item["score"] * item["weight"] / 100 for item in complete["thesis_items"]),
            2,
        )
        assert weighted == 82.5
        with connection(database) as db:
            pages = json.loads(
                db.execute("SELECT result FROM paper_versions WHERE id=46").fetchone()["result"]
            )["pages"]
        for item in complete["thesis_items"]:
            assert item["status"] == "已核验"
            assert item["comment"].strip()
            ev = item["evidence"]
            assert ev is not None
            assert ev["page"] == 1
            assert any(p["page"] == ev["page"] and ev["quote"] in p["text"] for p in pages)

        # Unconfigured thesis rubric: midterm unaffected, review-stage defers total.
        with connection(database) as db:
            db.execute("UPDATE simulation_thesis_rubrics SET stage_version='other-stage-v2' WHERE stage_version='stage-demo-v2'")
        midterm_unconfigured = client.get(url.format(73)).json()
        assert midterm_unconfigured["total"] == 82.5
        assert midterm_unconfigured["thesis_status"] == "本阶段不适用"
        review_unconfigured = client.get(url.format(50)).json()
        assert review_unconfigured["thesis_version"] is None
        assert review_unconfigured["thesis_status"] == "必需材料待补"
        assert review_unconfigured["thesis_score"] is None
        assert review_unconfigured["total"] is None
        with connection(database) as db:
            db.execute("UPDATE simulation_thesis_rubrics SET stage_version='stage-demo-v2' WHERE stage_version='other-stage-v2'")

        # Permission enforcement: missing papers grants must hide thesis data and withhold total.
        with connection(database) as db:
            db.execute("UPDATE users SET school_full=0,school_view=0 WHERE id=?", (admin_id,))
            for category in ("basic", "mentor_groups", "talent_evaluation"):
                for op in ("view", "identity", "analyze"):
                    db.execute(
                        "INSERT INTO grants SELECT ?,?,?,college,major FROM students WHERE id=50",
                        (admin_id, category, op),
                    )
        restricted = client.get(url.format(50)).json()
        assert restricted["thesis_restricted"] is True
        assert restricted["thesis_status"] == "授权不足"
        assert restricted["thesis_score"] is None
        assert restricted["thesis_items"] == []
        assert restricted["thesis_paper"] is None
        assert restricted["total"] is None

        # Partial papers grant (without analyze) must still be restricted.
        with connection(database) as db:
            for op in ("view", "identity"):
                db.execute(
                    "INSERT INTO grants SELECT ?,?,?,college,major FROM students WHERE id=50",
                    (admin_id, "papers", op),
                )
        still_restricted = client.get(url.format(50)).json()
        assert still_restricted["thesis_restricted"] is True
        assert still_restricted["total"] is None

        # Granting papers analyze completes view/identity/analyze set and restores access.
        with connection(database) as db:
            db.execute(
                "INSERT INTO grants SELECT ?,?,?,college,major FROM students WHERE id=50",
                (admin_id, "papers", "analyze"),
            )
        restored = client.get(url.format(50)).json()
        assert restored["thesis_restricted"] is False
        assert restored["thesis_score"] == 82.5
        assert restored["total"] is None  # Research-output grants are still missing.


def test_approved_model_thesis_review_boundary_quotes_and_recalculation(tmp_path, monkeypatch):
    database = _extract_demo(tmp_path, with_attachments=True)
    with TestClient(create_app(database)) as client:
        admin_id, headers = _login_admin(client, database, username="thesis-model-admin")
        review_url = "/api/papers/45/thesis-review"
        portrait_url = "/api/students/49/stage-evaluation"

        sent: list[str] = []
        monkeypatch.setattr(
            model_connection,
            "default_runner",
            lambda config, text: sent.append(text) or "{}",
        )

        # 1. Demo DB model config only allows ["agent"]; papers purpose is disabled.
        disabled = client.post(review_url, headers=headers)
        assert disabled.status_code == 200, disabled.text
        assert disabled.json()["status"] == "disabled"
        assert disabled.json()["overall_score"] is None
        assert sent == []
        portrait = client.get(portrait_url).json()
        assert portrait["thesis_status"] == "必需材料待补"
        assert portrait["total"] is None

        # 2. ADR 0003: External Bailian model is blocked for papers purpose when a different DB is bound.
        monkeypatch.setenv("AQP_BAILIAN_AGENT_DB", str(tmp_path / "other.sqlite3"))
        monkeypatch.setenv("AQP_MODEL_KEY_BAILIAN", "Synthetic-secret")
        cfg_version = client.get("/api/model/config").json()["version"]
        assert (
            client.put(
                "/api/model/config",
                headers=headers,
                json={
                    "expected_version": cfg_version,
                    "enabled": True,
                    "approved": True,
                    "external_authorized": True,
                    "approval_reference": "Synthetic boundary test",
                    "endpoint": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                    "model": "qwen3.8-max-0902",
                    "key_env": "AQP_MODEL_KEY_BAILIAN",
                    "allowed_purposes": ["agent", "papers"],
                },
            ).status_code
            == 200
        )
        fixture_token = model_connection.synthetic_fixture_db.set(database.resolve())
        try:
            blocked = client.post(review_url, headers=headers)
        finally:
            model_connection.synthetic_fixture_db.reset(fixture_token)
        assert blocked.status_code == 200, blocked.text
        assert blocked.json()["status"] == "failed"
        assert blocked.json()["overall_score"] is None
        assert sent == []

        # 3. Bind this demo database to the approved Bailian endpoint.
        monkeypatch.setenv("AQP_BAILIAN_AGENT_DB", str(database))
        cfg_version = client.get("/api/model/config").json()["version"]
        assert (
            client.put(
                "/api/model/config",
                headers=headers,
                json={
                    "expected_version": cfg_version,
                    "enabled": True,
                    "approved": True,
                    "approval_reference": "Synthetic Bailian model test",
                    "external_authorized": True,
                    "endpoint": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                    "model": "qwen-plus",
                    "allowed_purposes": ["papers"],
                },
            ).status_code
            == 200
        )

        # 4. Fabricated quote on one criterion -> partial, marked 原因待核, total remains deferred.
        def partial_runner(config, text):
            sent.append(text)
            assert "经验丰富的研究生学位论文盲审评阅专家" in text
            assert "文献综述与理论基础" in text
            assert "1 Introduction" in text
            return json.dumps(
                {
                    "summary": "存在一项无法核验的引用",
                    "items": {
                        "topic_significance": {
                            "score": 88,
                            "comment": "引言明确研究问题",
                            "page": 1,
                            "section": "1 Introduction",
                            "quote": "1 Introduction",
                        },
                        "literature_foundation": {
                            "score": 88, "comment": "交代研究基础", "page": 1, "quote": "References",
                        },
                        "methodology_rigor": {
                            "score": 85,
                            "comment": "方法部分清晰",
                            "page": 1,
                            "section": "2 Experimental Method",
                            "quote": "2 Experimental Method",
                        },
                        "innovation_contribution": {
                            "score": 92,
                            "comment": "虚构依据测试",
                            "page": 1,
                            "quote": "不存在于原文的伪造引文",
                        },
                        "writing_structure": {
                            "score": 82,
                            "comment": "结构规范",
                            "page": 1,
                            "section": "References",
                            "quote": "References",
                        },
                    },
                },
                ensure_ascii=False,
            )

        monkeypatch.setattr(model_connection, "default_runner", partial_runner)
        partial = client.post(review_url, headers=headers)
        assert partial.status_code == 200, partial.text
        partial_data = partial.json()
        assert partial_data["status"] == "partial"
        assert partial_data["overall_score"] is None
        items_by_key = {item["key"]: item for item in partial_data["items"]}
        assert items_by_key["topic_significance"]["status"] == "已核验"
        assert items_by_key["innovation_contribution"]["status"] == "原因待核"
        assert items_by_key["innovation_contribution"]["score"] is None
        assert items_by_key["innovation_contribution"]["evidence"] is None
        portrait_partial = client.get(portrait_url).json()
        assert portrait_partial["thesis_status"] == "必需材料待补"
        assert portrait_partial["thesis_score"] is None
        assert portrait_partial["total"] is None
        assert any(i["status"] == "原因待核" for i in portrait_partial["thesis_items"])

        # 5. All verified quotes -> succeeded, overall score calculated and stage total computed.
        def valid_runner(config, text):
            sent.append(text)
            return json.dumps(
                {
                    "summary": "获准本地模型模拟评阅完成，全部维度具备原文页序依据。",
                    "items": {
                        "topic_significance": {
                            "score": 90,
                            "comment": "选题紧扣科学文献信息抽取",
                            "page": 1,
                            "section": "1 Introduction",
                            "quote": "1 Introduction",
                        },
                        "literature_foundation": {
                            "score": 88, "comment": "交代研究基础", "page": 1, "quote": "References",
                        },
                        "methodology_rigor": {
                            "score": 88,
                            "comment": "实验方法设计合理",
                            "page": 1,
                            "section": "2 Experimental Method",
                            "quote": "2 Experimental Method",
                        },
                        "innovation_contribution": {
                            "score": 86,
                            "comment": "结论凝练核心贡献",
                            "page": 1,
                            "section": "3 Conclusion",
                            "quote": "3 Conclusion",
                        },
                        "writing_structure": {
                            "score": 84,
                            "comment": "参考文献与章节结构完整",
                            "page": 1,
                            "section": "References",
                            "quote": "References",
                        },
                    },
                },
                ensure_ascii=False,
            )

        monkeypatch.setattr(model_connection, "default_runner", valid_runner)
        succeeded = client.post(review_url, headers=headers)
        assert succeeded.status_code == 200, succeeded.text
        succ_data = succeeded.json()
        assert len(succ_data["items"]) == 5
        assert succ_data["rubric_version"] == "thesis-demo-v2"
        assert succ_data["status"] == "succeeded"
        assert succ_data["overall_score"] == 87.2
        assert succ_data["model"] == "qwen-plus"
        portrait_scored = client.get(portrait_url).json()
        assert portrait_scored["thesis_status"] == "已计分"
        assert portrait_scored["thesis_score"] == 87.2
        assert portrait_scored["total"] == 84.66
        assert "qwen-plus" in portrait_scored["thesis_source"]
        assert "模拟口径" in portrait_scored["thesis_source"]

        # 6. Provider error preserves prior verified score and never leaks error text.
        def failing_runner(config, text):
            raise TimeoutError("sensitive-provider-secret")

        monkeypatch.setattr(model_connection, "default_runner", failing_runner)
        failed = client.post(review_url, headers=headers)
        assert failed.status_code == 200
        assert failed.json()["status"] == "failed"
        assert "sensitive-provider-secret" not in failed.text

        history = client.get(review_url)
        assert history.status_code == 200
        runs = history.json()["items"]
        assert len(runs) == 5
        assert [r["status"] for r in runs] == ["failed", "succeeded", "partial", "failed", "disabled"]
        assert "sensitive-provider-secret" not in history.text

        still_scored = client.get(portrait_url).json()
        assert still_scored["thesis_score"] == 87.2
        assert still_scored["total"] == 84.66

        # 7. Uploading a newer thesis version supersedes v1 until v2 is reviewed.
        upload = client.post(
            "/api/papers",
            headers=headers,
            data={
                "student_id": 49,
                "expected_version": 1,
                "covered_student_ids": "[49]",
                "title": "面向科学文献的信息抽取研究（修订稿）",
            },
            files={"file": ("v2.pdf", text_pdf())},
        )
        assert upload.status_code == 200, upload.text
        assert run_once(database)
        superseded = client.get(portrait_url).json()
        assert superseded["thesis_paper"]["version"] == 2
        assert superseded["thesis_status"] == "必需材料待补"
        assert superseded["thesis_score"] is None
        assert superseded["total"] is None

        # 8. Paper thesis review endpoints enforce papers grants.
        with connection(database) as db:
            db.execute("UPDATE users SET school_full=0,school_view=0 WHERE id=?", (admin_id,))
        assert client.get(review_url).status_code == 403
        assert client.post(review_url, headers=headers).status_code == 403


def _approve_papers_model(client, headers, database, monkeypatch):
    """Bind the demo database to an approved model allowed to review papers (same as the boundary test)."""
    monkeypatch.setenv("AQP_BAILIAN_AGENT_DB", str(database))
    monkeypatch.setenv("AQP_MODEL_KEY_BAILIAN", "Synthetic-secret")
    cfg_version = client.get("/api/model/config").json()["version"]
    assert (
        client.put(
            "/api/model/config",
            headers=headers,
            json={
                "expected_version": cfg_version,
                "enabled": True,
                "approved": True,
                "approval_reference": "Synthetic role isolation test",
                "external_authorized": True,
                "endpoint": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "model": "qwen-plus",
                "allowed_purposes": ["papers"],
            },
        ).status_code
        == 200
    )


def _uniform_runner(score: float):
    """Approved-model stub: every rubric criterion gets the same verified score, so the total equals it."""

    def runner(config, text):
        rubric = json.loads(text.split("RUBRIC JSON: ", 1)[1].split(" SOURCE JSON: ", 1)[0])
        pages = json.loads(text.split(" SOURCE JSON: ", 1)[1])
        quote = next(
            line.strip() for page in pages for line in page["text"].splitlines() if line.strip()
        )
        page = next(page["page"] for page in pages if quote in page["text"])
        return json.dumps(
            {
                "summary": "合成评阅",
                "items": {
                    c["key"]: {
                        "score": score,
                        "comment": f"合成评语 {c['key']}",
                        "page": page,
                        "quote": quote,
                    }
                    for c in rubric
                },
            },
            ensure_ascii=False,
        )

    return runner


def _review_stage_student(client: TestClient, database: Path) -> tuple[int, int]:
    """A review-stage student whose latest thesis is parsed, as (student_id, version_id)."""
    with connection(database) as db:
        candidates = db.execute(
            """SELECT s.student_id AS student_id, p.id AS version_id
               FROM stage_simulation_students s
               JOIN stage_simulation_rules r USING (cycle, stage)
               JOIN paper_versions p ON p.student_id = s.student_id
               WHERE r.thesis_weight > 0 AND p.status='succeeded' AND p.result IS NOT NULL
               ORDER BY s.student_id, p.version DESC"""
        ).fetchall()
    for row in candidates:
        portrait = client.get(f"/api/students/{row['student_id']}/stage-evaluation").json()
        if (
            portrait["thesis_weight"] > 0
            and (portrait.get("thesis_paper") or {}).get("version_id") == row["version_id"]
        ):
            return row["student_id"], row["version_id"]
    pytest.skip("demo bundle has no parsed thesis for a review-stage student")


def test_strict_and_mentor_reviews_never_override_portrait_thesis_score(tmp_path, monkeypatch):
    database = _extract_demo(tmp_path, with_attachments=True)
    with TestClient(create_app(database)) as client:
        _, headers = _login_admin(client, database, username="thesis-role-admin")
        _approve_papers_model(client, headers, database, monkeypatch)
        student_id, version_id = _review_stage_student(client, database)
        review_url = f"/api/papers/{version_id}/thesis-review"
        portrait_url = f"/api/students/{student_id}/stage-evaluation"

        monkeypatch.setattr(model_connection, "default_runner", _uniform_runner(90))
        standard = client.post(review_url, headers=headers).json()
        assert standard["status"] == "succeeded" and standard["review_role"] == "standard"
        scored = client.get(portrait_url).json()
        assert scored["thesis_status"] == "已计分" and scored["thesis_score"] == 90
        assert scored["thesis_review_id"] == standard["id"]
        assert scored["total"] == round(
            sum(i["score"] * i["weight"] / 100 for i in scored["items"]), 2
        )

        # Newer reference-only runs stay in the workbench history but never reach the portrait.
        for role in ("strict", "mentor"):
            monkeypatch.setattr(model_connection, "default_runner", _uniform_runner(40))
            reference = client.post(
                review_url, params={"role": role}, headers=headers
            ).json()
            assert reference["status"] == "succeeded" and reference["review_role"] == role
            assert reference["overall_score"] == 40
            portrait = client.get(portrait_url).json()
            assert portrait["thesis_score"] == 90
            assert portrait["thesis_review_id"] == standard["id"]
            assert portrait["total"] == scored["total"]
        roles = [run["review_role"] for run in client.get(review_url).json()["items"][:3]]
        assert roles == ["mentor", "strict", "standard"]

        # A newer thesis version: without a blind review only the seeded simulated score may show.
        with connection(database) as db:
            current, fallback = db.execute(
                "SELECT (SELECT COALESCE(MAX(version),0) FROM paper_versions WHERE student_id=?),"
                " thesis_score FROM stage_simulation_students WHERE student_id=?",
                (student_id, student_id),
            ).fetchone()
        upload = client.post(
            "/api/papers",
            headers=headers,
            data={
                "student_id": student_id,
                "expected_version": current,
                "covered_student_ids": json.dumps([student_id]),
                "title": "合成修订稿",
            },
            files={"file": ("revision.pdf", text_pdf())},
        )
        assert upload.status_code == 200, upload.text
        assert run_once(database)
        version_url = f"/api/papers/{upload.json()['id']}/thesis-review"

        def assert_reference_ignored(portrait: dict, reference: dict) -> None:
            assert portrait["thesis_paper"]["version_id"] == upload.json()["id"]
            assert portrait["thesis_score"] != reference["overall_score"]
            if fallback is None:
                assert portrait["thesis_status"] == "必需材料待补"
                assert portrait["thesis_score"] is None and portrait["total"] is None
            else:
                assert portrait["thesis_status"] == "已计分"
                assert portrait["thesis_score"] == fallback
                assert portrait["thesis_source"] == "模拟论文评阅记录"

        strict_only = client.post(
            version_url, params={"role": "strict"}, headers=headers
        ).json()
        assert strict_only["status"] == "succeeded"
        portrait = client.get(portrait_url).json()
        assert_reference_ignored(portrait, strict_only)
        assert portrait["thesis_review_id"] is None

        # A failed standard run is the latest blind review shown instead of the strict success.
        def failing_runner(config, text):
            raise TimeoutError("synthetic provider failure")

        monkeypatch.setattr(model_connection, "default_runner", failing_runner)
        failed = client.post(version_url, headers=headers).json()
        assert failed["status"] == "failed"
        portrait = client.get(portrait_url).json()
        assert_reference_ignored(portrait, strict_only)
        assert portrait["thesis_review_id"] == failed["id"]

        # Rows written before review_role existed still count as blind reviews.
        monkeypatch.setattr(model_connection, "default_runner", _uniform_runner(75))
        standard_v2 = client.post(version_url, headers=headers).json()
        assert standard_v2["status"] == "succeeded"
        assert client.get(portrait_url).json()["thesis_score"] == 75
        with connection(database) as db:
            row = db.execute(
                "SELECT * FROM paper_thesis_reviews WHERE id=?", (standard_v2["id"],)
            ).fetchone()
            legacy = json.loads(row["result"])
            legacy.pop("review_role")
            legacy.pop("review_role_label")
            for item in legacy["items"]:
                item["score"] = 80.0
            legacy_id = db.execute(
                """INSERT INTO paper_thesis_reviews(
                       version_id, rubric_version, actor_id, created_at, status, source,
                       model, model_config_version, parser_config, overall_score, summary, result
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    row["version_id"],
                    row["rubric_version"],
                    row["actor_id"],
                    row["created_at"],
                    "succeeded",
                    row["source"],
                    row["model"],
                    row["model_config_version"],
                    row["parser_config"],
                    80.0,
                    "无 review_role 的旧记录",
                    json.dumps(legacy, ensure_ascii=False),
                ),
            ).lastrowid
        legacy_portrait = client.get(portrait_url).json()
        assert legacy_portrait["thesis_status"] == "已计分"
        assert legacy_portrait["thesis_score"] == 80
        assert legacy_portrait["thesis_review_id"] == legacy_id


def test_stage_dossier_exports_word_document(tmp_path):
    from io import BytesIO

    from docx import Document

    database = _extract_demo(tmp_path)
    with TestClient(create_app(database)) as client:
        _login_admin(client, database, username="thesis-dossier-admin")
        with connection(database) as db:
            ids = [
                row[0]
                for row in db.execute(
                    "SELECT student_id FROM stage_simulation_students ORDER BY student_id"
                )
            ]
        student_id = next(
            (
                i
                for i in ids
                if client.get(f"/api/students/{i}/stage-evaluation").status_code == 200
            ),
            None,
        )
        assert student_id is not None
        response = client.get(f"/api/students/{student_id}/stage-evaluation/dossier")
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        text = "\n".join(p.text for p in Document(BytesIO(response.content)).paragraphs)
        assert "研究生阶段专家评审意见书" in text
        assert "层次/年级：" in text
