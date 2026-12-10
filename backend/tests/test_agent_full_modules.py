"""API coverage for the Agent's current read-only workbench tools."""

import json

import pytest
from aqp import agent, model_connection
from aqp.accounts import create_user
from aqp.store import connection
from fastapi.testclient import TestClient
from test_agent import enable_agent
from test_boundary_conditions import _demo_login
from test_boundary_conditions import demo_db as demo_db_fixture  # noqa: F401


def events(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    return [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]


@pytest.mark.parametrize(("tool", "question", "key"), [
    ("student_portrait_evaluation", "查看学号 {number} 的多源画像", "overall_verdict"),
    ("institute_evaluation_overview", "研究院当前拔尖、普通和预警学生总体分布如何？", "stages"),
    ("group_profile_evaluation", "对比 6 个课题组的画像评价与盲审反推能力排行", "items"),
    ("triclass_model_summary", "查看最新三分类模型的验证准确率与校准指标", "model_meta"),
    ("student_process_attribution", "查看学号 {number} 的培养过程归因", "attributions"),
    ("thesis_blind_review_summary", "查看学号 {number} 的学位论文盲审", "thesis_summary"),
    ("knowledge_base_search", "检索评价知识库中的拔尖学生识别与预警触发标准", "items"),
    ("journal_citation_lookup", "查询期刊知识库中的 Nature", "journals"),
    ("platform_params_and_quality", "检查数据导入完整性", "completeness"),
])
def test_module_tools_share_json_and_sse_fast_path(demo_db, monkeypatch, tool, question, key):
    database, _, _ = demo_db
    client, headers = _demo_login(database)
    enable_agent(client, headers, monkeypatch)
    with connection(database) as db:
        student = db.execute(
            """SELECT s.student_number FROM students s JOIN stage_simulation_students e ON s.id=e.student_id
               WHERE e.stage='论文评阅期' ORDER BY s.id LIMIT 1"""
        ).fetchone()
    if tool == "triclass_model_summary":
        trained = client.post("/api/triclass/train", headers=headers, json={})
        assert trained.status_code == 200, trained.text
    monkeypatch.setattr(agent, "invoke_model", lambda *_: pytest.fail("deterministic query called the planner"))
    body = {"question": question.format(number=student["student_number"])}
    response = client.post("/api/agent/query", headers=headers, json=body)
    assert response.status_code == 200, response.text
    direct = response.json()
    output = events(client.post("/api/agent/query/stream", headers=headers, json=body))
    assert [event["type"] for event in output] == ["delta", "done"]
    assert output[0]["content"] == direct["answer"]
    stream = output[-1]["result"]
    assert stream["plan"]["tool"] == tool
    assert key in stream["tool_result"]
    assert stream["tool_result"] == direct["tool_result"]
    assert stream["evidence_links"] == direct["evidence_links"]
    assert stream["ui_actions"] == direct["ui_actions"]
    if tool == "triclass_model_summary":
        model = stream["tool_result"]["model_meta"]
        assert model["model_id"] == trained.json()["model_id"]
        assert model["metrics"] == trained.json()["metrics"]
        assert model["calibration"] == trained.json()["calibration"]
        assert model["temporal_validation"]["test_grade"] == "2024"
        assert all(group["method"] == "leave_one_group_out" for group in model["group_cross_validation"])
        assert "模拟口径" in stream["answer"]


def test_mentor_results_use_bound_students_and_completeness_is_admin_only(demo_db, monkeypatch):
    database, _, ids = demo_db
    client, headers = _demo_login(database)
    enable_agent(client, headers, monkeypatch)
    trained = client.post("/api/triclass/train", headers=headers, json={})
    assert trained.status_code == 200
    own, other = ids[:2]
    with connection(database) as db:
        mentor = create_user(db, "module-mentor", "Synthetic-mentor-pass1!", ["mentor"])
        db.execute("INSERT INTO user_student_bindings VALUES (?,?)", (mentor, own))
        for category in ("basic", "mentor_groups", "talent_evaluation"):
            for operation in ("view", "identity", "analyze"):
                db.execute("INSERT INTO grants SELECT ?,?,?,college,major FROM students WHERE id=?",
                           (mentor, category, operation, own))
        numbers = dict(db.execute("SELECT id,student_number FROM students WHERE id IN (?,?)", (own, other)).fetchall())
    reader = TestClient(client.app)
    login = reader.post("/api/login", json={"username": "module-mentor", "password": "Synthetic-mentor-pass1!"})
    assert login.status_code == 200
    headers = {"X-CSRF-Token": login.json()["csrf_token"]}

    def ask(question, stream=False):
        return reader.post("/api/agent/query" + ("/stream" if stream else ""), headers=headers, json={"question": question})

    for stream in (False, True):
        assert ask(f"查看学号 {numbers[other]} 的多源画像", stream).status_code == 403
        assert ask("检查数据导入完整性", stream).status_code == 403
    assert ask(f"查看学号 {numbers[own]} 的多源画像").json()["tool_result"]["student"]["id"] == own
    institute = ask("查看研究院总体画像").json()["tool_result"]
    assert {student["id"] for stage in institute["stages"] for student in stage["tier_students"]} == {own}
    groups = ask("对比课题组画像排行").json()["tool_result"]["items"]
    assert groups
    assert all(row["blind_ability"] == {"blind_restricted": True} for row in groups)
    assert all(student["student_id"] == own for row in groups for student in row["students"])
    monkeypatch.setattr(model_connection, "default_runner", lambda *_: json.dumps({
        "tool": "triclass_model_summary", "student_id": own,
    }))
    prediction = ask("请分析我指导学生的小模型预测").json()["tool_result"]
    assert all(row["student_id"] == own for row in prediction["predictions"])
    assert "group_cross_validation" not in prediction["model_meta"]
    monkeypatch.setattr(model_connection, "default_runner", lambda *_: json.dumps({
        "tool": "triclass_model_summary", "student_id": other,
    }))
    assert ask("请分析这名学生的小模型预测").status_code == 403
    monkeypatch.setattr(model_connection, "default_runner", lambda *_: '{"tool":"platform_params_and_quality"}')
    params = ask("有哪些当前配置和数据情况").json()["tool_result"]
    assert "params" in params and "completeness" not in params


def test_planned_module_revocation_prevents_delivery_during_second_check(demo_db, monkeypatch):
    database, _, _ = demo_db
    client, headers = _demo_login(database)
    enable_agent(client, headers, monkeypatch)
    monkeypatch.setattr(model_connection, "default_runner", lambda *_: '{"tool":"platform_params_and_quality","section":"params"}')
    original = agent.execute_plan
    reads = []

    def change_on_delivery(*args):
        data, links = original(*args)
        reads.append(data)
        if len(reads) == 3:
            return {**data, "params": {"version": -1}}, links
        return data, links

    monkeypatch.setattr(agent, "execute_plan", change_on_delivery)
    payload = {"question": "评价当前如何配分"}
    stream = events(client.post("/api/agent/query/stream", headers=headers, json=payload))
    assert len(reads) == 3
    assert stream[-1]["type"] == "error" and stream[-1]["status_code"] == 409
    assert not any(event["type"] in {"delta", "done"} for event in stream)

