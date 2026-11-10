# Roadmap

Phase 1 is complete. Each item below names where it plugs into the existing architecture, so
later phases extend the system rather than rework it.

## Phase 1 — Functional MVP (done)

Desktop app, push-to-talk voice, speech recognition and synthesis, multi-provider LLM
integration with tool calling, system commands, animated interface. Delivered early from later
phases: conversation memory, tool permission controls, system monitoring, application launching,
task execution history, audit trail.

## Phase 2 — Desktop intelligence

| Feature | Plan |
| --- | --- |
| **Wake word ("Hey Jarvis")** | A `voice/wakeword.py` service running openWakeWord on a low-rate microphone stream in the backend, emitting a `wake` event on the socket that triggers the existing hands-free capture. Gated by the microphone privacy switch, with a visible "listening for wake word" indicator |
| **Screenshot understanding** | A `take_screenshot` tool (`mss`) returning an image; extend the neutral message format with image content and map it in both adapters. Gated by the existing `screen_capture` privacy switch (already in settings, off by default) and treated as untrusted content |
| **GUI automation** | `click`, `type_text`, `press_keys` tools on Windows UI Automation (`pywinauto`), falling back to PyAutoGUI. High risk: each action asks, with the screenshot shown in the approval dialog |
| **Semantic memory** | Optional embeddings column on `memories` with `sqlite-vec`; hybrid BM25 + vector retrieval behind the existing `search_memories` interface. Local embedding model via Ollama so it stays offline |
| **Document RAG** | Index user-chosen folders into the same store; a `search_documents` tool returning fenced, cited chunks |
| **Streaming transcription** | Stream microphone audio over the socket and show partial transcripts while speaking; evaluate NVIDIA Parakeet as an engine behind the `SpeechToText` interface |
| **Full-duplex barge-in** | Keep the microphone open during speech with echo cancellation so speaking interrupts without a key press |

## Phase 3 — Agentic capabilities

| Feature | Plan |
| --- | --- |
| **GitHub integration** | Tools over the GitHub REST API (list workflow runs, fetch failed job logs, read files, create branch, open pull request), token in the credential store. Read tools are `moderate`; anything that writes is `high` and asks. This enables "find the failing CI run, analyse it, propose a fix on a branch", with the push step behind approval |
| **Workflow engine** | Promote `set_plan` from display to execution state: persisted task records with per-step status, resumable after restart, with a task history view. Steps declare the tools and permissions they need so the user can approve a plan up front |
| **Browser automation** | Playwright-driven tools (navigate, read, click, fill) in an isolated profile. All page content is untrusted, so taint rules apply automatically |
| **Terminal sessions** | Long-running processes ("run my dev server") as managed background jobs with streamed output in the task panel and a stop control |
| **Error recovery** | Retry with backoff on retryable provider errors (`LLMError.retryable` is already populated) and automatic fallback to the next configured provider |
| **Scoped approvals** | "Allow for this session" and per-project allow rules for specific command prefixes |

## Phase 4 — Advanced assistant

| Feature | Plan |
| --- | --- |
| **Proactive assistance** | A background monitor over telemetry and task state that raises suggestions (disk nearly full, a build finished, a recurring task is due) as non-interrupting cards; never acts without being asked |
| **Scheduled workflows** | Cron-style triggers stored in SQLite that start a saved workflow; runs use a restricted permission profile with no interactive approval, so they can only use tools pre-approved for that schedule |
| **Plugin architecture** | Discover third-party tool packages through Python entry points calling the existing `register(registry)` contract; support MCP servers as tool sources. Plugins declare risk levels and appear in the permission UI like built-ins |
| **Fully offline mode** | One switch that pins Ollama + local Whisper + Piper and blocks all outbound requests |
| **Multi-device** | An authenticated, encrypted remote channel (paired devices, TLS) so a phone can talk to the desktop instance. This replaces the loopback-only assumption and needs its own threat model first |
| **Context awareness** | Active-window and project detection feeding the context block, so "open the logs" or "run the tests" resolve against what the user is working on |

## Engineering backlog

- Code-sign the Windows installer and add auto-update.
- System tray icon, global push-to-talk hotkey, start with Windows.
- Token and cost accounting per turn in the UI (usage is already returned by adapters).
- Conversation browser in the UI (the API exists).
- End-to-end Playwright tests for the UI in CI.
- Evaluation set for model routing and for prompt-injection resistance with live models.
