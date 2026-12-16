"""Regression tests for the full-system code review Top 1-5 fixes."""
import json
from uuid import uuid4

from aqp.accounts import create_user
from aqp.candidate_warning import _stage_scores, candidate_warning_portrait
from aqp.stage_review_facts import _course_summary
from aqp.store import connection
from fastapi.testclient import TestClient
from test_accounts import client, login_admin  # noqa: F401
from test_students import workbook

COLLEGE = "示例学院"
MAJOR = "计算机"

MODEL_REPLY = json.dumps(
    {
        "overall_score": 91,
        "verdict": "良好·同意答辩",
        "summary": "合成综合评语。",
        "dimensions": [
            {"name": "科学问题", "score": 90, "comment": "合成"},
            {"name": "创新点", "score": 91, "comment": "合成"},
            {"name": "撰写质量", "score": 92, "comment": "合成"},
            {"name": "成果支撑度", "score": 90, "comment": "合成"},
        ],
    },
    ensure_ascii=False,
)


def _db_path(tmp_path):
    return tmp_path / "accounts.sqlite3"


def _admin_id(db) -> int:
    return int(db.execute("SELECT id FROM users WHERE username='trial-admin'").fetchone()[0])


def _grant(db_path, uid: int, category: str, operation: str, college: str = COLLEGE, major: str = MAJOR) -> None:
    with connection(db_path) as db:
        db.execute(
            "INSERT OR IGNORE INTO grants(user_id,category,operation,college,major) VALUES (?,?,?,?,?)",
            (uid, category, operation, college, major),
        )
        db.commit()


def _grant_ops(
    db_path,
    uid: int,
    categories,
    operations=("view", "identity", "analyze"),
    college: str = COLLEGE,
    major: str = MAJOR,
) -> None:
    for category in categories:
        for operation in operations:
            _grant(db_path, uid, category, operation, college, major)


def _insert_student(db, number: str, name: str, college: str = COLLEGE, major: str = MAJOR) -> int:
    return int(
        db.execute(
            """INSERT INTO students(research_id,student_number,name,college,major,level,entry_year,payload)
               VALUES (?,?,?,?,?,?,?,?)""",
            (f"R-{number}", number, name, college, major, "硕士", 2024, "{}"),
        ).lastrowid
    )


