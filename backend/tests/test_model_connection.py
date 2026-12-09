# ruff: noqa: F811
import pytest
from aqp import model_connection
from aqp.paper_worker import run_once
from fastapi.testclient import TestClient
from test_accounts import client, login_admin  # noqa: F401
from test_papers import paper_setup, text_pdf, update_grants, upload_paper


def test_model_disabled_by_default(client: TestClient) -> None:
    headers = login_admin(client)
    response = client.get("/api/model/config")
    assert response.status_code == 200
    assert response.json()["enabled"] is False
    assert client.post("/api/model/check", headers=headers).status_code == 503


def test_approved_connection_and_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = login_admin(client)
    config = {
        "expected_version": 0,
        "enabled": True,
        "approved": True,
        "approval_reference": "Synthetic test approval",
        "endpoint": "http://127.0.0.1:9999/v1",
        "model": "synthetic",
        "allowed_purposes": ["agent"],
        "key_env": "AQP_MODEL_KEY_TEST",
    }
    monkeypatch.setenv("AQP_MODEL_KEY_TEST", "Synthetic-secret")
    assert (
        client.put("/api/model/config", headers=headers, json=config).status_code == 200
    )
    assert "Synthetic-secret" not in client.get("/api/model/config").text
    sent = []

    def fake(config: model_connection.ModelConfig, text: str) -> str:
        sent.append(text)
        return "OK"

    monkeypatch.setattr(model_connection, "default_runner", fake)
    assert client.post("/api/model/check", headers=headers).json()["connected"] is True
    assert sent == ["Synthetic connection check. Reply OK. No business data."]

    def failed(config: model_connection.ModelConfig, text: str) -> str:
        raise RuntimeError("Synthetic-secret")

    monkeypatch.setattr(model_connection, "default_runner", failed)
    response = client.post("/api/model/check", headers=headers)
    assert response.status_code == 502 and "Synthetic-secret" not in response.text
    assert "Synthetic-secret" not in client.get("/api/account-audit").text
    assert (
        client.put("/api/model/config", headers=headers, json=config).status_code == 409
    )
    config.update(expected_version=1, enabled=False)
    assert (
        client.put("/api/model/config", headers=headers, json=config).status_code == 200
    )
    assert client.post("/api/model/check", headers=headers).status_code == 503


def test_external_endpoint_needs_approval(client: TestClient) -> None:
    headers = login_admin(client)
    assert (
        client.put(
            "/api/model/config",
            headers=headers,
            json={"endpoint": "https://models.example.invalid/v1"},
        ).status_code
        == 422
    )


def test_external_config_cannot_send_from_ordinary_app(client, tmp_path, monkeypatch):
    headers = login_admin(client)
    monkeypatch.setenv("AQP_MODEL_KEY_BAILIAN", "Synthetic-secret")
    sent = []
    monkeypatch.setattr(
        model_connection,
        "default_runner",
        lambda config, text: sent.append(text) or "OK",
    )
    assert (
        client.put(
            "/api/model/config",
            headers=headers,
            json={
                "enabled": True,
                "approved": True,
                "external_authorized": True,
                "approval_reference": "synthetic only",
                "endpoint": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "model": "qwen3.8-max-0902",
                "key_env": "AQP_MODEL_KEY_BAILIAN",
                "allowed_purposes": ["agent", "papers"],
            },
        ).status_code
        == 200
    )
    assert client.post("/api/model/check", headers=headers).status_code == 403
    assert (
        client.post(
            "/api/agent/query",
            headers=headers,
            json={
                "question": "来源未经确认的测试文本",
            },
        ).status_code
        == 403
    )
    headers = paper_setup(client)
    paper = upload_paper(client, headers, text_pdf()).json()
    assert run_once(tmp_path / "accounts.sqlite3")
    update_grants(
        client, headers, ["view", "maintain", "analyze", "identity", "download"]
    )
    result = client.post(f"/api/papers/{paper['id']}/semantic", headers=headers)
    assert result.status_code == 200
    assert result.json()["status"] == "failed"
    assert sent == []

    database = tmp_path / "accounts.sqlite3"
    monkeypatch.setenv("AQP_BAILIAN_AGENT_DB", str(tmp_path / "different.sqlite3"))
    assert client.get("/api/model/status").json()["available"] is False
    monkeypatch.setenv("AQP_BAILIAN_AGENT_DB", str(database))
    assert client.get("/api/model/status").json()["available"] is True
    assert client.post("/api/model/check", headers=headers).status_code == 200
    assert len(sent) == 1
    result = client.post(f"/api/papers/{paper['id']}/semantic", headers=headers)
    assert result.status_code == 200
    assert result.json()["status"] == "failed"
    assert len(sent) == 2
    monkeypatch.delenv("AQP_MODEL_KEY_BAILIAN")
    assert client.get("/api/model/status").json()["message"] == "模型凭证尚未配置"


def test_business_agent_binding_restricts_other_purposes(tmp_path, monkeypatch):
    import runpy
    from pathlib import Path

    launcher = runpy.run_path(str(Path(__file__).resolve().parents[2] / "tools/bailian_credential.py"))
    database = tmp_path / "business.sqlite3"
    monkeypatch.setenv("AQP_DB", str(database))
    monkeypatch.setenv("AQP_MODEL_KEY_BAILIAN", "synthetic")
    monkeypatch.delenv("AQP_BAILIAN_AGENT_DB", raising=False)
    monkeypatch.delenv("AQP_BAILIAN_BUSINESS_AGENT_DB", raising=False)
    launcher["configure_agent"](True)
    config = model_connection.ModelConfig(
        endpoint="https://dashscope.aliyuncs.com/compatible-mode/v1",
        model="qwen-plus", external_authorized=True,
    )
    monkeypatch.setenv("AQP_BAILIAN_AGENT_DB", str(database))
    assert model_connection.model_target_allowed(database, config, "agent")
    for purpose in ("review", "papers"):
        assert not model_connection.model_target_allowed(database, config, purpose)
