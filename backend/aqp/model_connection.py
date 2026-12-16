"""Approved model boundary; callers must filter business data before invocation."""

import logging
import os
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr, model_validator
from starlette.responses import Response

from aqp.accounts import require_admin
from aqp.store import audit, connection

# Set only around requests made by the in-process fixture harness. Neither a
# saved configuration nor a request header can grant this permission.
synthetic_fixture_db: ContextVar[Path | None] = ContextVar(
    "synthetic_fixture_db", default=None
)
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def model_target_allowed(path: Path, config: "ModelConfig", purpose: str) -> bool:
    if urlsplit(config.endpoint).hostname in LOOPBACK_HOSTS:
        return True
    if purpose not in {"agent", "review", "papers"}:
        return False
    if (
        not config.external_authorized
        or config.endpoint != "https://dashscope.aliyuncs.com/compatible-mode/v1"
        or config.model not in {"qwen3.8-max-0902", "qwen-plus"}
    ):
        return False
    target_db = path.resolve()
    if purpose != "papers" and synthetic_fixture_db.get() == target_db:
        return True
    # The existing explicit binding is retained for approved demo deployments.
    agent_db = os.environ.get("AQP_BAILIAN_BUSINESS_AGENT_DB")
    if agent_db and Path(agent_db).resolve() == target_db:
        return purpose == "agent"
    demo_db = os.environ.get("AQP_BAILIAN_AGENT_DB")
    return bool(demo_db and Path(demo_db).resolve() == target_db)


class ModelConfig(BaseModel):
    expected_version: int = Field(default=0, ge=0)
    enabled: bool = False
    approved: bool = False
    approval_reference: str = Field(default="", max_length=500)
    external_authorized: bool = False
    endpoint: str = Field(default="", max_length=500)
    model: str = Field(default="", max_length=100)
    key_env: str = Field(
        default="AQP_MODEL_KEY_LOCAL", pattern=r"^AQP_MODEL_KEY_[A-Z0-9_]+$"
    )
    allowed_purposes: list[Literal["papers", "agent", "review"]] = Field(default_factory=list)
    max_input_chars: int = Field(default=60000, ge=1000, le=200000)
    max_output_tokens: int = Field(default=4096, ge=128, le=8192)
    timeout_seconds: int = Field(default=60, ge=5, le=120)

    @model_validator(mode="after")
    def approved_target(self) -> "ModelConfig":
        if self.endpoint:
            url = urlsplit(self.endpoint)
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username
                or url.password
                or url.query
                or url.fragment
            ):
                raise ValueError("仅允许不含凭证和查询参数的 HTTP(S) 模型地址")
            local = url.hostname in LOOPBACK_HOSTS
            if not local and not self.external_authorized:
                raise ValueError("非回环服务需要明确外部网络授权")
            if not local and url.scheme != "https":
                raise ValueError("非本机连接须使用 HTTPS")
        if self.enabled and not (
            self.approved
            and self.approval_reference.strip()
            and self.endpoint
            and self.model
            and self.allowed_purposes
        ):
            raise ValueError("启用需审批依据、模型地址、名称及允许用途")
        return self


def config_from(db: sqlite3.Connection) -> tuple[ModelConfig, int]:
    row = db.execute(
        "SELECT * FROM model_configs ORDER BY version DESC LIMIT 1"
    ).fetchone()
    return (
        (ModelConfig.model_validate_json(row["payload"]), row["version"])
        if row
        else (ModelConfig(), 0)
    )


def default_runner(config: ModelConfig, text: str) -> str:
    if len(text) > config.max_input_chars:
        raise HTTPException(413, "模型输入超过长度限制；未发送，请缩小材料范围")
    from langchain_openai import ChatOpenAI
    from langsmith import tracing_context

    key = os.environ.get(config.key_env)
    if not key:
        raise HTTPException(503, "模型凭证未配置")
    with httpx.Client(  # noqa: SIM117
        follow_redirects=False, trust_env=False, timeout=config.timeout_seconds
    ) as client:
        with tracing_context(enabled=False):
            model = ChatOpenAI(
                model=config.model,
                base_url=config.endpoint,
                api_key=SecretStr(key),
                http_client=client,
                timeout=config.timeout_seconds,
                max_completion_tokens=config.max_output_tokens,
                max_retries=2,
            )
            output = model.invoke(text, config={"callbacks": []})
            if usage := output.usage_metadata:
                logging.getLogger(__name__).info(
                    "model_usage input_tokens=%s output_tokens=%s total_tokens=%s",
                    usage["input_tokens"],
                    usage["output_tokens"],
                    usage["total_tokens"],
                )
            if not isinstance(output.content, str):
                raise HTTPException(502, "模型返回非文本内容")
            return output.content


def default_stream_runner(config: ModelConfig, text: str) -> Iterator[str]:
    if len(text) > config.max_input_chars:
        raise HTTPException(413, "模型输入超过长度限制；未发送，请缩小材料范围")
    from langchain_openai import ChatOpenAI
    from langsmith import tracing_context

    key = os.environ.get(config.key_env)
    if not key:
        raise HTTPException(503, "模型凭证未配置")
    with httpx.Client(  # noqa: SIM117
        follow_redirects=False, trust_env=False, timeout=config.timeout_seconds
    ) as client:
        with tracing_context(enabled=False):
            model = ChatOpenAI(
                model=config.model,
                base_url=config.endpoint,
                api_key=SecretStr(key),
                http_client=client,
                timeout=config.timeout_seconds,
                max_completion_tokens=config.max_output_tokens,
                max_retries=2,
            )
            for chunk in model.stream(text, config={"callbacks": []}):
                content = getattr(chunk, "content", "")
                if isinstance(content, str) and content:
                    yield content


