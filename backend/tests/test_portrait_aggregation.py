import io
import json

from aqp.accounts import create_user
from aqp.app import create_app
from aqp.store import connection
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from test_boundary_conditions import _demo_login
from test_boundary_conditions import demo_db as demo_db_fixture  # noqa: F401


def test_group_and_student_portraits_share_stage_scores(demo_db):
    database, _, _ = demo_db
    client, _ = _demo_login(database)
    profile = client.get("/api/evaluation/group-profile")
    assert profile.status_code == 200, profile.text
    groups = profile.json()["items"]
    assert len(groups) == 6
    assert all(group["student_count"] == 10 for group in groups)
    blind = {row["group_id"]: row["ability_index"] for row in client.get("/api/thesis-insights/mentor-groups").json()["items"]}
    assert all(group["blind_ability"]["ability_index"] == blind[group["group_id"]] for group in groups)
    student = next(student for student in groups[0]["students"] if student["total"] is not None)
    sid = student["student_id"]
    stage = client.get(f"/api/students/{sid}/stage-evaluation").json()
    multi = client.get(f"/api/evaluation/students/{sid}/multi-source").json()
    assert len(multi["modules"]) == 7
    assert multi["overall_verdict"]["total_score"] == stage["total"] == student["total"]
    overview = client.get("/api/evaluation/institute-profile").json()
    institute_student = next(row for bucket in overview["stages"] for row in bucket["tier_students"] if row["id"] == sid)
    assert institute_student["total"] == stage["total"]
    assert institute_student["tier"] == multi["overall_verdict"]["rule_tier"] == stage["score_tier"] == student["tier"]

    export = client.get("/api/evaluation/group-profile/export.xlsx")
    assert export.status_code == 200
    values = list(load_workbook(io.BytesIO(export.content), read_only=True).active.values)
    assert {row[1] for row in values[1:]} == {group["group_name"] for group in groups}


def test_mentor_group_and_model_fallback_are_scoped(demo_db):
    database, _, student_ids = demo_db
    admin, headers = _demo_login(database)
    trained = admin.post("/api/triclass/train", headers=headers, json={}).json()
    password = "Synthetic-portrait-pass1!"
    with connection(database) as db:
        sid = db.execute(
            """SELECT p.student_id FROM paper_thesis_reviews r JOIN paper_versions p ON p.id=r.version_id
               WHERE r.status='succeeded' AND r.overall_score IS NOT NULL
                 AND COALESCE(json_extract(r.result,'$.review_role'),'standard') IN ('','standard')
               ORDER BY r.id LIMIT 1""",
        ).fetchone()[0]
        mentor = create_user(db, "portrait-mentor", password, ["mentor"])
        db.execute("INSERT INTO user_student_bindings (user_id,student_id) VALUES (?,?)", (mentor, sid))
        for category in ("basic", "mentor_groups", "talent_evaluation"):
            for op in ("view", "identity", "analyze"):
                db.execute("INSERT INTO grants SELECT ?,?,?,college,major FROM students WHERE id=?", (mentor, category, op, sid))
        db.execute(
            "INSERT INTO grants SELECT ?,'blind_reviews','view',college,major FROM students WHERE id=?", (mentor, sid),
        )
        gids = [row[0] for row in db.execute("SELECT DISTINCT group_id FROM mentor_group_relations WHERE student_id=?", (sid,))]
    with TestClient(create_app(database)) as client:
        login = client.post("/api/login", json={"username": "portrait-mentor", "password": password})
        assert login.status_code == 200, login.text
        url = "/api/evaluation/group-profile"
        before = client.get(url).json()["items"][0]["blind_ability"]
        assert before["mean_blind_score"] is not None
        assert not before["blind_restricted"]
        with connection(database) as db:
            db.execute("DELETE FROM grants WHERE user_id=? AND category='blind_reviews'", (mentor,))
        result = client.get(url).json()
        assert result["is_mentor_scoped"]
        group, = result["items"]
        assert gids == [group["group_id"]]
        assert group["student_count"] == 1
        assert [row["student_id"] for row in group["students"]] == [sid]
        assert group["blind_ability"]["blind_restricted"]
        assert group["blind_ability"]["mean_blind_score"] is None
        assert group["blind_ability"]["ability_index"] == group["blind_ability"]["base_group_score"]
        assert client.get(f"{url}/export.xlsx").status_code == 403
        other_group = next(row["group_id"] for row in admin.get(url).json()["items"] if row["group_id"] not in gids)
        assert client.get(f"{url}/{other_group}").status_code == 404
        assert client.get(f"/api/evaluation/students/{sid}/multi-source").json()["modules"]["thesis"]["status"] == "restricted"
        outside = next(ident for ident in student_ids if ident != sid)
        assert client.get(f"/api/evaluation/students/{outside}/multi-source").status_code == 403
        result = client.get("/api/triclass/predict").json()
        assert result["model_meta"]["id"] == trained["model_id"]
        assert "group_validation" not in result["model_meta"]
        assert "training_summary" not in result["model_meta"]
        assert [row["student_id"] for row in result["predictions"]] == [sid]
        assert client.post(
            f"/api/triclass/models/{trained['model_id']}/activate",
            headers={"X-CSRF-Token": login.json()["csrf_token"]},
        ).status_code == 404


def test_journal_enrichment_uses_latest_citation_version(demo_db):
    database, actor, student_ids = demo_db
    client, _ = _demo_login(database)
    for sid in student_ids:
        stage = client.get(f"/api/students/{sid}/stage-evaluation").json()
        papers = [row for row in stage.get("research_scores", []) if row["kind"] == "论文"]
        if papers:
            break
    assert papers
    key = papers[0]["key"]
    with connection(database) as db:
        output = db.execute("SELECT id,payload FROM research_outputs WHERE business_key=?", (key,)).fetchone()
        details = json.loads(output["payload"])["details"]
        journal = details["期刊名称"]
        db.execute(
            """INSERT INTO journal_knowledge (name,issn,cas_quartile,ccf_rank,impact_factor,importance_points)
               VALUES (?,?, '1区','A',12.34,97)
               ON CONFLICT(name) DO UPDATE SET cas_quartile='1区',ccf_rank='A',impact_factor=12.34,importance_points=97""",
            (journal, details.get("ISSN", "")),
        )
        db.executemany(
            """INSERT INTO research_citations (output_id,snapshot_date,version,count,source_department,actor_id,reason)
               VALUES (?,'2099-12-31',?,?,'合成来源',?,'引用版本测试')""",
            [(output["id"], 1, 12, actor), (output["id"], 2, 45, actor)],
        )
    report = client.get(f"/api/evaluation/students/{sid}/multi-source").json()
    metrics = report["modules"]["research"]["metrics"]
    match = next(row for row in metrics["journal_matches"] if row["key"] == key)
    assert match["cas_quartile"] == "1区"
    assert match["impact_factor"] == 12.34
    assert match["importance_points"] == 97
    assert match["citation_count"] == 45
    assert metrics["top_journal_count"] >= 1
    assert metrics["total_citations"] >= 45
