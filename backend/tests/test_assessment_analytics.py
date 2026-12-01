# ruff: noqa: F811
from io import BytesIO
from uuid import uuid4

import pytest
from openpyxl import Workbook
from test_accounts import client, login_admin  # noqa: F401
from test_attachments import pdf, setup_record

SCOPE = {"college": "示例学院", "major": "计算机"}
KEYWORDS = "/api/external-assessments/keywords"
DISTRIBUTION = "/api/external-assessments/distribution"


def set_grants(client, headers, rows):
    user = client.get("/api/me").json()["user"]
    response = client.put(
        f"/api/users/{user['id']}/grants",
        headers=headers,
        json={
            "expected_version": user["version"],
            "request_id": str(uuid4()),
            "grants": [{"category": category, "operation": operation, **SCOPE} for category, operation in rows],
        },
    )
    assert response.status_code == 200, response.text


FULL = [("papers", op) for op in ("maintain", "view", "identity")] + [
    (category, op)
    for category in ("blind_reviews", "defenses", "topic", "midterm", "talent_evaluation")
    for op in ("maintain", "view", "identity", "analyze", "download")
]


def milestone_sheet(category, batch, comment):
    book = Workbook()
    sheet = book.active
    sheet.append(["AQP-PGS", category, "1"])
    sheet.append(["学号", "姓名", "考核批次", "评分制度", "原始成绩", "评语", "选题标题"])
    sheet.append(["001", "合成学生", batch, "百分制", 80, comment, "合成选题"])
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def seed(client):
    headers = login_admin(client)
    setup_record(client, headers)
    set_grants(client, headers, FULL + [("basic", "view"), ("basic", "analyze"), ("basic", "identity"), ("papers", "analyze")])
    for category, batch, comment in (
        ("topic", "关键词选题批次", "选题的创新性较强。研究范围偏大。"),
        ("midterm", "关键词中期批次", "中期完成度不足。建议补充实验。"),
    ):
        batch_id = client.post(
            f"/api/milestones/{category}/preview",
            headers=headers,
            data={"source_department": "合成来源"},
            files={"file": ("sheet.xlsx", milestone_sheet(category, batch, comment))},
        ).json()["id"]
        assert client.post(f"/api/milestone-imports/{batch_id}/confirm", headers=headers).status_code == 200
    paper = client.post(
        "/api/papers",
        headers=headers,
        data={"student_id": 1, "title": "合成论文", "expected_version": 0, "covered_student_ids": "[1]"},
        files={"file": ("synthetic.pdf", pdf())},
    )
    assert paper.status_code == 200, paper.text
    ids = {"blind_reviews": [], "defenses": []}
    for category, code, score in [
        ("blind_reviews", "B1", 70), ("blind_reviews", "B2", 85),
        ("blind_reviews", "B3", 85), ("blind_reviews", "B4", 95),
        ("defenses", "D1", 80), ("defenses", "D2", 90),
    ]:
        created = client.post(
            "/api/external-assessments",
            headers=headers,
            json={
                "category": category, "paper_version_id": paper.json()["id"], "batch": "模拟2026",
                "anonymous_code": code, "scores": {"quality": score}, "comment": "原文意见", "source": "合成来源",
            },
        )
        assert created.status_code == 200, created.text
        ids[category].append(created.json()["id"])
    milestone_ids = {
        item["category"]: item["id"]
        for item in client.get("/api/milestones").json()["items"]
        if item["data"]["考核批次"] in ("关键词选题批次", "关键词中期批次")
    }
    assert set(milestone_ids) == {"topic", "midterm"}
    return headers, ids, milestone_ids


def test_score_buckets_follow_the_template_limit():
    from aqp.external_assessments import score_buckets

    ten = score_buckets([70, 85, 85, 95], 100)
    assert len(ten) == 10 and [b["count"] for b in ten] == [0, 0, 0, 0, 0, 0, 0, 1, 2, 1]
    assert (ten[0]["low"], ten[0]["high"], ten[0]["includes_high"]) == (0, 10, False)
    assert (ten[-1]["low"], ten[-1]["high"], ten[-1]["includes_high"]) == (90, 100, True)
    # 上限不是 10 的整数倍时，最后一段收到上限为止
    assert [(b["low"], b["high"]) for b in score_buckets([3, 12, 25], 25)] == [(0, 10), (10, 20), (20, 25)]
    assert [(b["low"], b["high"]) for b in score_buckets([1], 8)] == [(0, 8)]
    # 没有模板上限时不分段
    assert score_buckets([1, 2], None) == []