def _validated_model_call(
    path: Path, purpose: str, text: str, *, external_review_text: str | None = None
) -> tuple[ModelConfig, str]:
    with connection(path) as db:
        config, _ = config_from(db)
    if (
        not config.enabled
        or not config.approved
        or purpose not in config.allowed_purposes
    ):
        raise HTTPException(503, "模型未启用或用途未获准")
    if not model_target_allowed(path, config, purpose):
        raise HTTPException(403, "当前部署未授权此外部模型或用途")
    if purpose == "review" and urlsplit(config.endpoint).hostname not in LOOPBACK_HOSTS:
        if external_review_text is None:
            raise HTTPException(403, "外部评审仅允许发送获准的模拟计分事实")
        text = external_review_text
    return config, text


def ensure_model_ready(
    path: Path, purpose: str, *, require_external_review_text: bool = False
) -> ModelConfig:
    """Verify model enablement, purpose approval, target boundary, and credential before external calls."""
    config, _ = _validated_model_call(
        path,
        purpose,
        "",
        external_review_text="" if require_external_review_text else None,
    )
    if not os.environ.get(config.key_env):
        raise HTTPException(503, "模型凭证未配置")
    return config


def invoke_model(path: Path, purpose: str, text: str, *, external_review_text: str | None = None) -> str:
    """No fallback and no unapproved network calls. No raw payload in errors."""
    config, payload = _validated_model_call(
        path, purpose, text, external_review_text=external_review_text
    )
    try:
        return default_runner(config, payload)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 -- never expose provider exceptions or credentials
        raise HTTPException(502, "模型连接失败或超时，请检查获准服务") from None


def stream_model(
    path: Path, purpose: str, text: str, *, external_review_text: str | None = None
) -> Iterator[str]:
    """Streaming counterpart of invoke_model with identical boundary checks."""
    config, payload = _validated_model_call(
        path, purpose, text, external_review_text=external_review_text
    )
    try:
        yield from default_stream_runner(config, payload)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 -- never expose provider exceptions or credentials
        raise HTTPException(502, "模型连接失败或超时，请检查获准服务") from None


def register_model_connection(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_error(
        request: Request, error: RequestValidationError
    ) -> Response:
        if request.url.path.startswith("/api/model/"):
            return JSONResponse(
                status_code=422,
                content={
                    "detail": "模型配置格式无效；检查地址、审批依据、用途及环境变量名称"
                },
            )
        return await request_validation_exception_handler(request, error)

    @app.get("/api/model/config")
    def get_config(request: Request) -> dict[str, object]:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
            config, version = config_from(db)
            return {
                **config.model_dump(),
                "version": version,
                "credential_configured": bool(os.environ.get(config.key_env)),
                "external_tracing": False,
            }

    @app.get("/api/model/status")
    def status(request: Request) -> dict[str, object]:
        with connection(path) as db:
            current(db, request)
            config, version = config_from(db)
            if not config.enabled or not config.approved:
                blocker = "Agent 未启用"
            elif "agent" not in config.allowed_purposes:
                blocker = "当前模型配置未授权 Agent 用途"
            elif not model_target_allowed(path, config, "agent"):
                blocker = "当前部署未授权此外部模型用于 Agent。"
            elif not os.environ.get(config.key_env):
                blocker = "模型凭证尚未配置"
            else:
                blocker = ""
            return {
                "enabled": config.enabled,
                "approved": config.approved,
                "version": version,
                "available": not blocker,
                "message": blocker or "模型已配置，可发送问题",
            }

    @app.put("/api/model/config")
    def save_config(body: ModelConfig, request: Request) -> dict[str, object]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            require_admin(actor)
            _, version = config_from(db)
            if body.expected_version != version:
                raise HTTPException(409, "模型配置已变化，请重新加载")
            db.execute(
                "INSERT INTO model_configs VALUES (?,?,?,?)",
                (version + 1, body.model_dump_json(), actor["id"], int(time.time())),
            )
            audit(
                db,
                actor["id"],
                "model.configure",
                str(version + 1),
                details={
                    "enabled": body.enabled,
                    "approved": body.approved,
                    "allowed_purposes": body.allowed_purposes,
                },
            )
            return {"version": version + 1, "enabled": body.enabled}

    @app.post("/api/model/check")
    def check(request: Request) -> dict[str, object]:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
            config, version = config_from(db)
        purpose = config.allowed_purposes[0] if config.allowed_purposes else "agent"
        try:
            invoke_model(
                path, purpose, "Synthetic connection check. Reply OK. No business data.",
                external_review_text="Synthetic connection check. Reply OK. No business data."
            )
        except HTTPException:
            with connection(path) as db:
                audit(db, actor["id"], "model.check", str(version), "failed")
            raise
        with connection(path) as db:
            audit(db, actor["id"], "model.check", str(version))
        return {
            "connected": True,
            "version": version,
            "message": "连接请求成功；不代表业务效果验收",
        }
