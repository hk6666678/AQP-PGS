# ruff: noqa: F811
from uuid import uuid4

from test_accounts import client, login_admin  # noqa: F401


def test_directory_requires_explicit_grants_and_redacts_identity(client):
    headers = login_admin(client)
    actor = client.get("/api/me").json()["user"]["id"]
    body = {
        "number": "SYN-M1",
        "name": "Synthetic",
        "college": "Example",
        "major": "Math",
    }
    endpoint = "/api/mentor-groups/directory/mentors"
    assert client.post(endpoint, headers=headers, json=body).status_code == 403
    grants = [
        {
            "category": "mentor_groups",
            "operation": op,
            "college": "Example",
            "major": "Math",
        }
        for op in ["maintain", "view"]
    ]
    version = client.get(f"/api/users/{actor}/grants").json()["version"]
    response = client.put(
        f"/api/users/{actor}/grants",
        headers=headers,
        json={
            "expected_version": version,
            "request_id": str(uuid4()),
            "grants": grants,
        },
    )
    assert response.status_code == 200, response.text
    assert client.post(endpoint, headers=headers, json=body).status_code == 200
    assert client.post(endpoint, headers=headers, json=body).status_code == 409
    rows = client.get(endpoint).json()
    assert len(rows) == 1
    assert "name" not in rows[0]
    assert "mentor_number" not in rows[0]
    assert client.get("/api/access/grants").json() == grants


