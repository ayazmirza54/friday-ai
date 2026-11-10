# Jarvis — a voice-controlled desktop AI assistant

A desktop assistant you talk to. It understands natural language, runs real actions on your
computer through a permissioned tool layer, remembers what you tell it, and shows everything it
does in a HUD-style dashboard. Windows 11 is the primary target; Linux, WSL2 and macOS also work.

> Inspired by the fictional J.A.R.V.I.S. It uses an original persona and stock synthetic voices;
> it does not imitate any actor's voice.

![The Jarvis dashboard after a spoken system query](docs/images/dashboard.png)

**Status: Phase 1 (functional MVP) is implemented and runs end to end**, with a good part of
Phase 2 (memory, permissions, system monitoring, app launching). See [what works today](#what-works-today)
and the [roadmap](docs/ROADMAP.md).

## What works today

| Area | Implemented |
| --- | --- |
| **Voice** | Push-to-talk (hold `Space` or click the mic), end-of-speech detection, Whisper transcription (local `faster-whisper` or hosted), sentence-streamed speech (Piper, hosted, or the OS voice), barge-in (talking or `Esc` interrupts), English and Hinglish |
| **Reasoning** | Provider-agnostic agent loop with tool calling: Anthropic Claude, OpenAI, Google Gemini, local Ollama. Automatic fast/smart model routing. Streaming responses. Multi-step plans shown live. An offline "reflex" mode handles basic commands with no model at all |
| **Tools** | System stats, process list, largest files, directory listing, file/log reading, launch applications, open URLs, run commands (PowerShell, cmd, WSL, bash), web search, fetch page, remember/recall/forget, plan |
| **Security** | Static command validation, risk-based permissions, explicit approval for sensitive actions, prompt-injection fencing and turn tainting, OS credential store for keys, full audit trail, loopback-only token-authenticated API |
| **Memory** | SQLite: conversations, categorised long-term memories with full-text retrieval; inspect, edit, delete and export from the UI |
| **Interface** | Tauri + React dashboard: animated AI core, live waveform, transcript, CPU/RAM/disk/network telemetry, task execution log, integrations, approval prompts, settings |

Not built yet: wake word, screenshot understanding, GUI automation, GitHub integration,
scheduled workflows. They are scoped in the [roadmap](docs/ROADMAP.md).

## Quick start (Windows 11)

Prerequisites: [Python 3.11+](https://www.python.org/downloads/), [Node.js 20+](https://nodejs.org/),
and for the desktop shell [Rust](https://rustup.rs/) with the
[Tauri prerequisites](https://tauri.app/start/prerequisites/) (WebView2 ships with Windows 11).

```powershell
git clone https://github.com/ayazmirza54/friday-ai.git
cd friday-ai
.\scripts\dev.ps1            # first run installs everything, then opens the desktop app
```

No Rust? Run it in a browser instead: `.\scripts\dev.ps1 -Web`, then open <http://127.0.0.1:1420>.

On Linux, WSL2 or macOS use `./scripts/dev.sh` (or `./scripts/dev.sh --web`).

It starts in **offline reflex mode**, which already answers things like *"check my CPU and
memory usage"* or *"find the largest files in Downloads"*. For real conversation:

1. Open **Settings → Models** and paste an Anthropic, OpenAI or Gemini API key. It goes straight
   into Windows Credential Manager. Or run [Ollama](https://ollama.com) locally and set
   `JARVIS_OLLAMA_ENABLED=true`.
2. For local speech recognition: `.\scripts\dev.ps1 -Voice` (installs `faster-whisper` and Piper).
   Without it, speech recognition uses OpenAI if a key is set; speech output always works through
   the built-in Windows voices.

Then hold `Space` and talk.

```text
"Jarvis, check my CPU and memory usage."
"Find the largest files in Downloads."
"Open VS Code in my dashboard project."          (it remembers where projects live)
"Summarise the errors in the latest log in D:\logs."
"Open Chrome and search for the latest AI developments."
"Run my development server."                      (asks before running the command)
```

## Documentation

| Document | Contents |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System design, repository layout, agent loop, protocol, security model |
| [docs/SETUP.md](docs/SETUP.md) | Installation, configuration reference, voice engines, building the Windows installer |
| [docs/TESTING.md](docs/TESTING.md) | Test strategy, how to run the suites, what has and has not been verified |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Implementation milestones for Phases 2 to 4 |
| [.env.example](.env.example) | Every configuration variable, with defaults |

## Repository layout

```text
backend/            Python + FastAPI: reasoning, tools, memory, voice, security
  jarvis/
    agent/          agent loop and system prompt
    llm/            provider adapters (Anthropic, OpenAI-compatible, offline) and model router
    tools/          tool registry and built-in tools
    security/       command validation, permission policy, path policy, injection defences, secrets
    memory/         SQLite store
    voice/          speech-to-text and text-to-speech engines
    api/            REST + WebSocket application
  tests/            unit and integration tests
frontend/           React + TypeScript + Tailwind + Framer Motion
  src/              dashboard UI, voice capture and playback
  src-tauri/        Tauri (Rust) desktop shell
scripts/            dev and build scripts
docs/               architecture, setup, testing, roadmap
```

## Safety model in one paragraph

The model never executes anything; it proposes tool calls. Each call is schema-validated,
risk-assessed and passed through a permission policy before it runs. Read-only tools run freely.
High-risk tools (arbitrary shell commands) ask you first. Destructive commands always ask, and a
short list of catastrophic patterns is refused outright. Once a request has read a web page or a
file, every further action in that request needs your approval, so injected text cannot act on
its own. Every attempt, including declined ones, is recorded in the audit trail.
[Details](docs/ARCHITECTURE.md#security-model).

![Approval prompt for a sensitive action](docs/images/approval.png)

## License

No license has been chosen yet; add one before distributing.