def _insert_paper(db, sid: int, title: str) -> int:
    return int(
        db.execute(
            """INSERT INTO paper_versions(student_id,version,title,level,discipline,year,relative_path,
                                          sha256,original_filename,size,covered_student_ids,created_at,status)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (sid, 1, title, "硕士", "计算机科学与技术", "2025", f"papers/{uuid4()}.pdf",
             "a" * 64, "thesis.pdf", 1024, "[]", 0, "succeeded"),
        ).lastrowid
    )


def _member_login(app, username: str, password: str) -> tuple[TestClient, dict[str, str]]:
    member = TestClient(app)
    response = member.post("/api/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return member, {"X-CSRF-Token": response.json()["csrf_token"]}


def _seed_mentor_group(db) -> tuple[int, int]:
    sid = _insert_student(db, "23590001", "复核测试生")
    mid = int(db.execute(
        "INSERT INTO mentor_directory(mentor_number,name,college,major) VALUES (?,?,?,?)",
        ("M-9001", "复核导师", COLLEGE, MAJOR),
    ).lastrowid)
    gid = int(db.execute(
        "INSERT INTO research_groups(group_number,name,college,major) VALUES (?,?,?,?)",
        ("RG-9001", "复核课题组", COLLEGE, MAJOR),
    ).lastrowid)
    db.execute(
        "INSERT INTO mentor_group_relations(student_id,mentor_id,group_id,start_date,source_department) VALUES (?,?,?,?,?)",
        (sid, mid, gid, "2024-09-01", "合成"),
    )
    vid = _insert_paper(db, sid, "复核测试论文")
    db.execute(
        """INSERT INTO paper_thesis_reviews(version_id,rubric_version,actor_id,created_at,status,source,
                                            model,model_config_version,parser_config,overall_score,summary,result)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (vid, "thesis-demo-v1", None, 0, "succeeded", "model", "qwen-sim", 1, "{}", 88.0,
         "合成盲审意见", json.dumps({"review_role": "standard"})),
    )
    return sid, vid


def _last_audit(db, action: str):
    return db.execute(
        "SELECT target, outcome, details FROM audit WHERE action=? ORDER BY id DESC LIMIT 1",
        (action,),
    ).fetchone()


# ---------------------------------------------------------------------------
# Top 1: thesis-insights permission and scope filtering
# ---------------------------------------------------------------------------


def test_mentor_group_blind_ability_masks_identity_and_score(client, tmp_path):  # noqa: F811
    login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        uid = create_user(db, "scoped-viewer", "Synthetic-viewer-pass1!", ["college_analyst"])
        _seed_mentor_group(db)
        db.commit()
    _grant_ops(db_path, uid, ("basic", "talent_evaluation"), college="其他学院", major="")
    _grant_ops(db_path, uid, ("mentor_groups",))
    viewer, _ = _member_login(client.app, "scoped-viewer", "Synthetic-viewer-pass1!")

    response = viewer.get("/api/thesis-insights/mentor-groups")
    assert response.status_code == 200, response.text
    group = response.json()["items"][0]
    assert group["group_number"] == "RG-9001"
    student = group["students"][0]
    assert student["name"] == "" and student["student_number"] == ""
    assert student["blind_score"] is None and group["mean_blind_score"] is None

    _grant_ops(db_path, uid, ("basic", "blind_reviews"))
    shown = viewer.get("/api/thesis-insights/mentor-groups").json()["items"][0]
    assert shown["students"][0]["name"] == "复核测试生"
    assert shown["students"][0]["student_number"] == "23590001"
    assert shown["students"][0]["blind_score"] == 88.0
    with connection(db_path) as db:
        assert _last_audit(db, "thesis_insights.mentor_groups")["outcome"] == "success"


def test_mentor_group_blind_ability_denies_without_grants(client, tmp_path):  # noqa: F811
    login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        create_user(db, "outsider", "Synthetic-outsider-pass1!", ["college_analyst"])
        _seed_mentor_group(db)
        db.commit()
    outsider, _ = _member_login(client.app, "outsider", "Synthetic-outsider-pass1!")
    assert outsider.get("/api/thesis-insights/mentor-groups").status_code == 403
    with connection(db_path) as db:
        assert _last_audit(db, "thesis_insights.mentor_groups")["outcome"] == "denied"


def _enable_review_model(db_path, monkeypatch) -> None:
    payload = json.dumps(
        {
            "expected_version": 0,
            "enabled": True,
            "approved": True,
            "approval_reference": "SYNTH-REVIEW-APPROVAL",
            "external_authorized": False,
            "endpoint": "http://127.0.0.1:18080/v1",
            "model": "local-review-model",
            "key_env": "AQP_MODEL_KEY_LOCAL",
            "allowed_purposes": ["review"],
        },
        ensure_ascii=False,
    )
    with connection(db_path) as db:
        actor = _admin_id(db)
        ver = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM model_configs").fetchone()[0]
        db.execute(
            "INSERT INTO model_configs(version,payload,actor_id,created_at) VALUES (?,?,?,0)",
            (ver, payload, actor),
        )
        db.commit()
    monkeypatch.setenv("AQP_MODEL_KEY_LOCAL", "synthetic-local-key")


def test_comprehensive_review_requires_scope_before_any_model_call(client, tmp_path, monkeypatch):  # noqa: F811
    login_admin(client)
    db_path = _db_path(tmp_path)
    _enable_review_model(db_path, monkeypatch)
    with connection(db_path) as db:
        uid = create_user(db, "partial-viewer", "Synthetic-partial-pass1!", ["college_analyst"])
        sid = _insert_student(db, "23590002", "综合评测试生")
        vid = _insert_paper(db, sid, "综合评审测试论文")
        db.commit()
    dispatched: list[str] = []
    monkeypatch.setattr(
        "aqp.thesis_insights._search_related_literature",
        lambda title, top_k=3: dispatched.append("lit") or [],
    )
    monkeypatch.setattr(
        "aqp.thesis_insights.invoke_model",
        lambda path, purpose, text, **_kwargs: dispatched.append("model") or MODEL_REPLY,
    )
    _grant_ops(db_path, uid, ("basic",), operations=("identity",))
    _grant_ops(db_path, uid, ("papers",), operations=("view",))
    viewer, headers = _member_login(client.app, "partial-viewer", "Synthetic-partial-pass1!")

    blocked = viewer.post(f"/api/thesis-insights/comprehensive-review/{vid}", headers=headers)
    assert blocked.status_code == 403, blocked.text
    assert dispatched == []

    _grant_ops(db_path, uid, ("papers",), operations=("analyze",))
    ok = viewer.post(f"/api/thesis-insights/comprehensive-review/{vid}", headers=headers)
    assert ok.status_code == 200, ok.text
    assert ok.json()["evaluation"]["overall_score"] == 91
    assert dispatched == ["lit", "model"]


def test_comprehensive_review_recheck_revokes_before_and_after_model(client, tmp_path, monkeypatch):  # noqa: F811
    login_admin(client)
    db_path = _db_path(tmp_path)
    _enable_review_model(db_path, monkeypatch)
    with connection(db_path) as db:
        uid = create_user(db, "revoke-viewer", "Synthetic-revoke-pass1!", ["college_analyst"])
        sid = _insert_student(db, "23590003", "回收权测试生")
        vid = _insert_paper(db, sid, "回收权测试论文")
        db.commit()
    _grant_ops(db_path, uid, ("basic",), operations=("identity",))
    _grant_ops(db_path, uid, ("papers",), operations=("view", "analyze"))
    dispatched: list[str] = []
    monkeypatch.setattr(
        "aqp.thesis_insights._search_related_literature",
        lambda title, top_k=3: dispatched.append("lit") or [],
    )
    viewer, headers = _member_login(client.app, "revoke-viewer", "Synthetic-revoke-pass1!")

    from aqp.stage_scoring import stage_portrait as real_stage_portrait

    def revoking_portrait(db, actor, student_id, *args, **kwargs):
        db.execute("DELETE FROM grants WHERE user_id=?", (uid,))

    monkeypatch.setattr("aqp.stage_scoring.stage_portrait", revoking_portrait)
    monkeypatch.setattr("aqp.thesis_insights.invoke_model", lambda *args, **_kwargs: dispatched.append("model") or MODEL_REPLY)
    blocked = viewer.post(f"/api/thesis-insights/comprehensive-review/{vid}", headers=headers)
    assert blocked.status_code == 403, blocked.text
    assert "未发送外部请求" in blocked.json()["detail"]
    assert dispatched == []

    monkeypatch.setattr("aqp.stage_scoring.stage_portrait", real_stage_portrait)
    _grant_ops(db_path, uid, ("basic",), operations=("identity",))
    _grant_ops(db_path, uid, ("papers",), operations=("view", "analyze"))

    def revoking_model(path, purpose, text, **_kwargs):
        with connection(path) as db:
            db.execute("DELETE FROM grants WHERE user_id=?", (uid,))
            db.commit()
        return MODEL_REPLY

    monkeypatch.setattr("aqp.thesis_insights.invoke_model", revoking_model)
    withheld = viewer.post(f"/api/thesis-insights/comprehensive-review/{vid}", headers=headers)
    assert withheld.status_code == 403, withheld.text
    assert "结果未返回" in withheld.json()["detail"]
    with connection(db_path) as db:
        assert _last_audit(db, "thesis_insights.review")["outcome"] == "denied"


# ---------------------------------------------------------------------------
# Top 2: candidate_warning reads the real stage score table
# ---------------------------------------------------------------------------


def test_stage_scores_read_real_simulation_students(client, tmp_path):  # noqa: F811
    login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        sid = _insert_student(db, "23590004", "科研分测试生")
        db.execute(
            "INSERT INTO stage_simulation_rules VALUES ('CYC-T','培养中期','stage-demo-v1','2025-06-30',20,80,0)"
        )
        db.execute(
            """INSERT INTO stage_simulation_students
               (student_id,cycle,stage,progress_score,thesis_score,research_score) VALUES (?,?,?,?,?,?)""",
            (sid, "CYC-T", "培养中期", 80.0, 82.5, 88.0),
        )
        db.execute(
            "INSERT INTO simulation_candidate_progress(student_id,cycle,recorded_on,score) VALUES (?,?,?,?)",
            (sid, "CYC-T", "2025-06-30", 80.0),
        )
        db.commit()
        assert _stage_scores(db, sid, "CYC-T") == (88.0, 82.5)
        assert _stage_scores(db, sid, "CYC-MISSING") == (None, None)
        portrait = candidate_warning_portrait(db, sid, "CYC-T", "2025-06-30")
    features = {item["key"]: item["value"] for item in portrait["candidate_features"]}
    assert features["research_score"] == 88.0
    assert features["thesis_score"] == 82.5
    assert features["progress_score"] == 80.0


# ---------------------------------------------------------------------------
# Top 3: course pass verdict prefers the explicit business outcome
# ---------------------------------------------------------------------------


def test_course_summary_prefers_business_outcome(client, tmp_path):  # noqa: F811
    login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        admin = _admin_id(db)
        sid = _insert_student(db, "23590005", "课程口径测试生")
        batch = int(db.execute(
            """INSERT INTO import_batches(category,template_version,source_department,filename,file_hash,
                                          original_file,uploaded_by,created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            ("courses", "v1", "合成", "courses.xlsx", "hash", b"x", admin, 0),
        ).lastrowid)
        rows = [
            ("C-A", {"课程名称": "业务通过课", "原始成绩": 55, "业务通过结果": "通过"}),
            ("C-B", {"课程名称": "业务不通过课", "原始成绩": 80, "业务通过结果": "不通过"}),
            ("C-C", {"课程名称": "低分课", "原始成绩": 55}),
            ("C-D", {"课程名称": "高分课", "原始成绩": 80}),
        ]
        for index, (code, payload) in enumerate(rows, 1):
            source = int(db.execute(
                "INSERT INTO import_rows(batch_id,sheet,row_number,raw_json,normalized_json,state) VALUES (?,?,?,?,?,?)",
                (batch, "Sheet1", index, "{}", "{}", "confirmed"),
            ).lastrowid)
            db.execute(
                """INSERT INTO course_records(student_number,course_code,term,attempt,student_id,payload,state,source_row_id)
                   VALUES (?,?,?,?,?,?,?,?)""",
                ("23590005", code, "2024-2025-1", 1, sid, json.dumps(payload, ensure_ascii=False), "linked", source),
            )
        db.commit()
        summary = _course_summary(db, sid)
    assert summary["total"] == 4
    assert summary["passed"] == 2 and summary["failed"] == 2
    assert summary["mean_score"] == 67.5
    assert "业务不通过课(80分)" in summary["failed_courses"]
    assert "低分课(55分)" in summary["failed_courses"]
    assert all("业务通过课" not in item for item in summary["failed_courses"])


# ---------------------------------------------------------------------------
# Top 3 + Top 4: expert review gating covers research scope; audit keeps
# the outcome column semantics
# ---------------------------------------------------------------------------


def test_review_history_and_writes_require_research_scope(client, tmp_path):  # noqa: F811
    h = login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        admin = _admin_id(db)
        sid = _insert_student(db, "23590006", "门控测试生")
        db.execute(
            "INSERT INTO stage_simulation_rules VALUES ('CYC-G','培养中期','stage-demo-v1','2025-06-30',20,80,0)"
        )
        db.execute(
            "INSERT INTO stage_simulation_unified_weights VALUES ('CYC-G','培养中期','stage-demo-v2',15,35,50,0)"
        )
        db.execute(
            """INSERT INTO stage_simulation_students
               (student_id,cycle,stage,progress_score,thesis_score,research_score) VALUES (?,?,?,?,?,?)""",
            (sid, "CYC-G", "培养中期", 80.0, None, None),
        )
        db.commit()
    _grant_ops(db_path, admin, ("basic", "mentor_groups", "talent_evaluation"))
    _grant(db_path, admin, "talent_evaluation", "maintain")

    url = f"/api/students/{sid}/stage-evaluation"
    gated = client.get(url).json()
    assert gated["thesis_restricted"] is False
    assert gated["research_restricted"] == ["论文", "专利"]
    assert gated["review_can_write"] is False
    assert gated["review_history"] == []
    body = {"decision": "建议列为候选", "reason": "合成复核依据", "context": gated["review_context"]}
    assert client.post(url + "/reviews", headers=h, json=body).status_code == 403
    with connection(db_path) as db:
        row = _last_audit(db, "evaluation.stage_trial")
        assert row["outcome"] == "success"
        assert json.loads(row["details"]) == {"mode": "simulation"}

    _grant_ops(db_path, admin, ("research_papers", "patents"))
    open_scope = client.get(url).json()
    assert open_scope["research_restricted"] == []
    assert open_scope["review_can_write"] is True
    body = {"decision": "建议列为候选", "reason": "合成复核依据", "context": open_scope["review_context"]}
    created = client.post(url + "/reviews", headers=h, json=body)
    assert created.status_code == 201, created.text
    history = client.get(url).json()["review_history"]
    assert [entry["reason"] for entry in history] == ["合成复核依据"]


def test_audit_rows_keep_outcome_semantics(client, tmp_path):  # noqa: F811
    login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        admin = _admin_id(db)
    _grant_ops(db_path, admin, ("basic", "mentor_groups", "talent_evaluation"))
    _grant(db_path, admin, "courses", "view")

    assert client.get("/api/evaluation/institute-profile").status_code == 200
    assert client.get(
        "/api/pass-rules", params={"college": COLLEGE, "major": MAJOR}
    ).status_code == 200
    with connection(db_path) as db:
        institute = _last_audit(db, "evaluation.institute_trial")
        assert institute["target"] == "institute-profile"
        assert institute["outcome"] == "success"
        assert json.loads(institute["details"]) == {"scope": "evaluated"}
        rule = _last_audit(db, "pass_rule.list")
        assert rule["target"] == "pass-rules"
        assert rule["outcome"] == "success"
        details = json.loads(rule["details"])
        assert details["college"] == COLLEGE and details["major"] == MAJOR


# ---------------------------------------------------------------------------
# Top 4: record correction falls back to the import row and reports 422
# instead of a crash when no source row exists
# ---------------------------------------------------------------------------


def test_record_correction_falls_back_to_import_row_or_reports_missing_source(client, tmp_path):  # noqa: F811
    h = login_admin(client)
    db_path = _db_path(tmp_path)
    u = client.get("/api/me").json()["user"]

    def grant(items):
        user = client.get("/api/me").json()["user"]
        return client.put(
            f"/api/users/{u['id']}/grants",
            headers=h,
            json={"expected_version": user["version"], "request_id": str(uuid4()), "grants": items},
        )

    assert grant([
        {"category": "basic", "operation": op, "college": COLLEGE, "major": MAJOR}
        for op in ("maintain", "view", "identity")
    ]).status_code == 200
    batch = client.post(
        "/api/imports/basic/preview",
        headers=h,
        data={"source_department": "合成"},
        files={"file": ("synthetic.xlsx", workbook())},
    ).json()
    assert client.post(f"/api/imports/{batch['id']}/confirm", headers=h).status_code == 200
    rid = client.get("/api/records/basic").json()["items"][0]["id"]
    url = f"/api/records/basic/{rid}"
    with connection(db_path) as db:
        sid = int(db.execute("SELECT id FROM students LIMIT 1").fetchone()[0])

    with connection(db_path) as db:
        db.execute("DELETE FROM student_revisions WHERE student_id=?", (sid,))
        db.commit()
    preview = client.post(
        url + "/preview",
        headers=h,
        json={"expected_version": 1, "data": {"研究方向": "合成方向"}, "reason": "合成核实依据"},
    )
    assert preview.status_code == 200, preview.text
    body = {"proposal_id": preview.json()["proposal_id"], "expected_version": 1}
    assert client.post(url + "/confirm", headers=h, json=body).status_code == 200

    with connection(db_path) as db:
        db.execute("DELETE FROM student_revisions WHERE student_id=?", (sid,))
        db.execute("UPDATE import_rows SET student_id=NULL WHERE student_id=?", (sid,))
        db.commit()
    preview = client.post(
        url + "/preview",
        headers=h,
        json={"expected_version": 2, "data": {"研究方向": "合成方向二"}, "reason": "合成核实依据"},
    )
    assert preview.status_code == 200, preview.text
    body = {"proposal_id": preview.json()["proposal_id"], "expected_version": 2}
    missing = client.post(url + "/confirm", headers=h, json=body)
    assert missing.status_code == 422
    assert "缺少来源导入记录" in missing.json()["detail"]


# ---------------------------------------------------------------------------
# Top 1: citation paper listing filters by participant scope
# ---------------------------------------------------------------------------


def test_citation_paper_listing_filters_by_participant_scope(client, tmp_path):  # noqa: F811
    login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        uid = create_user(db, "cite-viewer", "Synthetic-cite-pass1!", ["college_analyst"])
        _insert_student(db, "23590007", "引用测试生")
        db.execute(
            "INSERT INTO research_outputs(business_key,payload) VALUES (?,?)",
            (
                "rp-cite-test",
                json.dumps(
                    {
                        "title": "合成论文",
                        "participants": [
                            {
                                "student_number": "23590007",
                                "name": "引用测试生",
                                "college": COLLEGE,
                                "major": MAJOR,
                                "role": "第一作者",
                                "order": 1,
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
            ),
        )
        db.commit()
    assert [
        item["business_key"]
        for item in client.get("/api/journal-knowledge/citations/papers").json()["items"]
    ] == ["rp-cite-test"]
    viewer, _ = _member_login(client.app, "cite-viewer", "Synthetic-cite-pass1!")
    assert viewer.get("/api/journal-knowledge/citations/papers").json()["total"] == 0
    _grant_ops(db_path, uid, ("research_papers",), operations=("view",))
    assert [
        item["business_key"]
        for item in viewer.get("/api/journal-knowledge/citations/papers").json()["items"]
    ] == ["rp-cite-test"]


# ---------------------------------------------------------------------------
# Top 5: query-path indexes land through the migration chain
# ---------------------------------------------------------------------------


def test_query_index_migration_registers_hot_indexes(client, tmp_path):  # noqa: F811
    with connection(_db_path(tmp_path)) as db:
        names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert names >= {
        "evaluation_snapshots_student",
        "evaluation_snapshots_rule",
        "milestone_records_student",
        "mentor_group_relations_student",
        "mentor_group_relations_mentor",
        "mentor_group_relations_group",
    }


# ---------------------------------------------------------------------------
# Audit regressions: OpenAlex model gate, dynamic stage/facts RBAC, wizard records,
# chunked 413 body limit, agent audit commit & local tools, cascade revisions, auto-match
# ---------------------------------------------------------------------------


def test_comprehensive_review_blocks_openalex_when_model_disabled_or_missing_key(client, tmp_path, monkeypatch):  # noqa: F811
    login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        uid = create_user(db, "openalex-viewer", "Synthetic-openalex-pass1!", ["college_analyst"])
        sid = _insert_student(db, "23590010", "外发门控测试生")
        vid = _insert_paper(db, sid, "敏感学位论文题名")
        db.commit()
    _grant_ops(db_path, uid, ("basic",), operations=("identity",))
    _grant_ops(db_path, uid, ("papers",), operations=("view", "analyze"))
    viewer, headers = _member_login(client.app, "openalex-viewer", "Synthetic-openalex-pass1!")

    openalex_called: list[str] = []
    monkeypatch.setattr(
        "aqp.thesis_insights._search_related_literature",
        lambda title, top_k=3: openalex_called.append(title) or [],
    )
    monkeypatch.delenv("AQP_MODEL_KEY_LOCAL", raising=False)

    # Model disabled -> 503 before OpenAlex
    resp = viewer.post(f"/api/thesis-insights/comprehensive-review/{vid}", headers=headers)
    assert resp.status_code == 503, resp.text
    assert openalex_called == []

    # Model enabled in DB, but credential env var missing -> 503 before OpenAlex
    _enable_review_model(db_path, monkeypatch)
    monkeypatch.delenv("AQP_MODEL_KEY_LOCAL", raising=False)
    resp2 = viewer.post(f"/api/thesis-insights/comprehensive-review/{vid}", headers=headers)
    assert resp2.status_code == 503, resp2.text
    assert openalex_called == []


def test_dynamic_stage_portrait_and_review_facts_respect_category_grants(client, tmp_path):  # noqa: F811
    from aqp.stage_expert_review import comparison_snapshot
    from aqp.stage_review_facts import build_review_facts
    from aqp.stage_scoring import stage_portrait

    login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        uid = create_user(db, "dyn-reader", "Synthetic-dyn-pass1!", ["college_analyst"])
        sid = _insert_student(db, "23590011", "动态权限测试生")
        admin_id = _admin_id(db)
        batch_id = db.execute(
            "INSERT INTO import_batches(category,template_version,source_department,filename,file_hash,original_file,uploaded_by,created_at,confirmed) VALUES ('courses','1','合成','c.xlsx','h',X'00',?,0,1)",
            (admin_id,),
        ).lastrowid
        c_row = db.execute(
            "INSERT INTO import_rows(batch_id,sheet,row_number,raw_json,normalized_json,state,student_id) VALUES (?,'s',1,'{}','{}','imported',?)",
            (batch_id, sid),
        ).lastrowid
        m_row = db.execute(
            "INSERT INTO import_rows(batch_id,sheet,row_number,raw_json,normalized_json,state,student_id) VALUES (?,'s',2,'{}','{}','imported',?)",
            (batch_id, sid),
        ).lastrowid
        db.execute(
            "INSERT INTO course_records(student_number,course_code,term,attempt,student_id,payload,state,source_row_id) VALUES ('23590011','C101','2024秋',1,?,?,'linked',?)",
            (sid, json.dumps({"课程名称": "高等运筹", "原始成绩": "92", "业务通过结果": "通过"}, ensure_ascii=False), c_row),
        )
        db.execute(
            "INSERT INTO milestone_records(category,student_number,assessment_batch,student_id,payload,source_row_id) VALUES ('topic','23590011','2025-1',?,?,?)",
            (sid, json.dumps({"原始成绩": "88", "完成状态": "已完成", "评语": "机密开题评语"}, ensure_ascii=False), m_row),
        )
        db.execute(
            "INSERT INTO research_outputs(business_key,payload) VALUES ('rp-dyn-1',?)",
            (json.dumps({
                "title": "动态测试论文",
                "participants": [{"student_number": "23590011", "name": "动态权限测试生", "college": COLLEGE, "major": MAJOR, "role": "第一作者", "order": 1}],
            }, ensure_ascii=False),),
        )
        db.commit()

    # Grant research_papers + patents + awards + conferences + basic/talent_evaluation, but NOT courses or topic/midterm.
    _grant_ops(db_path, uid, ("basic", "mentor_groups", "talent_evaluation", "research_papers", "patents", "awards", "conferences"))
    with connection(db_path) as db:
        portrait = stage_portrait(db, uid, sid)
        assert portrait is not None
        progress_item = next(i for i in portrait["items"] if i["name"] == "课程成绩与培养进展")
        assert progress_item["score"] is None
        assert progress_item["status"] == "授权不足"
        assert portrait["total"] is None

        facts, _ = build_review_facts(db, uid, sid, portrait, comparison_snapshot(portrait))
        assert facts["course_summary"].get("restricted") is True
        assert facts["course_summary"]["total"] == 0
        assert facts["milestone_comments"] == []


def test_import_wizard_students_canonical_payload_and_records_correction(client, tmp_path):  # noqa: F811
    headers = login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        db.execute("UPDATE users SET school_full=1, school_view=1 WHERE username='trial-admin'")
        db.commit()
    csv_body = (
        "student_number,name,college,major,level,entry_year,mentor_name\n"
        f"23590012,向导导入生,{COLLEGE},{MAJOR},硕士,2024,张导师\n"
    ).encode()
    imported = client.post(
        "/api/import-wizard/students",
        headers=headers,
        files={"file": ("wizard.csv", csv_body, "text/csv")},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["inserted"] == 1

    with connection(db_path) as db:
        stu = db.execute("SELECT id, payload FROM students WHERE student_number='23590012'").fetchone()
        assert stu is not None
        sid = int(stu["id"])
        payload = json.loads(stu["payload"])
        assert payload["学号"] == "23590012"
        assert payload["姓名"] == "向导导入生"
        assert payload["所属学院"] == COLLEGE
        assert payload["专业"] == MAJOR
        assert payload["培养层次"] == "硕士"
        assert payload["入学年份"] == "2024"
        assert payload["导师姓名"] == "张导师"
        assert "student_number" not in payload
        assert db.execute("SELECT COUNT(*) FROM student_revisions WHERE student_id=? AND version=1", (sid,)).fetchone()[0] == 1

    preview = client.post(
        f"/api/records/basic/{sid}/preview",
        headers=headers,
        json={"expected_version": 1, "data": {"研究方向": "智能优化"}, "reason": "核实方向"},
    )
    assert preview.status_code == 200, preview.text
    confirm = client.post(
        f"/api/records/basic/{sid}/confirm",
        headers=headers,
        json={"proposal_id": preview.json()["proposal_id"], "expected_version": 1},
    )
    assert confirm.status_code == 200, confirm.text
    void = client.post(
        f"/api/records/basic/{sid}/void",
        headers=headers,
        json={"expected_version": 2, "reason": "测试作废", "confirmed": True},
    )
    assert void.status_code == 200, void.text


def test_chunked_body_over_25mb_returns_413_json(client):  # noqa: F811
    headers = login_admin(client)

    def chunks():
        block = b"x" * (1024 * 1024)
        for _ in range(26):
            yield block

    resp = client.post(
        "/api/agent/query",
        headers={**headers, "Content-Type": "application/json"},
        content=chunks(),
    )
    assert resp.status_code == 413, resp.text
    assert resp.json() == {"detail": "请求体超过25MB限制"}


def test_agent_disabled_commits_audit_and_allows_local_module_tools_without_key(client, tmp_path):  # noqa: F811
    headers = login_admin(client)
    disabled = client.post("/api/agent/query", headers=headers, json={"question": "统计合成学生人数"})
    assert disabled.status_code == 503
    with connection(_db_path(tmp_path)) as db:
        row = _last_audit(db, "agent.query")
        assert row is not None and row["outcome"] == "denied"

    # Local module tool runs without external API key on both JSON and SSE.
    local_json = client.post("/api/agent/query", headers=headers, json={"question": "检查数据导入完整性"})
    assert local_json.status_code == 200, local_json.text
    assert local_json.json()["plan"]["tool"] == "platform_params_and_quality"
    local_sse = client.post("/api/agent/query/stream", headers=headers, json={"question": "检查数据导入完整性"})
    assert local_sse.status_code == 200
    assert "platform_params_and_quality" in local_sse.text


def test_records_scope_cascade_increments_version_and_writes_revision(client, tmp_path):  # noqa: F811
    headers = login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        db.execute("UPDATE users SET school_full=1, school_view=1 WHERE username='trial-admin'")
        db.commit()
    csv_body = f"学号,姓名,所属学院,专业,培养层次,入学年份\n23590013,级联测试生,{COLLEGE},{MAJOR},硕士,2024\n".encode()
    assert client.post(
        "/api/import-wizard/students", headers=headers, files={"file": ("s.csv", csv_body, "text/csv")}
    ).status_code == 200
    with connection(db_path) as db:
        sid = int(db.execute("SELECT id FROM students WHERE student_number='23590013'").fetchone()[0])
        src_id = int(db.execute("SELECT id FROM import_rows WHERE student_id=?", (sid,)).fetchone()[0])
        cid = db.execute(
            "INSERT INTO course_records(student_number,course_code,term,attempt,student_id,payload,state,source_row_id) VALUES ('23590013','CS01','2024秋',1,?,?,'linked',?)",
            (sid, json.dumps({"学号": "23590013", "所属学院": COLLEGE, "专业": MAJOR, "课程编号": "CS01", "修读学期": "2024秋", "考核次数": "1"}, ensure_ascii=False), src_id),
        ).lastrowid
        db.commit()

    preview = client.post(
        f"/api/records/basic/{sid}/preview",
        headers=headers,
        json={"expected_version": 1, "identity_confirmed": True, "data": {"专业": "新迁入专业"}, "reason": "转专业"},
    )
    assert preview.status_code == 200, preview.text
    confirm = client.post(
        f"/api/records/basic/{sid}/confirm",
        headers=headers,
        json={"proposal_id": preview.json()["proposal_id"], "expected_version": 1},
    )
    assert confirm.status_code == 200, confirm.text
    with connection(db_path) as db:
        course = db.execute("SELECT version, payload FROM course_records WHERE id=?", (cid,)).fetchone()
        assert course["version"] == 2
        assert json.loads(course["payload"])["专业"] == "新迁入专业"
        rev = db.execute(
            "SELECT version, operation FROM record_revisions WHERE category='courses' AND record_id=?",
            (cid,),
        ).fetchone()
        assert rev is not None and rev["version"] == 2 and rev["operation"] == "correct"


def test_auto_match_distinguishes_multiple_candidate_groups(client, tmp_path):  # noqa: F811
    headers = login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        db.execute("UPDATE users SET school_full=1, school_view=1 WHERE username='trial-admin'")
        db.commit()
    csv_body = f"学号,姓名,所属学院,专业,培养层次,入学年份,导师姓名\n23590014,匹配测试生,{COLLEGE},{MAJOR},硕士,2024,李教授\n".encode()
    assert client.post(
        "/api/import-wizard/students", headers=headers, files={"file": ("m.csv", csv_body, "text/csv")}
    ).status_code == 200
    with connection(db_path) as db:
        db.execute(
            "INSERT INTO mentor_directory(mentor_number,name,college,major,version) VALUES ('M9001','李教授',?,?,1)",
            (COLLEGE, MAJOR),
        )
        db.execute(
            "INSERT INTO research_groups(group_number,name,college,major,version) VALUES ('G9001','候选一组',?,?,1)",
            (COLLEGE, MAJOR),
        )
        db.execute(
            "INSERT INTO research_groups(group_number,name,college,major,version) VALUES ('G9002','候选二组',?,?,1)",
            (COLLEGE, MAJOR),
        )
        db.commit()
    preview = client.get("/api/mentor-groups/auto-match/preview", headers=headers)
    assert preview.status_code == 200, preview.text
    unmatched = preview.json()["unmatched"]
    assert len(unmatched) == 1
    assert "多个候选课题组" in unmatched[0]["reason"]
    assert "人工选择" in unmatched[0]["reason"]


def test_resolve_student_for_plan_denies_before_conflict_oracle(client, tmp_path):  # noqa: F811
    import pytest
    from aqp.agent import AgentPlan, resolve_student_for_plan
    from fastapi import HTTPException

    login_admin(client)
    db_path = _db_path(tmp_path)
    with connection(db_path) as db:
        uid = create_user(db, "probe-user", "Synthetic-probe-pass1!", ["college_analyst"])
        sid = _insert_student(db, "23590015", "存在性探测生")
        db.commit()
        plan = AgentPlan(tool="student_profile", student_id=sid, college="错误学院", research_id="R-WRONG")
        with pytest.raises(HTTPException) as exc:
            resolve_student_for_plan(db, plan, actor=uid)
        assert exc.value.status_code == 403