def test_relation_dates_history_conflicts_and_current_revocation(client, tmp_path):
    import json

    from aqp.store import connection
    from test_students import workbook

    headers = login_admin(client)
    actor = client.get("/api/me").json()["user"]["id"]
    grants = [
        {
            "category": category,
            "operation": operation,
            "college": "示例学院",
            "major": "计算机",
        }
        for category in [
            "basic",
            "mentor_groups",
            "courses",
            "research_papers",
            "patents",
            "awards",
            "conferences",
        ]
        for operation in ["maintain", "view", "identity", "analyze"]
    ]

    def authorize(values):
        version = client.get(f"/api/users/{actor}/grants").json()["version"]
        response = client.put(
            f"/api/users/{actor}/grants",
            headers=headers,
            json={
                "expected_version": version,
                "request_id": str(uuid4()),
                "grants": values,
            },
        )
        assert response.status_code == 200, response.text

    authorize(grants)
    batch = client.post(
        "/api/imports/basic/preview",
        headers=headers,
        data={"source_department": "Synthetic"},
        files={"file": ("synthetic.xlsx", workbook())},
    ).json()
    assert (
        client.post(f"/api/imports/{batch['id']}/confirm", headers=headers).status_code
        == 200
    )
    student_id = client.get("/api/students").json()["items"][0]["id"]
    directories = []
    for kind in ["mentors", "groups"]:
        response = client.post(
            f"/api/mentor-groups/directory/{kind}",
            headers=headers,
            json={
                "number": "SYN-1",
                "name": "Synthetic",
                "college": "示例学院",
                "major": "计算机",
            },
        )
        assert response.status_code == 200
        directories.append(response.json()["id"])
    body = {
        "student_id": student_id,
        "mentor_id": directories[0],
        "group_id": directories[1],
        "start_date": "2025-09-01",
        "end_date": None,
        "source_department": "Synthetic",
        "reason": "Synthetic initial relationship",
    }
    endpoint = "/api/mentor-groups/relations"
    for invalid in ["2025-2-01", "2025-02-30", "2025-01-01T00:00:00Z"]:
        assert (
            client.post(
                endpoint, headers=headers, json={**body, "start_date": invalid}
            ).status_code
            == 422
        )
    assert (
        client.post(
            endpoint, headers=headers, json={**body, "end_date": "2024-01-01"}
        ).status_code
        == 422
    )
    created = client.post(endpoint, headers=headers, json=body)
    assert created.status_code == 200, created.text
    rid = created.json()["id"]
    assert client.post(endpoint, headers=headers, json=body).status_code == 409
    assert (
        client.put(
            f"{endpoint}/{rid}",
            headers=headers,
            json={**body, "end_date": "2026-06-30", "expected_version": 1},
        ).json()["version"]
        == 2
    )
    assert (
        client.put(
            f"{endpoint}/{rid}", headers=headers, json={**body, "expected_version": 1}
        ).status_code
        == 409
    )
    history = client.get(f"{endpoint}/{rid}/history").json()["items"]
    assert [item["version"] for item in history] == [1, 2]
    assert history[0]["data"]["end_date"] is None
    assert history[1]["data"]["end_date"] == "2026-06-30"
    facts = client.get("/api/mentor-groups/facts?as_of=2026-01-01").json()
    assert facts["student_count"] == 1
    assert facts["graduation"]["status"] == "missing"
    assert facts["delay"]["status"] == "missing"
    with connection(tmp_path / "accounts.sqlite3") as db:
        db.execute(
            """UPDATE students SET payload=json_set(payload,'$.预计毕业日期','2025-12-01',
               '$.实际毕业日期','2025-12-20','$.毕业去向','工业界') WHERE id=?""",
            (student_id,),
        )
    dated = client.get("/api/mentor-groups/facts?as_of=2026-01-01").json()
    assert dated["graduation"]["completed"] == 1
    assert dated["graduation"]["destinations"] == {"工业界": 1}
    assert dated["delay"]["late"] == 1
    effectiveness = client.get(
        "/api/mentor-groups/facts",
        params={"as_of": "2026-01-01", "mentor_id": directories[0]},
    ).json()["effectiveness"]
    assert effectiveness["students"] == 1
    assert effectiveness["scored"] == 0
    assert effectiveness["rate"] is None
    assert effectiveness["stability"] is None
    assert effectiveness["acceleration"] is None
    assert effectiveness["benchmark"]["rate"] == {"count": 0, "mean": None}
    profile_url = f"/api/mentor-groups/directory/mentors/{directories[0]}/profile"
    profile = {"title": "副教授", "direction": "合成计算", "effective_on": "2025-12-01"}
    assert client.post(profile_url, headers=headers, json=profile).status_code == 200
    assert client.post(profile_url, headers=headers, json={**profile, "title": "教授"}).status_code == 409
    before = client.get("/api/mentor-groups/facts", params={
        "as_of": "2025-11-01", "mentor_id": directories[0],
    }).json()["effectiveness"]["matched_benchmark"]
    assert "reason" in before
    matched = client.get("/api/mentor-groups/facts", params={
        "as_of": "2026-01-01", "mentor_id": directories[0],
    }).json()["effectiveness"]["matched_benchmark"]
    assert matched["profile"] == profile
    assert matched["peer_count"] == 0
    assert matched["current"]["delay"] == 100
    from io import BytesIO

    from openpyxl import load_workbook

    for category, endpoint_name in [
        ("research_papers", "research-outputs"),
        ("patents", "patents"),
        ("awards", "awards"),
        ("conferences", "conferences"),
    ]:
        book = load_workbook(
            BytesIO(client.get(f"/api/{endpoint_name}/template").content)
        )
        sheet = book.active
        extra = {
            "research_papers": ["2026"],
            "patents": ["发明", "2026-01-01"],
            "awards": ["国家级", "2026"],
            "conferences": ["口头报告", "2026-01-01"],
        }[category]
        sheet.append(
            [
                "SYN-OUTPUT-1",
                "Synthetic output",
                "001",
                "合成学生",
                1,
                "第一作者",
                "示例学院",
                "计算机",
                *extra,
            ]
        )
        stream = BytesIO()
        book.save(stream)
        preview = client.post(
            f"/api/{endpoint_name}/preview",
            headers=headers,
            data={"source_department": "Synthetic"},
            files={"file": ("synthetic.xlsx", stream.getvalue())},
        )
        assert preview.status_code == 200, preview.text
        confirmed = client.post(
            f"/api/{endpoint_name}/previews/{preview.json()['id']}/confirm",
            headers=headers,
            json={"accept_changes": False},
        )
        assert confirmed.status_code == 200, confirmed.text
        category_facts = client.get("/api/mentor-groups/facts?as_of=2026-01-01").json()[
            "categories"
        ][category]
        assert category_facts["student_count"] == 1
        assert category_facts["distinct_outputs"] == 1
        assert category_facts["participations_per_student"] == 1
        assert category_facts["items"][0]["title"] == "Synthetic output"
    assert (
        client.get("/api/mentor-groups/facts?as_of=2026-09-01").json()["student_count"]
        == 0
    )
    with connection(tmp_path / "accounts.sqlite3") as db:
        db.execute("UPDATE mentor_group_relations SET end_date=NULL WHERE id=?", (rid,))
        batch_id = db.execute("SELECT id FROM import_batches LIMIT 1").fetchone()["id"]
        for index, score in enumerate((90, 65, 75, 85)):
            number = "001" if index == 0 else f"peer{index}"
            member_id = student_id
            if index != 0:
                member_id = db.execute(
                    """INSERT INTO students(research_id,student_number,name,college,major,level,entry_year,payload)
                    VALUES(?,?,?,?,?,'硕士',2025,'{}')""",
                    (number, number, number, "示例学院", "计算机"),
                ).lastrowid
                db.execute(
                    """INSERT INTO mentor_group_relations(student_id,mentor_id,group_id,start_date,source_department)
                    VALUES(?,?,?,'2025-09-01','Synthetic')""",
                    (member_id, *directories),
                )
            source = db.execute(
                """INSERT INTO import_rows(batch_id,sheet,row_number,raw_json,normalized_json,state)
                VALUES(?,'Courses',?,'{}','{}','valid')""",
                (batch_id, 100 + index),
            ).lastrowid
            db.execute(
                """INSERT INTO course_records(student_number,course_code,term,attempt,student_id,payload,state,source_row_id)
                VALUES(?,'SYN-COURSE','2025秋',1,?,?,'linked',?)""",
                (number, member_id, json.dumps({
                    "所属学院": "示例学院", "专业": "计算机",
                    "评分制度": "百分制", "原始成绩": str(score),
                }), source),
            )
    comparison_url = f"/api/cultivation/students/{student_id}/mentor-course-comparison"
    comparison = client.get(comparison_url)
    assert comparison.status_code == 200, comparison.text
    course = comparison.json()["items"][0]
    assert course["score"] == 90 and course["peer_mean"] == 75 and course["peer_count"] == 3
    authorize([])
    assert client.get(comparison_url).status_code == 403
    assert client.get(endpoint).json()["items"] == []
    assert client.get(f"{endpoint}/{rid}/history").status_code == 404
    assert (
        client.get("/api/mentor-groups/facts?as_of=2026-01-01").status_code
        == 403
    )