def test_score_distribution_summarizes_each_score_item(client):
    seed(client)
    response = client.get(DISTRIBUTION)
    assert response.status_code == 200, response.text
    body = response.json()
    assert [(item["category"], item["template_version"], item["item"], item["limit"]) for item in body["items"]] == [
        ("blind_reviews", "simulation-v1", "quality", 100),
        ("defenses", "simulation-v1", "quality", 100),
    ]
    blind = body["items"][0]
    assert (blind["count"], blind["mean"], blind["median"], blind["minimum"], blind["maximum"]) == (
        4, 83.75, 85.0, 70.0, 95.0,
    )
    # 总体标准差：先平方差再取均值
    assert blind["std"] == pytest.approx((((70 - 83.75) ** 2 + 2 * (85 - 83.75) ** 2 + (95 - 83.75) ** 2) / 4) ** 0.5)
    assert [bucket["count"] for bucket in blind["buckets"]] == [0, 0, 0, 0, 0, 0, 0, 1, 2, 1]
    defense = body["items"][1]
    assert (defense["count"], defense["mean"], defense["median"]) == (2, 85.0, 85.0)
    assert [bucket["count"] for bucket in defense["buckets"]] == [0, 0, 0, 0, 0, 0, 0, 0, 1, 1]
    assert "标准差" in body["basis"] and "不代表" in body["basis"]
    # 评语原文不出现在分布结果里
    assert "原文意见" not in response.text


def test_score_distribution_only_covers_authorized_categories(client):
    headers, _, _ = seed(client)
    set_grants(
        client, headers,
        [(category, operation) for category, operation in FULL if category != "defenses" or operation == "maintain"],
    )
    body = client.get(DISTRIBUTION).json()
    assert [item["category"] for item in body["items"]] == ["blind_reviews"]
    # 没有任何评分的可见类别时返回空列表而不是报错
    set_grants(client, headers, [("papers", "view")])
    assert client.get(DISTRIBUTION).json()["items"] == []


def test_keywords_read_topic_and_midterm_comments(client):
    _, _, milestone_ids = seed(client)
    topic = client.get(KEYWORDS, params={"terms": "创新,不足,建议", "quotes": True, "source": "topic"}).json()
    assert topic["counts"] == {"创新": 1, "不足": 0, "建议": 0}
    assert topic["scanned"] >= 1 and topic["skipped"] == 0
    assert topic["quotes"] == [{
        "word": "创新", "record_id": milestone_ids["topic"], "category": "topic",
        "paper_version_id": None, "quote": "选题的创新性较强。",
    }]
    midterm = client.get(KEYWORDS, params={"terms": "创新,不足,建议", "quotes": True, "source": "midterm"}).json()
    assert midterm["counts"] == {"创新": 0, "不足": 1, "建议": 1}
    assert [(item["word"], item["quote"]) for item in midterm["quotes"]] == [
        ("不足", "中期完成度不足。"), ("建议", "建议补充实验。"),
    ]
    classified = client.get(KEYWORDS, params={"terms": "建议", "classify": True, "source": "midterm"}).json()
    assert classified["categories"]["修改建议"] == [
        {"record_id": milestone_ids["midterm"], "review_id": milestone_ids["midterm"], "quote": "建议补充实验。"}
    ]
    # 默认来源仍是盲审
    assert client.get(KEYWORDS, params={"terms": "创新"}).json()["counts"] == {"创新": 0}
    defenses = client.get(KEYWORDS, params={"terms": "原文", "source": "defenses"}).json()
    assert defenses["counts"] == {"原文": 2} and defenses["scanned"] == 2
    assert client.get(KEYWORDS, params={"terms": "创新", "source": "papers"}).status_code == 422


def test_midterm_thesis_association_uses_current_grants_and_excludes_missing_pairs(client):
    headers, _, _ = seed(client)
    query = {**SCOPE, "entry_year": 2025}
    response = client.get("/api/cultivation/factors", params=query)
    assert response.status_code == 200, response.text
    association = response.json()["midterm_thesis"]
    assert (association["sample_size"], association["excluded"], association["pearson_r"]) == (1, 0, None)
    assert (association["points"][0]["midterm"], association["points"][0]["quality"]) == (80, 83.75)
    set_grants(client, headers, FULL + [("basic", "view"), ("basic", "analyze")])
    assert client.get("/api/cultivation/factors", params=query).json()["midterm_thesis"] is None


def test_milestone_comment_keywords_need_identity_grant(client):
    headers, _, _ = seed(client)
    set_grants(
        client, headers,
        [(category, operation) for category, operation in FULL
         if not (category == "midterm" and operation == "identity")],
    )
    body = client.get(KEYWORDS, params={"terms": "不足,建议", "quotes": True, "source": "midterm"}).json()
    assert body["counts"] == {"不足": 0, "建议": 0}
    assert body["scanned"] == 0 and body["skipped"] >= 1
    assert body["quotes"] == []
    # 撤掉查看权限后记录不可见，连是否存在都不体现
    set_grants(
        client, headers,
        [(category, operation) for category, operation in FULL
         if not (category == "midterm" and operation in ("identity", "view"))],
    )
    hidden = client.get(KEYWORDS, params={"terms": "不足,建议", "quotes": True, "source": "midterm"}).json()
    assert hidden["scanned"] == 0 and hidden["skipped"] == 0 and hidden["quotes"] == []
