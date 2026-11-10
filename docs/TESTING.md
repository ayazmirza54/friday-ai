# Testing

## Running the suites

```bash
# backend: unit + integration (about 3 seconds, no network, no API keys)
cd backend
pip install -e ".[dev]"
pytest
ruff check jarvis tests && ruff format --check jarvis tests

# frontend: unit tests, type check, production build
cd frontend
npm test
npm run build          # runs tsc --noEmit first

# desktop shell
cd frontend/src-tauri
cargo check
```

CI (`.github/workflows/ci.yml`) runs the backend suite on Windows and Ubuntu across Python 3.11
and 3.13, the frontend suite, and a `cargo check` of the shell on Windows.

## Strategy

The parts that can hurt the user are tested hardest, and tests never need a model or a network.

| Layer | What is tested | How |
| --- | --- | --- |
| **Command validator** (`test_security.py`) | Catastrophic commands are blocked, destructive ones always ask, only a narrow read-only set runs unprompted, chaining/substitution/script-block tricks are not treated as safe | Parametrised tables of real commands for bash, cmd and PowerShell |
| **Permission policy** | Defaults per risk level; taint escalation; user overrides cannot bypass destructive or blocked | Direct unit tests |
| **Injection defences** | Fence cannot be closed by content, suspicious text is flagged, content is truncated | Unit tests with hostile strings |
| **Path policy and secrets** | Reads outside allowed roots and of credential files are refused; keys round-trip through an injected keyring and are never returned by the API | Unit + API tests |
| **Agent loop** (`test_agent.py`) | Streaming, tool round-trips, approval granted/declined/timed out, blocked commands never reach the user, taint forces approval after reading a file, invalid arguments and unknown tools are reported back to the model, tool exceptions are contained, step limit, memory retrieval and history | A scripted provider replays model turns; the tools that run are the real ones |
| **Provider adapters** (`test_llm.py`) | Request shape, SSE parsing, split tool-call arguments, malformed JSON, HTTP error mapping, parallel tool results, native-turn replay, refusal handling, model routing | `httpx.MockTransport` for OpenAI-compatible endpoints; a fake SDK client for Anthropic |
| **Tools** (`test_tools.py`) | Real psutil readings, file scanning, tail reads, shell exit codes/timeouts, secrets stripped from child processes, SSRF refusals, HTML extraction, search parsing, memory tools, SQLite store | Real execution in temporary directories |
| **API** (`test_api.py`) | Token required everywhere, foreign `Host` rejected, CORS limited to the app, WebSocket auth and origin checks, a full turn over the socket with a real tool, approval round-trip, cancellation, memory CRUD and export, voice endpoints degrade cleanly | FastAPI `TestClient` against the real app |
| **Frontend logic** (`lib.test.ts`) | Sentence splitting for streamed speech (including Hindi punctuation), markdown stripping, WAV encoding, end-of-speech detection, phase derivation, formatters | Vitest, pure functions |

### What needs a person or real hardware

Automated tests cannot cover these; check them by hand after changes in the area:

- Microphone capture and speech output on real devices.
- Transcription quality, especially Hinglish, with your chosen Whisper model.
- Each live provider with a real key (the adapters are tested against recorded shapes).
- Application launching for the apps installed on your machine.
- The Windows installer produced by `scripts/build.ps1`.

## Verification status of this release

Verified by running it (on Linux, during development):

- Backend test suite, lint and format checks pass.
- Frontend type check, unit tests and production build pass.
- The real backend served the real UI in Chromium: typed commands ran real tools in offline
  mode, the approval dialog blocked and then denied an action, and the microphone pipeline
  (capture → end of speech → WAV → `/api/voice/transcribe`) reached the server.
- The Tauri shell compiled and the built desktop binary was launched under a virtual display: it
  started the backend, handed over the token, connected under the production CSP, ran a turn, and
  the backend shut itself down when the shell was force-killed.
- The backend bundled with PyInstaller and the bundled executable served requests.

Not verified here, because the build environment had no Windows machine, API keys, audio
hardware or access to model downloads:

- Anything on Windows itself: PowerShell/cmd/WSL execution, `os.startfile` launching, Credential
  Manager, WebView2, the installer. The code paths are written for Windows and unit-tested where
  they are pure, but they have not been run there. The CI matrix includes Windows to catch this.
- Live calls to Anthropic, OpenAI, Gemini or Ollama.
- Local Whisper and Piper (the engines load lazily and fall back cleanly when absent).