def test_directory_excel_preview_confirmation_and_revalidation(client):
    from io import BytesIO

    from openpyxl import load_workbook

    headers = login_admin(client)
    actor = client.get("/api/me").json()["user"]["id"]
    grants = [
        {
            "category": "mentor_groups",
            "operation": op,
            "college": "Example",
            "major": "Math",
        }
        for op in ["maintain", "view", "identity"]
    ]
    version = client.get(f"/api/users/{actor}/grants").json()["version"]
    assert (
        client.put(
            f"/api/users/{actor}/grants",
            headers=headers,
            json={
                "expected_version": version,
                "request_id": str(uuid4()),
                "grants": grants,
            },
        ).status_code
        == 200
    )
    book = load_workbook(
        BytesIO(client.get("/api/mentor-groups/templates/mentors").content)
    )
    book.active.append(["SYN-EXCEL-1", "Synthetic", "Example", "Math"])
    stream = BytesIO()
    book.save(stream)

    def preview():
        return client.post(
            "/api/mentor-groups/import/mentors",
            headers=headers,
            data={"source_department": "Synthetic"},
            files={"file": ("synthetic.xlsx", stream.getvalue())},
        )

    batch = preview()
    assert batch.status_code == 200, batch.text
    assert batch.json()["row_count"] == 1
    assert client.get("/api/mentor-groups/directory/mentors").json() == []
    confirmed = client.post(
        f"/api/mentor-groups/previews/{batch.json()['id']}/confirm", headers=headers
    )
    assert confirmed.status_code == 200, confirmed.text
    row = client.get("/api/mentor-groups/directory/mentors").json()[0]
    assert row["mentor_number"] == "SYN-EXCEL-1"
    assert (
        client.post(
            f"/api/mentor-groups/previews/{batch.json()['id']}/confirm", headers=headers
        ).status_code
        == 409
    )
    assert preview().status_code == 409
    body = {
        "number": row["mentor_number"],
        "name": "Corrected synthetic",
        "college": "Example",
        "major": "Math",
        "expected_version": row["version"],
        "reason": "Synthetic correction",
    }
    assert (
        client.put(
            f"/api/mentor-groups/directory/mentors/{row['id']}",
            headers=headers,
            json=body,
        ).json()["version"]
        == 2
    )
    assert (
        client.put(
            f"/api/mentor-groups/directory/mentors/{row['id']}",
            headers=headers,
            json=body,
        ).status_code
        == 409
    )

