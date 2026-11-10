"""Integration tests: the real app, real tools and the offline provider over HTTP/WebSocket."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from jarvis.api.app import create_app
from jarvis.llm.base import Completion, ToolCall
from jarvis.llm.router import Selection
from tests.conftest import ScriptedProvider
from tests.test_agent import make_file_command

AUTH = {"Authorization": "Bearer test-token"}
AUTH_MESSAGE = {"type": "auth", "token": "test-token"}


@pytest.fixture
def client(services) -> TestClient:
    with TestClient(create_app(services)) as test_client:
        yield test_client


def drain(ws, until: str = "final") -> list[dict]:
    events = []
    while True:
        event = ws.receive_json()
        events.append(event)
        if event["type"] in (until, "error"):
            return events


def test_health_is_public_everything_else_needs_the_token(client) -> None:
    assert client.get("/api/health").json()["status"] == "ok"
    for path in (
        "/api/status",
        "/api/audit",
        "/api/memories",
        "/api/secrets",
        "/api/export",
        "/api/system/telemetry",
        "/api/tools",
        "/api/conversations",
    ):
        assert client.get(path).status_code == 401, path
        assert client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.get(path, headers=AUTH).status_code == 200, path


def test_foreign_host_header_is_rejected(client) -> None:
    response = client.get("/api/health", headers={"Host": "attacker.example"})
    assert response.status_code == 403


def test_cors_only_allows_the_desktop_shell(client) -> None:
    allowed = client.options(
        "/api/status",
        headers={"Origin": "http://tauri.localhost", "Access-Control-Request-Method": "GET"},
    )
    assert allowed.headers["access-control-allow-origin"] == "http://tauri.localhost"
    denied = client.options(
        "/api/status",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in denied.headers


def test_status_and_telemetry(client) -> None:
    status = client.get("/api/status", headers=AUTH).json()
    assert status["provider"]["active"] == "offline"
    assert status["voice"]["tts"] == "browser"
    assert status["tool_count"] >= 10
    telemetry = client.get("/api/system/telemetry", headers=AUTH).json()
    assert 0 <= telemetry["memory"]["percent"] <= 100
    assert telemetry["cpu"]["cores"] >= 1 and "down_bps" in telemetry["network"]


def test_memory_crud_and_export(client) -> None:
    created = client.post(
        "/api/memories", headers=AUTH, json={"content": "Prefers Celsius", "category": "preference"}
    )
    assert created.status_code == 201
    memory_id = created.json()["id"]
    edited = client.patch(
        f"/api/memories/{memory_id}", headers=AUTH, json={"content": "Prefers Fahrenheit"}
    )
    assert edited.json()["content"] == "Prefers Fahrenheit"
    assert (
        client.post(
            "/api/memories", headers=AUTH, json={"content": "x", "category": "nonsense"}
        ).status_code
        == 400
    )
    listing = client.get("/api/memories", headers=AUTH).json()
    assert [m["id"] for m in listing["memories"]] == [memory_id]
    export = client.get("/api/export", headers=AUTH)
    assert "attachment" in export.headers["content-disposition"]
    assert export.json()["memories"][0]["content"] == "Prefers Fahrenheit"
    assert client.delete(f"/api/memories/{memory_id}", headers=AUTH).status_code == 204
    assert client.delete(f"/api/memories/{memory_id}", headers=AUTH).status_code == 404


def test_secrets_are_write_only(client, keyring) -> None:
    response = client.put("/api/secrets/openai", headers=AUTH, json={"value": "sk-secret-123"})
    assert response.json()["openai"] == {
        "configured": True,
        "source": "credential_store",
        "env": "OPENAI_API_KEY",
    }
    assert "sk-secret-123" not in client.get("/api/secrets", headers=AUTH).text
    assert "sk-secret-123" not in client.get("/api/status", headers=AUTH).text
    assert client.get("/api/status", headers=AUTH).json()["provider"]["active"] == "openai"
    assert client.put("/api/secrets/aws", headers=AUTH, json={"value": "x"}).status_code == 404
    client.delete("/api/secrets/openai", headers=AUTH)
    assert client.get("/api/status", headers=AUTH).json()["provider"]["active"] == "offline"


def test_permissions_and_settings(client) -> None:
    tools = {t["name"]: t for t in client.get("/api/tools", headers=AUTH).json()}
    assert tools["run_command"]["risk"] == "high" and tools["system_stats"]["risk"] == "safe"
    assert (
        client.put(
            "/api/tools/run_command/permission", headers=AUTH, json={"mode": "deny"}
        ).status_code
        == 200
    )
    assert (
        client.put(
            "/api/tools/run_command/permission", headers=AUTH, json={"mode": "yolo"}
        ).status_code
        == 400
    )
    assert (
        client.put("/api/tools/nope/permission", headers=AUTH, json={"mode": "deny"}).status_code
        == 404
    )
    patched = client.patch(
        "/api/settings",
        headers=AUTH,
        json={"provider": "offline", "privacy": {"microphone": False}},
    ).json()
    assert patched["provider"]["preferred"] == "offline"
    assert patched["privacy"]["microphone"] is False
    assert (
        client.patch(
            "/api/settings", headers=AUTH, json={"privacy": {"telepathy": True}}
        ).status_code
        == 400
    )


def test_voice_endpoints_degrade_cleanly(client) -> None:
    # No engine installed in the test environment: clear 503s, never a crash.
    assert client.post("/api/voice/speak", headers=AUTH, json={"text": "hello"}).status_code == 503
    wav = b"RIFF" + b"\x00" * 64
    assert client.post("/api/voice/transcribe", headers=AUTH, content=wav).status_code == 503
    assert client.post("/api/voice/transcribe", headers=AUTH, content=b"").status_code == 400
    client.patch("/api/settings", headers=AUTH, json={"privacy": {"microphone": False}})
    assert client.post("/api/voice/transcribe", headers=AUTH, content=wav).status_code == 403


def test_websocket_requires_token_and_known_origin(client) -> None:
    for hello in ({"type": "auth", "token": "wrong"}, {"type": "user_message", "text": "hi"}):
        with client.websocket_connect("/ws") as ws:
            ws.send_json(hello)
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={"Origin": "https://evil.example"}):
            pass


def test_token_is_never_accepted_in_the_url(client) -> None:
    with client.websocket_connect("/ws?token=test-token") as ws:
        ws.send_json({"type": "user_message", "text": "hi"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_websocket_turn_with_real_tool(client) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.send_json(AUTH_MESSAGE)
        assert ws.receive_json()["type"] == "ready"
        ws.send_json({"type": "user_message", "text": "Jarvis, check my CPU and memory usage"})
        events = drain(ws)
    kinds = [e["type"] for e in events]
    assert kinds[0] == "turn_start" and "tool_start" in kinds and "tool_end" in kinds
    final = events[-1]
    assert final["text"].startswith("CPU is at")
    cid = final["conversation_id"]
    history = client.get(f"/api/conversations/{cid}/messages", headers=AUTH).json()
    assert [m["role"] for m in history] == ["user", "assistant"]
    audit = client.get("/api/audit", headers=AUTH).json()
    assert audit[0]["tool"] == "system_stats" and audit[0]["outcome"] == "ok"


def test_websocket_approval_round_trip(client, services, tmp_path) -> None:
    marker = tmp_path / "approved.txt"
    provider = ScriptedProvider(
        [
            Completion(
                tool_calls=[ToolCall("c1", "run_command", {"command": make_file_command(marker)})],
                stop_reason="tool_use",
            ),
            Completion(text="Done."),
        ]
    )
    services.router.select = lambda text: Selection(provider, "m", "fast")
    with client.websocket_connect("/ws") as ws:
        ws.send_json(AUTH_MESSAGE)
        ws.receive_json()
        ws.send_json({"type": "user_message", "text": "create the marker"})
        request = drain(ws, until="approval_request")[-1]
        assert request["destructive"] is False and request["risk"] == "high"
        assert not marker.exists()  # nothing ran before the user answered
        ws.send_json({"type": "approval_response", "id": request["id"], "approved": True})
        assert drain(ws)[-1]["text"] == "Done."
    assert marker.exists()


def test_websocket_cancel_interrupts_a_pending_turn(client, services) -> None:
    provider = ScriptedProvider(
        [
            Completion(
                tool_calls=[ToolCall("c1", "run_command", {"command": "make deploy"})],
                stop_reason="tool_use",
            ),
        ]
    )
    services.router.select = lambda text: Selection(provider, "m", "fast")
    with client.websocket_connect("/ws") as ws:
        ws.send_json(AUTH_MESSAGE)
        ws.receive_json()
        ws.send_json({"type": "user_message", "text": "deploy"})
        drain(ws, until="approval_request")
        ws.send_json({"type": "cancel"})
        assert "cancelled" in [e["type"] for e in drain(ws, until="cancelled")]
    assert services.store.list_audit()[0]["outcome"] == "cancelled"
