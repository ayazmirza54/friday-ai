"""FastAPI application: REST endpoints and the conversation WebSocket.

The server binds to loopback only, and every route except ``/api/health``
requires the local API token. Together with the Host/Origin checks this stops
other web pages (CSRF, DNS rebinding) from driving an API that can run
commands.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import platform
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.websockets import WebSocketDisconnect

from jarvis import __version__
from jarvis.agent.orchestrator import Agent
from jarvis.config import Settings
from jarvis.llm.router import PROVIDERS, ModelRouter
from jarvis.memory.store import MEMORY_CATEGORIES, Store
from jarvis.security.policy import MODES, ApprovalBroker, PermissionPolicy
from jarvis.security.secrets import KNOWN_SECRETS, SecretStore, SecretStoreError
from jarvis.tools.builtin import build_registry
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.system import TelemetrySampler
from jarvis.voice.stt import SpeechToText, VoiceUnavailable
from jarvis.voice.tts import TextToSpeech

log = logging.getLogger(__name__)

ALLOWED_ORIGINS = [
    "http://localhost:1420",
    "http://127.0.0.1:1420",
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
]
_MAX_AUDIO_BYTES = 25 * 1024 * 1024
_AUTH_TIMEOUT_SECONDS = 5
_PRIVACY_DEFAULTS = {"microphone": True, "speech_output": True, "screen_capture": False}


@dataclass
class Services:
    settings: Settings
    token: str
    store: Store
    secrets: SecretStore
    registry: ToolRegistry
    policy: PermissionPolicy
    router: ModelRouter
    agent: Agent
    sampler: TelemetrySampler
    stt: SpeechToText
    tts: TextToSpeech

    def privacy(self) -> dict[str, bool]:
        return {**_PRIVACY_DEFAULTS, **self.store.get_setting("privacy", {})}


def build_services(
    settings: Settings | None = None, *, secrets: SecretStore | None = None
) -> Services:
    settings = settings or Settings()
    settings.ensure_data_dir()
    store = Store(settings.db_path)
    secrets = secrets or SecretStore()
    sampler = TelemetrySampler()
    registry = build_registry(sampler)
    policy = PermissionPolicy(store)
    router = ModelRouter(settings, secrets, store)
    return Services(
        settings=settings,
        token=settings.resolve_api_token(),
        store=store,
        secrets=secrets,
        registry=registry,
        policy=policy,
        router=router,
        agent=Agent(settings, store, registry, policy, router),
        sampler=sampler,
        stt=SpeechToText(settings, secrets),
        tts=TextToSpeech(settings, secrets),
    )


class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    category: str = "fact"


class MemoryPatch(BaseModel):
    content: str | None = Field(default=None, max_length=2000)
    category: str | None = None


class SecretIn(BaseModel):
    value: str = Field(min_length=1, max_length=500)


class ModeIn(BaseModel):
    mode: str


class SettingsPatch(BaseModel):
    provider: str | None = None
    privacy: dict[str, bool] | None = None


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


def _host_is_local(host: str | None) -> bool:
    name = (host or "").rsplit(":", 1)[0].strip("[]").lower()
    return name in ("127.0.0.1", "localhost", "::1", "testserver")


def create_app(services: Services | None = None) -> FastAPI:
    svc = services or build_services()
    app = FastAPI(title="Jarvis", version=__version__, docs_url=None, redoc_url=None)
    app.state.services = svc
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def reject_foreign_hosts(request: Request, call_next):
        # DNS-rebinding defence: a hostile page resolves its own name to 127.0.0.1.
        if not _host_is_local(request.headers.get("host")):
            return JSONResponse({"detail": "Forbidden host"}, status_code=403)
        return await call_next(request)

    def authorize(request: Request) -> None:
        header = request.headers.get("authorization", "")
        supplied = header[7:] if header.lower().startswith("bearer ") else ""
        if not hmac.compare_digest(supplied.encode(), svc.token.encode()):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing API token")

    auth = [Depends(authorize)]

    # --- status -----------------------------------------------------------
    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "name": svc.settings.assistant_name, "version": __version__}

    @app.get("/api/status", dependencies=auth)
    async def get_status() -> dict[str, Any]:
        active = svc.router.active()
        available = svc.router.availability()
        return {
            "assistant_name": svc.settings.assistant_name,
            "version": __version__,
            "platform": f"{platform.system()} {platform.release()}",
            "provider": {
                "preferred": svc.router.preferred(),
                "active": active,
                "models": svc.router.models(active),
            },
            "providers": [
                {"name": name, "available": available[name], "models": svc.router.models(name)}
                for name in PROVIDERS
            ],
            "voice": {"stt": svc.stt.engine(), "tts": svc.tts.engine()},
            "privacy": svc.privacy(),
            "tool_count": len(svc.registry),
            "memory_count": len(svc.store.list_memories()),
        }

    @app.get("/api/system/telemetry", dependencies=auth)
    async def telemetry() -> dict[str, Any]:
        return svc.sampler.sample()

    # --- settings and secrets ----------------------------------------------
    @app.patch("/api/settings", dependencies=auth)
    async def patch_settings(patch: SettingsPatch) -> dict[str, Any]:
        if patch.provider is not None:
            try:
                svc.router.set_preferred(patch.provider)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        if patch.privacy is not None:
            unknown = set(patch.privacy) - set(_PRIVACY_DEFAULTS)
            if unknown:
                raise HTTPException(400, f"Unknown privacy setting: {sorted(unknown)}")
            svc.store.set_setting("privacy", {**svc.privacy(), **patch.privacy})
        return await get_status()

    @app.get("/api/secrets", dependencies=auth)
    async def list_secrets() -> dict[str, Any]:
        return svc.secrets.status()  # names and sources only, never values

    @app.put("/api/secrets/{name}", dependencies=auth)
    async def put_secret(name: str, body: SecretIn) -> dict[str, Any]:
        if name not in KNOWN_SECRETS:
            raise HTTPException(404, "Unknown secret")
        try:
            svc.secrets.set(name, body.value)
        except SecretStoreError as exc:
            raise HTTPException(503, str(exc)) from exc
        return svc.secrets.status()

    @app.delete("/api/secrets/{name}", dependencies=auth)
    async def delete_secret(name: str) -> dict[str, Any]:
        if name not in KNOWN_SECRETS:
            raise HTTPException(404, "Unknown secret")
        svc.secrets.delete(name)
        return svc.secrets.status()

    # --- tools, permissions, audit ------------------------------------------
    @app.get("/api/tools", dependencies=auth)
    async def list_tools() -> list[dict[str, Any]]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "category": t.category,
                "risk": t.risk.label,
                "mode": svc.policy.mode_for(t.name),
            }
            for t in svc.registry.all()
        ]

    @app.put("/api/tools/{name}/permission", dependencies=auth)
    async def set_permission(name: str, body: ModeIn) -> dict[str, str]:
        if svc.registry.get(name) is None:
            raise HTTPException(404, "Unknown tool")
        if body.mode not in MODES:
            raise HTTPException(400, f"Mode must be one of {MODES}")
        svc.policy.set_mode(name, body.mode)
        return {"name": name, "mode": body.mode}

    @app.get("/api/audit", dependencies=auth)
    async def audit(limit: int = 100) -> list[dict[str, Any]]:
        return svc.store.list_audit(max(1, min(limit, 500)))

    # --- memory -------------------------------------------------------------
    @app.get("/api/memories", dependencies=auth)
    async def list_memories() -> dict[str, Any]:
        return {"categories": MEMORY_CATEGORIES, "memories": svc.store.list_memories()}

    @app.post("/api/memories", dependencies=auth, status_code=201)
    async def add_memory(body: MemoryIn) -> dict[str, Any]:
        try:
            return svc.store.add_memory(body.content, body.category)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.patch("/api/memories/{memory_id}", dependencies=auth)
    async def edit_memory(memory_id: int, body: MemoryPatch) -> dict[str, Any]:
        try:
            updated = svc.store.update_memory(memory_id, body.content, body.category)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if updated is None:
            raise HTTPException(404, "No such memory")
        return updated

    @app.delete("/api/memories/{memory_id}", dependencies=auth, status_code=204)
    async def delete_memory(memory_id: int) -> Response:
        if not svc.store.delete_memory(memory_id):
            raise HTTPException(404, "No such memory")
        return Response(status_code=204)

    @app.delete("/api/memories", dependencies=auth)
    async def clear_memories() -> dict[str, int]:
        return {"deleted": svc.store.clear_memories()}

    @app.get("/api/export", dependencies=auth)
    async def export() -> JSONResponse:
        return JSONResponse(
            svc.store.export_all(),
            headers={"Content-Disposition": 'attachment; filename="jarvis-export.json"'},
        )

    # --- conversations ------------------------------------------------------
    @app.get("/api/conversations", dependencies=auth)
    async def conversations() -> list[dict[str, Any]]:
        return svc.store.list_conversations()

    @app.get("/api/conversations/{cid}/messages", dependencies=auth)
    async def conversation_messages(cid: str) -> list[dict[str, Any]]:
        if not svc.store.conversation_exists(cid):
            raise HTTPException(404, "No such conversation")
        return svc.store.get_messages(cid)

    @app.delete("/api/conversations/{cid}", dependencies=auth, status_code=204)
    async def delete_conversation(cid: str) -> Response:
        if not svc.store.delete_conversation(cid):
            raise HTTPException(404, "No such conversation")
        return Response(status_code=204)

    # --- voice --------------------------------------------------------------
    @app.post("/api/voice/transcribe", dependencies=auth)
    async def transcribe(request: Request, language: str | None = None) -> dict[str, str]:
        if not svc.privacy()["microphone"]:
            raise HTTPException(403, "The microphone is turned off in privacy settings.")
        audio = await request.body()
        if not audio:
            raise HTTPException(400, "No audio received")
        if len(audio) > _MAX_AUDIO_BYTES:
            raise HTTPException(413, "Audio clip is too large")
        try:
            return await svc.stt.transcribe(audio, language)
        except VoiceUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc

    @app.post("/api/voice/speak", dependencies=auth)
    async def speak(body: SpeakIn) -> Response:
        try:
            audio = await svc.tts.synthesize(body.text)
        except VoiceUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
        return Response(audio, media_type="audio/wav")

    # --- conversation socket --------------------------------------------------
    @app.websocket("/ws")
    async def conversation_socket(ws: WebSocket) -> None:
        origin = ws.headers.get("origin")
        if not _host_is_local(ws.headers.get("host")) or (
            origin is not None and origin not in ALLOWED_ORIGINS
        ):
            await ws.close(code=status.WS_1008_POLICY_VIOLATION)
            return
        await ws.accept()
        # The token arrives in the first message, never in the URL, so it cannot
        # end up in access logs or process listings.
        try:
            hello = await asyncio.wait_for(ws.receive_json(), timeout=_AUTH_TIMEOUT_SECONDS)
            supplied = str(hello.get("token", "")) if hello.get("type") == "auth" else ""
        except (TimeoutError, WebSocketDisconnect, ValueError, AttributeError):
            supplied = ""
        if not supplied or not hmac.compare_digest(supplied.encode(), svc.token.encode()):
            with suppress(RuntimeError):
                await ws.close(code=status.WS_1008_POLICY_VIOLATION)
            return
        await ConversationSession(ws, svc).run()

    return app


class ConversationSession:
    """One connected client: at most one agent turn runs at a time."""

    def __init__(self, ws: WebSocket, svc: Services):
        self._ws = ws
        self._svc = svc
        self._approvals = ApprovalBroker(svc.settings.approval_timeout_seconds)
        self._turn: asyncio.Task[Any] | None = None
        self._send_lock = asyncio.Lock()

    async def _emit(self, event: dict[str, Any]) -> None:
        async with self._send_lock:
            with suppress(RuntimeError, WebSocketDisconnect):
                await self._ws.send_json(event)

    async def _cancel_turn(self) -> None:
        # Cancel the task before touching its approval futures: resolving a
        # future first would let the turn read it as an answer and carry on.
        if self._turn and not self._turn.done():
            self._turn.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self._turn
            await self._emit({"type": "cancelled"})
            await self._emit({"type": "state", "state": "idle"})
        self._approvals.cancel_all()
        self._turn = None

    async def _run_turn(self, conversation_id: str, text: str) -> None:
        try:
            await self._svc.agent.run_turn(conversation_id, text, self._emit, self._approvals)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Turn failed")
            await self._emit(
                {"type": "error", "message": "Something went wrong while handling that request."}
            )
            await self._emit({"type": "state", "state": "idle"})

    async def run(self) -> None:
        store = self._svc.store
        await self._emit({"type": "ready", "assistant_name": self._svc.settings.assistant_name})
        try:
            while True:
                message = await self._ws.receive_json()
                kind = message.get("type")
                if kind == "user_message":
                    text = str(message.get("text", "")).strip()[:8000]
                    if not text:
                        continue
                    await self._cancel_turn()  # a new request interrupts the current one
                    cid = message.get("conversation_id")
                    if not cid or not store.conversation_exists(cid):
                        cid = store.create_conversation()
                    self._turn = asyncio.create_task(self._run_turn(cid, text))
                elif kind == "approval_response":
                    self._approvals.resolve(
                        str(message.get("id", "")), bool(message.get("approved"))
                    )
                elif kind == "cancel":
                    await self._cancel_turn()
                elif kind == "ping":
                    await self._emit({"type": "pong"})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            await self._cancel_turn()