def test_batch_assignment_transfer_and_visibility(client, tmp_path):
    from datetime import date, timedelta
    from io import BytesIO

    from aqp.store import connection
    from openpyxl import load_workbook
    from test_students import workbook

    headers = login_admin(client)
    actor = client.get("/api/me").json()["user"]["id"]
    primary = {"college": "示例学院", "major": "计算机"}
    restricted = {**primary, "major": "限制专业"}

    def authorize(scopes, operations):
        url = f"/api/users/{actor}/grants"
        grants = [
            {"category": category, "operation": operation, **scope}
            for scope in scopes for category in ("basic", "mentor_groups") for operation in operations
        ]
        response = client.put(url, headers=headers, json={
            "expected_version": client.get(url).json()["version"],
            "request_id": str(uuid4()), "grants": grants,
        })
        assert response.status_code == 200, response.text

    authorize([primary, restricted], ["view", "maintain", "identity"])
    book = load_workbook(BytesIO(workbook()))
    for n in range(3, 7):
        book.active.append([f"00{n}", f"合成学生{n}", *primary.values(), "硕士", "2025"])
    stream = BytesIO()
    book.save(stream)
    preview = client.post("/api/imports/basic/preview", headers=headers,
                          data={"source_department": "Synthetic"}, files={"file": ("synthetic.xlsx", stream.getvalue())})
    assert client.post(f"/api/imports/{preview.json()['id']}/confirm", headers=headers).status_code == 200

    base = "/api/mentor-groups"
    first, second, third, fourth, fifth = [row["id"] for row in client.get(f"{base}/students").json()]

    def directory(kind, number, scope):
        response = client.post(f"{base}/directory/{kind}", headers=headers,
                               json={"number": number, "name": number, **scope})
        assert response.status_code == 200, response.text
        return response.json()["id"]

    former = directory("mentors", "FORMER", primary)
    target = directory("mentors", "TARGET", primary)
    hidden = directory("mentors", "HIDDEN", restricted)
    group = directory("groups", "GROUP", primary)
    today = date.today()
    previous_day = (today - timedelta(days=1)).isoformat()
    old_ids = []
    for student, mentor, start in [(first, former, "2025-01-01"), (second, former, today.isoformat()),
                                   (third, hidden, "2025-01-01")]:
        response = client.post(f"{base}/relations", headers=headers, json={
            "student_id": student, "mentor_id": mentor, "group_id": group, "start_date": start,
            "source_department": "Synthetic", "reason": "测试初始关系",
        })
        assert response.status_code == 200, response.text
        old_ids.append(response.json()["id"])

    authorize([primary], ["view", "maintain", "identity"])
    options = {row["id"]: row for row in client.get(f"{base}/students").json()}
    assert options[first]["active_mentor_name"] == "FORMER"
    assert options[first]["active_group_id"] == group
    assert options[first]["college"] == primary["college"]
    assert not options[third]["has_active_relation"]
    assert options[third]["active_mentor_id"] is None
    assert options[third]["active_group_name"] is None
    past = client.post(f"{base}/relations", headers=headers, json={
        "student_id": fifth, "mentor_id": former, "group_id": group, "start_date": "2025-09-01",
        "end_date": previous_day, "source_department": "Synthetic", "reason": "历史指导关系",
    })
    assert past.status_code == 200, past.text
    with connection(tmp_path / "accounts.sqlite3") as db:
        db.execute("UPDATE students SET payload=json_set(payload,'$.导师姓名','FORMER') WHERE id=?", (fifth,))
    matching = client.get(f"{base}/auto-match/preview").json()
    assert matching["unassigned_total"] == 2
    assert [row["student_id"] for row in matching["matched"]] == [fifth]
    assert matching["matched"][0]["start_date"] == today.isoformat()
    auto = f"{base}/auto-match/apply"
    assert client.post(auto, headers=headers, json={"items": []}).json()["created"] == 0
    edited = {**matching["matched"][0], "mentor_id": target}
    denied = client.post(auto, headers=headers, json={"items": [{**edited, "mentor_id": hidden}]}).json()
    assert denied["created"] == 0
    assert len(denied["skipped"]) == 1

    payload = {"student_ids": [first, second, third, fourth, fourth, 99999],
               "mentor_id": target, "group_id": group, "start_date": today.isoformat()}
    endpoint = f"{base}/relations/batch-assign"
    response = client.post(endpoint, headers=headers, json=payload)
    assert response.status_code == 200, response.text
    result = response.json()
    assert (result["created"], result["transferred"]) == (1, 1)
    assert [row["student_id"] for row in result["skipped"]] == [second, third, 99999]
    assert "开始日期" in result["skipped"][0]["reason"]
    assert "无权维护" in result["skipped"][1]["reason"]
    assert result["skipped"][2]["student_name"] is None
    assert "已存在" in client.post(endpoint, headers=headers, json=payload).json()["skipped"][0]["reason"]
    assert client.post(endpoint, headers=headers, json={**payload, "mentor_id": hidden}).status_code == 403
    assert client.post(endpoint, headers=headers, json={**payload, "student_ids": [0]}).status_code == 422
    assert client.post(endpoint, headers=headers, json={**payload, "end_date": previous_day}).status_code == 422

    history = client.get(f"{base}/relations/{old_ids[0]}/history").json()["items"]
    assert [row["version"] for row in history] == [1, 2]
    assert history[-1]["data"]["end_date"] == previous_day
    assert history[-1]["reason"].startswith("转入新导师自动结束原指导关系")
    with connection(tmp_path / "accounts.sqlite3") as db:
        assert db.execute("SELECT target FROM audit WHERE action='mentor_groups.relation.auto_close'").fetchone()[0] == str(old_ids[0])
        assert all(row["end_date"] is None for row in db.execute(
            "SELECT end_date FROM mentor_group_relations WHERE id IN (?, ?)", old_ids[1:]
        ))
    mentors = {row["id"]: row for row in client.get(f"{base}/directory/mentors").json()}
    assert mentors[target]["active_student_count"] == 2
    assert mentors[target]["group_names"] == ["GROUP"]
    assert hidden not in mentors
    groups = client.get(f"{base}/directory/groups").json()
    assert groups[0]["active_mentor_count"] == 2
    assert groups[0]["active_student_count"] == 3

    assert client.post(auto, headers=headers, json={"items": [edited]}).json()["created"] == 1
    assert client.post(auto, headers=headers, json={}).json()["created"] == 0
    assert client.get(f"{base}/auto-match/preview").json()["unassigned_total"] == 0

    authorize([primary], ["view", "maintain"])
    options = {row["id"]: row for row in client.get(f"{base}/students").json()}
    assert options[first]["active_mentor_id"] == target
    assert options[first]["active_mentor_name"] is None
    assert options[first]["active_group_name"] is None
    assert "合成学生" not in options[first]["label"]
    assert all(not row["group_names"] for row in client.get(f"{base}/directory/mentors").json())
