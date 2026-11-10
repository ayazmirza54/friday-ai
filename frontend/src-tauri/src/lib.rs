//! Desktop shell for Jarvis.
//!
//! The shell does three things:
//!  1. owns the local API token and hands it to the UI (never to the network),
//!  2. starts the Python backend if it is not already running,
//!  3. stops the backend it started when the app exits.

use std::fs;
use std::io;
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

use tauri::{Manager, RunEvent};

const BACKEND_HOST: &str = "127.0.0.1";
const BACKEND_PORT: u16 = 8765;

#[derive(serde::Serialize)]
struct BackendConfig {
    base_url: String,
    token: String,
}

/// The backend process, if this shell started it.
struct Backend(Mutex<Option<Child>>);

/// Same rule as `backend/jarvis/config.py::default_data_dir`.
fn data_dir() -> PathBuf {
    if let Ok(dir) = std::env::var("JARVIS_DATA_DIR") {
        return PathBuf::from(dir);
    }
    let home = PathBuf::from(
        std::env::var("USERPROFILE")
            .or_else(|_| std::env::var("HOME"))
            .unwrap_or_else(|_| ".".into()),
    );
    if cfg!(target_os = "windows") {
        std::env::var("LOCALAPPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|_| home.join("AppData").join("Local"))
            .join("Jarvis")
    } else if cfg!(target_os = "macos") {
        home.join("Library")
            .join("Application Support")
            .join("Jarvis")
    } else {
        std::env::var("XDG_DATA_HOME")
            .map(PathBuf::from)
            .unwrap_or_else(|_| home.join(".local").join("share"))
            .join("jarvis")
    }
}

/// Read the shared API token, creating it on first run.
fn api_token() -> io::Result<String> {
    if let Ok(token) = std::env::var("JARVIS_API_TOKEN") {
        if !token.trim().is_empty() {
            return Ok(token.trim().to_string());
        }
    }
    let dir = data_dir();
    let path = dir.join("api_token");
    if let Ok(existing) = fs::read_to_string(&path) {
        if !existing.trim().is_empty() {
            return Ok(existing.trim().to_string());
        }
    }
    fs::create_dir_all(&dir)?;
    let token = format!(
        "{}{}",
        uuid::Uuid::new_v4().simple(),
        uuid::Uuid::new_v4().simple()
    );
    fs::write(&path, &token)?;
    Ok(token)
}

fn backend_running() -> bool {
    let addr: SocketAddr = format!("{BACKEND_HOST}:{BACKEND_PORT}")
        .parse()
        .expect("static address");
    TcpStream::connect_timeout(&addr, Duration::from_millis(300)).is_ok()
}

/// How to launch the backend: an explicit override, the bundled executable,
/// or (debug builds only) the Python module from the source tree.
fn backend_command(app: &tauri::AppHandle) -> Option<Command> {
    if let Ok(exe) = std::env::var("JARVIS_BACKEND_EXE") {
        return Some(Command::new(exe));
    }
    let name = if cfg!(target_os = "windows") {
        "jarvis-backend.exe"
    } else {
        "jarvis-backend"
    };
    if let Ok(resources) = app.path().resource_dir() {
        let bundled = resources.join("backend").join(name);
        if bundled.exists() {
            return Some(Command::new(bundled));
        }
    }
    if cfg!(debug_assertions) {
        let backend = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../backend");
        let venv_python = if cfg!(target_os = "windows") {
            backend.join(".venv").join("Scripts").join("python.exe")
        } else {
            backend.join(".venv").join("bin").join("python")
        };
        let python = if venv_python.exists() {
            venv_python
        } else {
            PathBuf::from("python")
        };
        let mut command = Command::new(python);
        command.args(["-m", "jarvis"]).current_dir(backend);
        return Some(command);
    }
    None
}

fn start_backend(app: &tauri::AppHandle, token: &str) -> Option<Child> {
    if backend_running() {
        return None; // started separately (e.g. by a developer); leave it alone
    }
    let mut command = backend_command(app)?;
    command
        .env("JARVIS_API_TOKEN", token)
        // The backend exits by itself if this process dies without cleaning up.
        .env("JARVIS_PARENT_PID", std::process::id().to_string())
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    match command.spawn() {
        Ok(child) => Some(child),
        Err(error) => {
            eprintln!("Could not start the Jarvis backend: {error}");
            None
        }
    }
}

#[tauri::command]
fn backend_config() -> Result<BackendConfig, String> {
    Ok(BackendConfig {
        base_url: format!("http://{BACKEND_HOST}:{BACKEND_PORT}"),
        token: api_token().map_err(|e| format!("Could not read the API token: {e}"))?,
    })
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .manage(Backend(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![backend_config])
        .setup(|app| {
            let token = api_token()?;
            let child = start_backend(app.handle(), &token);
            *app.state::<Backend>().0.lock().expect("backend lock") = child;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building the Jarvis shell");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(mut child) = handle
                .state::<Backend>()
                .0
                .lock()
                .expect("backend lock")
                .take()
            {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    });
}
