"""学号/工号登录账号自动同步。

学生用学号、导师用工号登录；导入基础档案或导师目录时自动建号，
初始密码为学号/工号后 6 位（不足 6 位取完整号），首次登录强制改密。
"""

import json
import sqlite3
import time
from typing import Any, get_args

from aqp.accounts import PASSWORDS
from aqp.authorization import Category
from aqp.store import audit

MENTOR_AUTO_OPERATIONS = ("view", "analyze", "identity", "review", "export")


def initial_password(identifier: str) -> str:
    return identifier[-6:] if len(identifier) >= 6 else identifier


def _create_account(
    db: sqlite3.Connection,
    *,
    username: str,
    person_column: str,
    person_id: int,
    roles: set[str],
) -> int | None:
    if db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
        return None
    cursor = db.execute(
        "INSERT INTO users(username,password_hash,roles,active,created_at,"
        f"must_change_password,{person_column}) VALUES (?,?,?,1,?,1,?)",
        (
            username,
            PASSWORDS.hash(initial_password(username)),
            json.dumps(sorted(roles)),
            int(time.time()),
            person_id,
        ),
    )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def sync_mentor_grants(db: sqlite3.Connection, user_id: int, mentor_id: int) -> None:
    """导师账号自动获得名下学生所在学院/专业的查看、分析、身份、复核与导出授权。"""
    combos = db.execute(
        "SELECT DISTINCT s.college, s.major FROM mentor_group_relations r "
        "JOIN students s ON s.id=r.student_id "
        "WHERE r.mentor_id=? AND s.active=1 "
        "AND (r.end_date IS NULL OR r.end_date>=date('now'))",
        (mentor_id,),
    ).fetchall()
    for combo in combos:
        for category in get_args(Category):
            for operation in MENTOR_AUTO_OPERATIONS:
                db.execute(
                    "INSERT OR IGNORE INTO grants(user_id,category,operation,college,major) "
                    "VALUES (?,?,?,?,?)",
                    (
                        user_id,
                        category,
                        operation,
                        combo["college"],
                        combo["major"],
                    ),
                )


def sync_person_accounts(
    db: sqlite3.Connection, actor: int | None = None
) -> dict[str, Any]:
    """为未建号的在册学生和导师自动生成/绑定登录账号，幂等可重复执行。"""
    students_created = 0
    mentors_created = 0
    conflicts: list[str] = []
    for row in db.execute("SELECT * FROM students WHERE active=1 ORDER BY id"):
        number = str(row["student_number"] or "").strip()
        if not number or db.execute(
            "SELECT 1 FROM users WHERE student_id=?", (row["id"],)
        ).fetchone():
            continue
        user_id = _create_account(
            db,
            username=number,
            person_column="student_id",
            person_id=row["id"],
            roles={"student"},
        )
        if user_id is None:
            conflicts.append(number)
            continue
        students_created += 1
    for row in db.execute("SELECT * FROM mentor_directory ORDER BY id"):
        number = str(row["mentor_number"] or "").strip()
        user = db.execute(
            "SELECT * FROM users WHERE mentor_id=?", (row["id"],)
        ).fetchone()
        if user is None and row["user_id"]:
            user = db.execute(
                "SELECT * FROM users WHERE id=?", (row["user_id"],)
            ).fetchone()
        if user is None:
            if not number:
                continue
            user_id = _create_account(
                db,
                username=number,
                person_column="mentor_id",
                person_id=row["id"],
                roles={"mentor"},
            )
            if user_id is None:
                conflicts.append(number)
                continue
            mentors_created += 1
        else:
            user_id = user["id"]
            if user["mentor_id"] != row["id"]:
                if db.execute(
                    "SELECT 1 FROM users WHERE mentor_id=? AND id<>?",
                    (row["id"], user_id),
                ).fetchone():
                    conflicts.append(number)
                    continue
                db.execute(
                    "UPDATE users SET mentor_id=? WHERE id=?", (row["id"], user_id)
                )
        if row["user_id"] != user_id:
            db.execute(
                "UPDATE mentor_directory SET user_id=? WHERE id=?", (user_id, row["id"])
            )
        sync_mentor_grants(db, user_id, row["id"])
    if students_created or mentors_created or conflicts:
        audit(
            db,
            actor,
            "account.auto_sync",
            "users",
            outcome="success" if not conflicts else "partial",
            details={
                "students_created": students_created,
                "mentors_created": mentors_created,
                "conflicts": conflicts,
            },
        )
    return {
        "students_created": students_created,
        "mentors_created": mentors_created,
        "conflicts": conflicts,
    }
