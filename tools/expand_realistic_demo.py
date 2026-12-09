"""Append the second intake to a 30-student demo, preserving existing evidence."""

import argparse
import csv
import json
import random
import time
from collections import Counter
from pathlib import Path

import build_realistic_30_demo as base
import populate_realistic_theses as theses
from aqp.store import connection, migrate
from aqp.triclass_model import CLASS_LABELS, _extract_cohort, _run_training
from fastapi import FastAPI

JOURNALS = [
    "1000-9825",
    "1001-7372",
    "1000-131X",
    "0254-4156",
    "0529-1399",
    "1000-6788",
]
PRIORS = [
    "东南大学",
    "同济大学",
    "武汉理工大学",
    "浙江工业大学",
    "西南交通大学",
    "南京理工大学",
    "重庆大学",
]


def new_students():
    students = []
    with (
        Path(__file__)
        .with_name("realistic_students_31_60.csv")
        .open(encoding="utf-8-sig", newline="") as source
    ):
        cases = list(csv.DictReader(source))
    if [int(row["id"]) for row in cases] != list(range(31, 61)):
        raise ValueError("Expected student IDs 31 through 60 in roster order")
    for i, row in enumerate(cases):
        name, topic, finding = row["name"], row["topic"], row["midterm_finding"]
        year, centre = int(row["entry_year"]), int(row["course_centre"])
        progress, research = int(row["progress_score"]), int(row["research_score"])
        review = int(row["thesis_score"]) if row["thesis_score"] else None
        group = base.GROUPS[i // 5]
        doctoral = year == 2024
        number = f"{year % 100}{2 if doctoral else 5}{group['unit']}{31 + i:03}"
        rng = random.Random(number)
        public = ["G6001", "G6002"] if doctoral else ["G5001", "G5002", "G5003"]
        major = rng.sample(list(base.MAJOR[group["number"]]), 6)
        courses = [
            (
                code,
                f"{year}秋" if j < len(public) + 2 else f"{year + 1}春",
                min(99, max(58, centre + rng.randint(-9, 7))),
            )
            for j, code in enumerate(public + major)
        ]
        # Integrated PhD entrants continue the project started during their master's.
        spring = min(year + 1, 2025)
        planned = f"{spring}-03-14"
        late = i in (3, 13, 24)
        mid = min(year + 2, 2025)
        extra = {}
        if late:
            extra["warnings"] = [
                ("开题材料归档", planned, planned, f"{spring}-04-08"),
                ("中期补充验证材料", "2025-06-03", "2025-06-20", None),
            ]
        if year == 2022:
            extra["blind"] = (*base.THESIS_BLIND, "2025-03-07", "已提交")
        student = base.S(
            number,
            name,
            "博士" if doctoral else "硕士",
            year,
            "硕博连读" if doctoral else ("推荐免试" if i % 3 == 0 else "全国统考"),
            group["number"],
            group["mentors"][i % 2][0],
            "论文评阅期" if year == 2022 else "培养中期",
            "",
            PRIORS[i % len(PRIORS)],
            "5年" if doctoral else "3年",
            f"{2027 if doctoral else year + 3}-06-30",
            courses,
            [
                base.T(
                    f"{spring}年春季开题",
                    topic,
                    round((progress + centre) / 2),
                    planned,
                    f"{spring}-04-08" if late else planned,
                    row["proposal"],
                )
            ],
            [
                base.M(
                    f"{mid}年春季中期考核",
                    progress,
                    f"{mid}-06-03",
                    f"{mid}-06-03",
                    finding,
                    finding.split("，")[0] + "，阶段数据及实验记录已归档。",
                )
            ],
            research,
            review,
            progress=progress,
            **extra,
        )
        students.append(student)
    return students


def add_outputs(db, actor, students):
    roster = base.ROSTER + students
    for i, student in enumerate(students):
        sid = 31 + i
        group = i // 5
        title = student["topic"][0]["title"]
        issn = JOURNALS[group]
        journal = db.execute(
            "SELECT name FROM simulation_journals WHERE issn=?", (issn,)
        ).fetchone()[0]

        def save(table, title, details, authors, role, number=student["number"]):
            return base.save_output(
                db,
                actor,
                roster,
                table,
                f"SIM-{table}-{number}",
                title,
                details,
                authors,
                role,
            )

        # A student may contribute to a group project before leading a paper.
        peer = 31 + group * 5 + (i + 1) % 5
        authors = [sid, peer] if student["research"] >= 75 else [peer, sid]
        date = f"2025-{1 + i % 5:02}-{7 + i % 17:02}"
        oid = save(
            "research",
            title + "的对照实验分析",
            {
                "发表日期": date,
                "发表年份": "2025",
                "期刊名称": journal,
                "ISSN": issn,
                "卷期": f"2025年第{1 + i % 5}期",
                "页码": f"{41 + 3 * i}–{49 + 3 * i}",
            },
            authors,
            "第一作者",
        )
        db.execute(
            "INSERT INTO research_citations(output_id,snapshot_date,version,count,source_department,actor_id,reason) VALUES(?, ?,1,?,?,?,'合成引用快照')",
            (
                oid,
                base.CUTOFF,
                max(0, (student["research"] - 65) // 5),
                base.SOURCE["citations"],
                actor,
            ),
        )
        save(
            "conferences",
            base.GROUPS[group]["direction"] + "研究生春季学术交流会",
            {
                "会议日期": f"2025-05-{10 + group * 2:02}",
                "报告类型": "口头报告" if i % 3 else "海报展示",
                "会议范围": "国内",
            },
            [sid],
            "报告人",
        )
        if i % 5 in (0, 3):
            team = [sid, peer] if i % 5 == 0 else [sid, peer, sid - 1]
            save(
                "patents",
                "一种用于" + title + "的数据处理方法",
                {
                    "专利类型": "发明专利",
                    "申请日期": "2024-12-20",
                    "受理日期": "2025-01-13",
                    "专利状态": "已受理",
                },
                team,
                "第一发明人",
            )
            save(
                "awards",
                base.GROUPS[group]["field"] + "研究生实践项目成果奖",
                {"获奖等级": "校级", "获奖年份": "2025"},
                team,
                "项目负责人",
            )


def expand(path, folder):
    if not path.is_file() or not folder.is_dir():
        raise ValueError("需要已有演示数据库和附件目录")
    migrate(path)
    students = new_students()
    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        original = [
            tuple(r)
            for r in db.execute(
                "SELECT id,student_number,name FROM students ORDER BY id"
            )
        ]
        if original != [
            (i, s["number"], s["name"]) for i, s in enumerate(base.ROSTER, 1)
        ]:
            raise ValueError("需要未扩充的原始30人名单")
        actor = db.execute(
            "SELECT id FROM users WHERE school_full=1 AND active=1 ORDER BY id LIMIT 1"
        ).fetchone()
        # The sanitized release only contains disabled source identities. Grant one
        # in-transaction access for the very same portrait and PDF checks.
        if actor is None:
            actor = db.execute(
                "SELECT id FROM users WHERE username='demo-source-1' AND active=0 AND roles='[]'"
            ).fetchone()
            if actor is None:
                raise ValueError("缺少演示数据来源账号")
            db.execute(
                "UPDATE users SET active=1,school_full=1,school_view=1,roles=? WHERE id=?",
                (json.dumps(["platform_admin"]), actor[0]),
            )
            release = True
        else:
            release = False
        actor = actor[0]
        base.insert_sources(db, actor, int(time.time()), students, 31)
        mentors = dict(db.execute("SELECT mentor_number,id FROM mentor_directory"))
        groups = dict(db.execute("SELECT group_number,id FROM research_groups"))
        base.insert_student_stages(db, students, 31, mentors, groups)
        add_outputs(db, actor, students)
        rubric = theses.rubric_for(db, "stage-demo-v2")[1]
        font = theses.pdf_font()
        pending = [
            sid
            for sid, s in enumerate(students, 31)
            if s.get("blind") and s["thesis"] is None
        ]
        for s in theses.roster(db, submitted_pending=pending):
            if s["id"] >= 31:
                theses.populate_paper(
                    db,
                    s,
                    "优秀" if s["score"] >= 90 else "普通",
                    actor,
                    rubric,
                    folder,
                    font,
                    int(time.time()),
                )
        cohort = _extract_cohort(db, actor)
        if Counter(r["rule_class"] for r in cohort if r["grade"] == "2024") != {
            0: 5,
            1: 10,
            2: 5,
        }:
            raise ValueError(
                [
                    (r["student_id"], r["total"], r["rule_class"])
                    for r in cohort
                    if r["grade"] == "2024"
                ]
            )
        if Counter(r["grade"] for r in cohort) != {"2022": 20, "2023": 20, "2024": 20}:
            raise ValueError("入学年级分布异常")
        if Counter(r["group_name"] for r in cohort) != {
            g["name"]: 10 for g in base.GROUPS
        }:
            raise ValueError("导师组归属异常")
        fill_evaluation_snapshots(db, actor)
        if release:
            db.execute(
                "UPDATE users SET active=0,school_full=0,school_view=0,roles='[]' WHERE id=?",
                (actor,),
            )
    return cohort


def report(cohort):
    counts = Counter((r["grade"], r["stage"], r["rule_label"]) for r in cohort)
    run = _run_training(cohort, "softmax_logistic", 0.7, 42)
    return {
        "年级与阶段": [
            {
                "年级": grade,
                "阶段": stage,
                **{label: counts[grade, stage, label] for label in CLASS_LABELS},
            }
            for grade, stage in sorted({(r["grade"], r["stage"]) for r in cohort})
        ],
        **{
            key: run[key]
            for key in (
                "train_size",
                "test_size",
                "metrics",
                "calibration",
                "group_validation",
                "temporal_validation",
            )
        },
    }


def fill_evaluation_snapshots(db, actor):
    # The public scorer manages its own transactions. Run it on a private copy
    # of the current transaction, then import its results before committing.
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as temporary:
        scoring_path = Path(temporary) / "scores.sqlite3"
        scoring_path.write_bytes(db.serialize())
        app = FastAPI()
        base.register_evaluation(
            app, scoring_path, lambda db, request: ({"id": actor}, "")
        )
        score = next(route.endpoint for route in app.routes if route.name == "score")
        for sid in range(31, 61):
            score(base.ScoreInput(student_id=sid), None)
        with connection(scoring_path) as src:
            rows = src.execute(
                "SELECT student_id,rule_id,result,data_digest,created_by,created_at FROM evaluation_snapshots WHERE student_id>=31"
            )
            db.executemany(
                "INSERT INTO evaluation_snapshots(student_id,rule_id,result,data_digest,created_by,created_at) VALUES(?,?,?,?,?,?)",
                rows,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("attachments", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            report(expand(args.database, args.attachments)),
            ensure_ascii=False,
            indent=2,
        )
    )
