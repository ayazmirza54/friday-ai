# Setup, configuration and building

## Requirements

| Component | Version | Needed for |
| --- | --- | --- |
| Python | 3.11 or newer | Backend |
| Node.js | 20 or newer | Frontend |
| Rust (stable) + [Tauri prerequisites](https://tauri.app/start/prerequisites/) | Rust 1.77+ | Desktop shell only |
| WebView2 | Preinstalled on Windows 11 | Desktop shell |
| Microsoft C++ Build Tools | "Desktop development with C++" | Compiling the shell on Windows |

Optional: [Ollama](https://ollama.com) for local models, WSL2 for Linux commands, an NVIDIA GPU
for faster local Whisper.

## Install and run (development)

### Windows 11

```powershell
.\scripts\dev.ps1            # desktop app
.\scripts\dev.ps1 -Web       # browser UI at http://127.0.0.1:1420, no Rust required
.\scripts\dev.ps1 -Voice     # additionally installs local speech engines
```

If PowerShell refuses to run the script: `powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1`.

### Manual steps (any OS)

```bash
# backend
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows   (source .venv/bin/activate elsewhere)
pip install -e ".[dev]"
python -m jarvis                  # serves http://127.0.0.1:8765

# frontend, in a second terminal
cd frontend
npm install
npm run tauri dev                 # desktop app; starts the backend itself if it is not running
npm run dev                       # or: browser UI only
```

In browser mode the Vite dev server reads the API token from the data directory and injects it,
so start the backend with the same `JARVIS_DATA_DIR` (the default is fine).

### WSL2

Two ways to use it:

- Run Jarvis on Windows and let it run Linux commands through the `wsl` shell option of
  `run_command` ("run `ls -la` in WSL"). Nothing to configure beyond having WSL installed.
- Run the backend inside WSL with `./scripts/dev.sh --web` for development.

## Configuration

Settings come from environment variables or a `.env` file in the repository root. Copy
[`.env.example`](../.env.example); every variable is documented there. The important ones:

| Variable | Default | Purpose |
| --- | --- | --- |
| `JARVIS_PROVIDER` | `auto` | `auto`, `anthropic`, `openai`, `gemini`, `ollama`, `offline`. Also switchable in Settings |
| `JARVIS_<PROVIDER>_FAST_MODEL` / `_SMART_MODEL` | see `.env.example` | Models for quick commands and for analysis |
| `JARVIS_OLLAMA_ENABLED` | `false` | Offer Ollama in automatic selection |
| `JARVIS_STT_ENGINE` | `auto` | `faster_whisper`, `openai`, `none` |
| `JARVIS_WHISPER_MODEL` | `small` | Whisper size; `small` or `medium` is recommended for Hinglish |
| `JARVIS_TTS_ENGINE` | `auto` | `piper`, `openai`, `browser` |
| `JARVIS_PIPER_MODEL` | unset | Path to a Piper `.onnx` voice |
| `JARVIS_ALLOWED_ROOTS` | `[]` | Extra folders the file tools may read (JSON list) |
| `JARVIS_ASSISTANT_NAME`, `JARVIS_USER_TITLE` | `Jarvis`, `sir` | Persona |
| `JARVIS_DATA_DIR` | `%LOCALAPPDATA%\Jarvis` | Database, log, API token |

### API keys

Preferred: **Settings → Models** in the app. Keys are written to the OS credential store
(Windows Credential Manager under the service name `jarvis-assistant`) and never shown again.

For development, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` and `GEMINI_API_KEY` in the environment or
`.env` also work and take precedence. Never commit `.env`; it is git-ignored.

### Models

Default model IDs are in `.env.example`. The Anthropic defaults are current as of this writing;
the OpenAI and Gemini defaults are reasonable guesses that you should confirm against your
account, since provider line-ups change. Any model that supports tool calling works. For Ollama
choose a tool-capable model (for example `llama3.2` or `qwen2.5`) and `ollama pull` it first.

The Anthropic adapter sends an `effort` level per tier (`JARVIS_ANTHROPIC_FAST_EFFORT`,
`_SMART_EFFORT`). If you point it at an older Claude model that does not accept `effort`, the
API will reject the request; use a current model.

### Voice engines

| Engine | Install | Notes |
| --- | --- | --- |
| Whisper, local (`faster_whisper`) | `pip install -e "backend[voice]"` | Downloads the model on first use (about 500 MB for `small`). Offline afterwards. Set `JARVIS_WHISPER_COMPUTE_TYPE=float16` on a CUDA GPU |
| Hosted transcription (`openai`) | OpenAI key | Used automatically when the local engine is absent |
| Piper, local | `pip install -e "backend[voice]"` plus a voice from the [Piper voice list](https://github.com/rhasspy/piper/blob/master/VOICES.md); set `JARVIS_PIPER_MODEL` | Offline neural voice |
| Hosted speech (`openai`) | OpenAI key | |
| System voice (`browser`) | nothing | Always available. On Windows 11 install a "Natural" voice under Settings → Time & language → Speech for the best result |

Hinglish: leave `JARVIS_STT_LANGUAGE` empty so Whisper auto-detects, and keep the default
`JARVIS_STT_PROMPT`, which biases it toward Roman-script Hinglish.

## Building the Windows installer

```powershell
.\scripts\dev.ps1      # once, to create the environment
.\scripts\build.ps1
```

`build.ps1` does two things:

1. Bundles the backend with PyInstaller into `frontend\src-tauri\binaries\jarvis-backend\`
   (a folder build, so the app can stop the backend process cleanly).
2. Runs `tauri build` with `src-tauri/tauri.bundle.conf.json`, which ships that folder as an app
   resource. On launch the shell starts `backend\jarvis-backend.exe` and stops it on exit.

Installers land in `frontend\src-tauri\target\release\bundle\nsis\` and `...\msi\`.

Notes:

- The bundled backend contains no speech models. Local Whisper adds roughly 200 MB of libraries
  plus the model; to ship it, install the `voice` extra before running `build.ps1`.
- The installer is unsigned. Windows SmartScreen will warn until you sign it
  ([Tauri signing guide](https://tauri.app/distribute/sign/windows/)).
- To change the port, update `JARVIS_PORT`, `BACKEND_PORT` in `src-tauri/src/lib.rs` and the CSP
  in `src-tauri/tauri.conf.json` together.

## Where things live at runtime

| Path | Contents |
| --- | --- |
| `%LOCALAPPDATA%\Jarvis\jarvis.db` | Conversations, memories, audit, settings |
| `%LOCALAPPDATA%\Jarvis\jarvis.log` | Rotating log (no secrets, no audio) |
| `%LOCALAPPDATA%\Jarvis\api_token` | Local API token |
| Windows Credential Manager → `jarvis-assistant` | Provider API keys |

To reset everything, quit the app and delete the `Jarvis` folder.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| "Core offline" in the top bar | The backend is not running or the port is taken. Run `python -m jarvis` in `backend` and read the output |
| 401 errors in browser mode | The dev server and backend use different data directories or tokens. Restart both with the same `JARVIS_DATA_DIR` |
| "No speech recognition engine is available" | Install the `voice` extra or add an OpenAI key |
| Microphone does nothing | Allow microphone access for desktop apps in Windows privacy settings, and check Settings → Privacy in the app |
| No microphone prompt in the desktop app on Linux | WebKitGTK does not enable media capture for Tauri apps by default. Use `./scripts/dev.sh --web` in Chromium for voice on Linux; Windows (WebView2) is unaffected |
| "The OS credential store is unavailable" | Typical on headless Linux. Use environment variables instead |
| An application will not open by name | Tell Jarvis its executable name once ("remember that my editor is `cursor`"), or add it to `_ALIASES` in `backend/jarvis/tools/apps.py` |
