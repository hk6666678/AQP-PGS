"""Import synthetic evidence through the same workbooks used by the research office."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from aqp.accounts import create_user
from aqp.app import create_app
from aqp.store import connection, migrate
from fastapi.testclient import TestClient
from openpyxl import load_workbook


def submit_outputs(client, csrf, category, rows, legacy_width=None):
    endpoint = f"/api/{category}"
    book = load_workbook(BytesIO(client.get(f"{endpoint}/template").content))
    sheet = book.active
    if legacy_width is not None:
        sheet.delete_cols(legacy_width + 1, sheet.max_column - legacy_width)
    labels = [cell.value for cell in sheet[2]]
    for row in rows:
        sheet.append([row.get(label) for label in labels])
    stream = BytesIO()
    book.save(stream)
    headers = {"X-CSRF-Token": csrf}
    preview = client.post(
        f"{endpoint}/preview", headers=headers, data={"source_department": "模拟科研处"},
        files={"file": ("成果.xlsx", stream.getvalue())},
    )
    assert preview.status_code == 200, preview.text
    batch = preview.json()
    confirm = client.post(f"{endpoint}/previews/{batch['id']}/confirm", headers=headers,
                          json={"accept_changes": True})
    assert confirm.status_code == 200, confirm.text
    return [item["status"] for item in batch["items"]]


def test_imported_evidence_scores_through_the_portrait(tmp_path):
    database = tmp_path / "archive.sqlite3"
    with ZipFile(Path(__file__).resolve().parents[2] / "demo/aqp-demo.zip") as bundle:
        database.write_bytes(bundle.read("aqp.sqlite3"))
    migrate(database)
    with connection(database) as db:
        actor = create_user(db, "synthetic-office", "Synthetic-office-pass!", ["platform_admin"])
        db.execute("UPDATE users SET school_full=1,school_view=1 WHERE id=?", (actor,))

    affiliation = {"所属学院": "经济与管理学院", "专业": "管理科学与工程"}
    first = {**affiliation, "学号": "2325001001", "姓名": "徐望舒", "作者次序": 1}
    second = {**affiliation, "学号": "2355001001", "姓名": "周砚清", "作者次序": 2}
    paper = {"业务编号/DOI": "test-paper", "论文标题": "合著试验", "ISSN": "0000-0019",
             "发表日期": "2025-06-30", "发表年份": "2025", "共一署名依据": "正式署名页第1页"}
    rows = [{**paper, **first, "参与角色": "第一作者"}, {**paper, **second, "参与角色": "共同第一作者"}]
    patent = {**second, "申请号": "TEST-PATENT", "专利名称": "合成发明", "参与角色": "发明人",
              "专利类型": "发明", "申请日期": "2024-12-01", "受理日期": "2025-01-01", "授权日期": "2025-06-30"}

    with TestClient(create_app(database)) as client:
        login = client.post("/api/login", json={"username": "synthetic-office", "password": "Synthetic-office-pass!"})
        assert login.status_code == 200
        csrf = login.json()["csrf_token"]
        submit_outputs(client, csrf, "research-outputs", rows)
        submit_outputs(client, csrf, "patents", [patent])
        # Re-importing a legacy form must retain the evidence in the newer optional columns.
        assert submit_outputs(client, csrf, "research-outputs", rows, legacy_width=18) == ["duplicate"]
        assert submit_outputs(client, csrf, "patents", [patent], legacy_width=12) == ["duplicate"]

        def portrait():
            response = client.get("/api/students/2/stage-evaluation")
            assert response.status_code == 200, response.text
            data = response.json()
            return data, {row["key"]: row for row in data["research_scores"]}

        _, items = portrait()
        output = items["test-paper"]
        assert (output["base"], output["personal"]) == (4, 4)
        assert "正式署名页第1页" in output["basis"]
        assert (items["TEST-PATENT"]["base"], items["TEST-PATENT"]["personal"]) == (6, 3)

        for row in rows:
            row.update({"发表日期": "2024-06-30", "发表年份": "2024", "共一署名依据": "", "ISSN": "00000019"})
        submit_outputs(client, csrf, "research-outputs", rows)
        output = portrait()[1]["test-paper"]
        assert output["base"] == 8
        assert output["personal"] is None and output["status"] == "共一依据待补"
        # First author still scores even when co-first proof is missing for second author
        first_items = {r["key"]: r for r in client.get("/api/students/1/stage-evaluation").json()["research_scores"]}
        assert first_items["test-paper"]["personal"] == 8

        # Missing journal info in an uncatalogued year must classify as 待人工匹配 first
        for row in rows:
            row.update({"发表日期": "2023-10-01", "发表年份": "2023", "ISSN": "", "期刊名称": ""})
        submit_outputs(client, csrf, "research-outputs", rows)
        assert portrait()[1]["test-paper"]["status"] == "待人工匹配"

        for row in rows:
            row.update({"发表日期": "", "发表年份": "2025", "ISSN": "0000-0019", "共一署名依据": "正式署名页第1页"})
        submit_outputs(client, csrf, "research-outputs", rows)
        output = portrait()[1]["test-paper"]
        assert (output["status"], output["base"], output["personal"]) == ("发表日期待核", None, None)

        # Third author uses rank-3 factor (0.25) from simulation_authorship_factors
        third = {**affiliation, "学号": "2355001002", "姓名": "韩雨桐", "作者次序": 3, "参与角色": "第三作者"}
        dated_rows = [{**row, "发表日期": "2024-06-30", "发表年份": "2024"} for row in rows] + [
            {**paper, **third, "发表日期": "2024-06-30", "发表年份": "2024"}
        ]
        submit_outputs(client, csrf, "research-outputs", dated_rows)
        rank3_items = {r["key"]: r for r in client.get("/api/students/3/stage-evaluation").json()["research_scores"]}
        assert (rank3_items["test-paper"]["base"], rank3_items["test-paper"]["personal"]) == (8, 2)

        for row in rows:
            row.update({"发表日期": "2025-07-01", "发表年份": "2025"})
        submit_outputs(client, csrf, "research-outputs", rows)
        submit_outputs(client, csrf, "patents", [
            {**patent, "授权日期": "2025-07-01"},
            {**second, "申请号": "TEST-UNACCEPTED", "专利名称": "未受理发明", "参与角色": "发明人",
             "专利类型": "发明", "申请日期": "2024-12-01"},
            {**second, "申请号": "TEST-PRE-ENROLL", "专利名称": "入学前授权发明", "参与角色": "发明人",
             "专利类型": "发明", "申请日期": "2022-05-01", "受理日期": "2022-06-01", "授权日期": "2022-12-01"},
            {**second, "申请号": "TEST-UTILITY", "专利名称": "合成实用新型", "参与角色": "发明人",
             "专利类型": "实用新型", "申请日期": "2024-12-01", "受理日期": "2025-01-01", "授权日期": "2025-06-30"},
        ])
        _, items = portrait()
        assert "test-paper" not in items
        assert "TEST-UNACCEPTED" not in items
        assert "TEST-PRE-ENROLL" not in items
        assert "TEST-UTILITY" not in items
        assert (items["TEST-PATENT"]["status"], items["TEST-PATENT"]["personal"]) == ("已受理", 0)

        with connection(database) as db:
            db.execute("UPDATE users SET school_full=0,school_view=0 WHERE id=?", (actor,))
            for category in ("basic", "mentor_groups", "talent_evaluation", "research_papers"):
                for op in ("view", "identity", "analyze"):
                    db.execute("INSERT INTO grants VALUES (?,?,?,?,?)",
                               (actor, category, op, affiliation["所属学院"], affiliation["专业"]))
        limited, items = portrait()
        assert limited["research_restricted"] == ["专利"]
        assert all(item["kind"] == "论文" for item in items.values())
        assert limited["research_weighted_total"] is None
