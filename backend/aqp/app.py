import hashlib
import os
import secrets
import sqlite3
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from aqp.accounts import (
    DUMMY_HASH,
    PASSWORDS,
    USERNAME_PATTERN,
    public_user,
    validate_password,
)
from aqp.store import audit, connection, database_path, migrate


class Login(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=USERNAME_PATTERN)
    password: str = Field(min_length=1, max_length=128)


class PasswordChange(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_app(db_path: Path | None = None) -> FastAPI:
    path = db_path or database_path()
    migrate(path)
    from aqp.account_sync import sync_person_accounts

    with connection(path) as db:
        db.execute("BEGIN IMMEDIATE")
        sync_person_accounts(db)
    app = FastAPI(title="AQP-PGS", docs_url=None, redoc_url=None)
    # 默认仅回环地址；反代部署时通过 AQP_ALLOWED_HOSTS 显式声明对外主机名。
    extra_hosts = [
        host.strip()
        for host in os.environ.get("AQP_ALLOWED_HOSTS", "").split(",")
        if host.strip()
    ]
    # TLS 终止反代下 request.base_url 为 http，浏览器 Origin 为 https：
    # 通过 AQP_ALLOWED_ORIGINS 声明对外 Origin，缺省仍与 base_url 严格比对。
    allowed_origins = {
        origin.strip().rstrip("/")
        for origin in os.environ.get("AQP_ALLOWED_ORIGINS", "").split(",")
        if origin.strip()
    }
    class _BodyTooLarge(Exception):
        pass

    class _BodyLimitMiddleware:
        def __init__(self, app_asgi: Any, max_bytes: int = 25 * 1024 * 1024) -> None:
            self.app = app_asgi
            self.max_bytes = max_bytes

        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            if scope["type"] != "http":
                await self.app(scope, receive, send)
                return
            for k, v in scope.get("headers", ()):
                if k.lower() == b"content-length":
                    try:
                        if int(v.decode("latin1")) > self.max_bytes:
                            resp = JSONResponse({"detail": "请求体超过25MB限制"}, status_code=413)
                            await resp(scope, receive, send)
                            return
                    except ValueError:
                        pass
            total = 0
            exceeded = False

            async def limited_receive() -> dict[str, Any]:
                nonlocal total, exceeded
                message = await receive()
                if message.get("type") == "http.request":
                    total += len(message.get("body", b""))
                    if total > self.max_bytes:
                        exceeded = True
                        raise _BodyTooLarge
                return message

            response_started = False

            async def tracked_send(message: dict[str, Any]) -> None:
                nonlocal response_started
                if exceeded:
                    return
                if message.get("type") == "http.response.start":
                    response_started = True
                await send(message)

            try:
                await self.app(scope, limited_receive, tracked_send)
            except _BodyTooLarge:
                exceeded = True
            if exceeded and not response_started:
                resp = JSONResponse({"detail": "请求体超过25MB限制"}, status_code=413)
                await resp(scope, receive, send)

    app.add_middleware(_BodyLimitMiddleware, max_bytes=25 * 1024 * 1024)
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", "testserver", *extra_hosts],
    )

    @app.middleware("http")
    async def protect(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > 25 * 1024 * 1024:
            return JSONResponse({"detail": "请求体超过25MB限制"}, status_code=413)
        origin = request.headers.get("origin")
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and origin
            and origin.rstrip("/") not in allowed_origins
            and origin != str(request.base_url).rstrip("/")
        ):
            return Response("跨来源请求已拒绝", status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    def current(db: sqlite3.Connection, request: Request) -> tuple[sqlite3.Row, str]:
        session = db.execute(
            "SELECT * FROM sessions WHERE token_hash=? AND expires_at>?",
            (token_hash(request.cookies.get("aqp_session", "")), int(time.time())),
        ).fetchone()
        user = (
            db.execute(
                "SELECT * FROM users WHERE id=? AND active=1", (session["user_id"],)
            ).fetchone()
            if session
            else None
        )
        if user is None:
            raise HTTPException(401, "请先登录")
        if user["must_change_password"] and request.url.path not in {
            "/api/me",
            "/api/change-password",
            "/api/logout",
        }:
            raise HTTPException(403, "首次登录请先修改初始密码")
        if request.method not in {"GET", "HEAD"} and not secrets.compare_digest(
            request.headers.get("X-CSRF-Token", ""), session["csrf"]
        ):
            raise HTTPException(403, "请求校验失败，请刷新页面")
        return user, session["csrf"]

    @app.post("/api/login")
    def login(body: Login, request: Request, response: Response) -> dict[str, object]:
        now = int(time.time())
        address = request.client.host if request.client else "unknown"
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM login_attempts WHERE created_at<?", (now - 300,))
            failures = db.execute(
                "SELECT COUNT(*) FROM login_attempts WHERE address=?", (address,)
            ).fetchone()[0]
            if failures >= 10:
                raise HTTPException(429, "登录尝试过多，请五分钟后重试")
            user = db.execute(
                "SELECT * FROM users WHERE username=?", (body.username,)
            ).fetchone()
            valid = PASSWORDS.verify(
                body.password, user["password_hash"] if user else DUMMY_HASH
            )
            if not user or not valid or not user["active"]:
                db.execute("INSERT INTO login_attempts(address,created_at,username) VALUES (?,?,?)", (address, now, body.username.lower()))
                audit(db, None, "login", body.username, "denied")
                db.commit()
                raise HTTPException(401, "用户名或密码错误，或账号已停用")
            db.execute(
                "DELETE FROM sessions WHERE token_hash=? OR expires_at<=?",
                (token_hash(request.cookies.get("aqp_session", "")), now),
            )
            token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            db.execute(
                "INSERT INTO sessions VALUES (?,?,?,?)",
                (token_hash(token), user["id"], csrf, now + 28800),
            )
            audit(db, user["id"], "login", str(user["id"]))
            response.set_cookie(
                "aqp_session",
                token,
                httponly=True,
                samesite="strict",
                max_age=28800,
                secure=request.url.scheme == "https",
            )
            return {"user": public_user(user, db), "csrf_token": csrf}

    @app.get("/api/me")
    def me(request: Request) -> dict[str, object]:
        with connection(path) as db:
            user, csrf = current(db, request)
            return {"user": public_user(user, db), "csrf_token": csrf}

    @app.post("/api/change-password")
    def change_password(body: PasswordChange, request: Request) -> dict[str, object]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            user, _ = current(db, request)
            if not PASSWORDS.verify(body.old_password, user["password_hash"]):
                audit(db, user["id"], "password.change", str(user["id"]), "denied")
                db.commit()
                raise HTTPException(403, "当前密码不正确")
            if PASSWORDS.verify(body.new_password, user["password_hash"]):
                raise HTTPException(422, "新密码不能与当前密码相同")
            try:
                validate_password(body.new_password)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
            db.execute(
                "UPDATE users SET password_hash=?,must_change_password=0,version=version+1 WHERE id=?",
                (PASSWORDS.hash(body.new_password), user["id"]),
            )
            db.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?",
                       (user["id"], token_hash(request.cookies["aqp_session"])))
            audit(db, user["id"], "password.change", str(user["id"]))
            return {"must_change_password": False}

    @app.post("/api/logout", status_code=204)
    def logout(request: Request) -> Response:
        with connection(path) as db:
            user, _ = current(db, request)
            db.execute(
                "DELETE FROM sessions WHERE token_hash=?",
                (token_hash(request.cookies.get("aqp_session", "")),),
            )
            audit(db, user["id"], "logout", str(user["id"]))
        response = Response(status_code=204)
        response.delete_cookie("aqp_session")
        return response

    # Account management routes are registered before the static application.
    from aqp.management import register_management

    register_management(app, path, current)
    from aqp.authorization import register_authorization

    register_authorization(app, path, current)
    from aqp.student_bindings import register_student_bindings

    register_student_bindings(app, path, current)
    from aqp.student_portal import register_student_portal

    register_student_portal(app, path, current)
    from aqp.audit_viewer import register_audit_viewer

    register_audit_viewer(app, path, current)
    from aqp.students import register_students

    register_students(app, path, current)
    from aqp.milestones import register_milestones

    register_milestones(app, path, current)

    from aqp.attachments import register_attachments

    register_attachments(app, path, current)

    from aqp.courses import register_courses

    register_courses(app, path, current)

    from aqp.mentor_groups import register_mentor_groups
    from aqp.model_connection import register_model_connection
    from aqp.reports import register_reports

    register_model_connection(app, path, current)
    from aqp.papers import register_papers

    semantic_history, paper_text_comparison = register_papers(app, path, current)
    from aqp.comparisons import register_comparisons

    paper_access, comparison_snapshot, comparison_history = register_comparisons(
        app, path, current
    )
    from aqp.eval_params import register_eval_params

    register_eval_params(app, path, current)

    from aqp.evaluation import register_evaluation

    snapshot_loader, evaluation_dashboard, evaluation_rolling = register_evaluation(app, path, current)
    register_mentor_groups(app, path, current, snapshot_loader)
    from aqp.mentor_research import register_mentor_research

    register_mentor_research(app, path, current)
    from aqp.data_quality import register_data_quality
    from aqp.import_wizard import register_import_wizard
    from aqp.journal_knowledge import register_journal_knowledge
    from aqp.knowledge_base import register_knowledge_base
    from aqp.student_process_insights import register_student_process_insights
    from aqp.thesis_insights import register_thesis_insights
    from aqp.triclass_model import register_triclass_model

    register_data_quality(app, path, current)
    register_import_wizard(app, path, current)
    register_knowledge_base(app, path, current)
    register_journal_knowledge(app, path, current)
    register_triclass_model(app, path, current)
    register_thesis_insights(app, path, current)
    register_student_process_insights(app, path, current)
    student_report, college_report = register_reports(app, path, current, snapshot_loader)
    from aqp.candidates import register_candidates

    candidate_access = register_candidates(
        app, path, current, paper_access, comparison_snapshot
    )
    from aqp.reviews import register_reviews

    review_history = register_reviews(app, path, current, paper_access, candidate_access)
    from aqp.resolutions import register_resolutions

    register_resolutions(app, path, current)
    from aqp.records import register_records

    register_records(app, path, current)
    from aqp.analysis import register_analysis

    analysis_loader = register_analysis(app, path, current)
    from aqp.agent import AgentLoaders, register_agent
    from aqp.exports import register_original_downloads
    from aqp.external_assessments import register_external_assessments

    review_keywords = register_external_assessments(app, path, current)

    agent_loaders = AgentLoaders(
        snapshot=snapshot_loader,
        analysis=analysis_loader,
        paper=paper_access,
        semantic=semantic_history,
        comparison=comparison_history,
        candidate=candidate_access,
        review=review_history,
        student_report=student_report,
        college_report=college_report,
        evaluation_dashboard=evaluation_dashboard,
        evaluation_rolling=evaluation_rolling,
        paper_text_comparison=paper_text_comparison,
        review_keywords=review_keywords,
    )
    register_agent(app, path, current, agent_loaders)
    from aqp.cultivation_models import register_cultivation_models

    register_cultivation_models(app, path, current, snapshot_loader)
    register_original_downloads(app, path, current)
    from aqp.research_outputs import register_research_outputs

    for output_category in ("research_papers", "patents", "awards", "conferences"):
        register_research_outputs(app, path, current, output_category)
    frontend = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if frontend.is_dir():
        app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
    return app

