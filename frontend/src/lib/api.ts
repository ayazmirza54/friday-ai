import type {
  AuditEntry,
  Memory,
  SecretStatus,
  Status,
  Telemetry,
  ToolInfo,
} from "./types";

export interface BackendConfig {
  baseUrl: string;
  token: string;
}

/**
 * Where the backend is and how to authenticate. Inside the desktop shell the
 * native side owns the token; in a plain browser the Vite dev server injects it.
 */
export async function loadBackendConfig(): Promise<BackendConfig> {
  if ("__TAURI_INTERNALS__" in window) {
    const { invoke } = await import("@tauri-apps/api/core");
    const cfg = await invoke<{ base_url: string; token: string }>("backend_config");
    return { baseUrl: cfg.base_url, token: cfg.token };
  }
  return { baseUrl: __JARVIS_BACKEND_URL__, token: __JARVIS_DEV_TOKEN__ };
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export class Api {
  constructor(private cfg: BackendConfig) {}

  get socketUrl(): string {
    const url = new URL(this.cfg.baseUrl);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    url.pathname = "/ws";
    return url.toString();
  }

  /** First message on the socket. The token never travels in a URL, so it cannot be logged. */
  get socketAuth(): string {
    return JSON.stringify({ type: "auth", token: this.cfg.token });
  }

  private async request(path: string, init: RequestInit = {}): Promise<Response> {
    const headers = new Headers(init.headers);
    headers.set("Authorization", `Bearer ${this.cfg.token}`);
    if (typeof init.body === "string") headers.set("Content-Type", "application/json");
    const response = await fetch(this.cfg.baseUrl + path, { ...init, headers });
    if (!response.ok) {
      let detail = response.statusText;
      try {
        detail = (await response.json()).detail ?? detail;
      } catch {
        /* not JSON */
      }
      throw new ApiError(response.status, String(detail));
    }
    return response;
  }

  private async json<T>(path: string, init?: RequestInit): Promise<T> {
    return (await this.request(path, init)).json() as Promise<T>;
  }

  private send<T>(method: string, path: string, body?: unknown): Promise<T> {
    return this.json<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
  }

  health = async (): Promise<boolean> => {
    try {
      return (await fetch(this.cfg.baseUrl + "/api/health")).ok;
    } catch {
      return false;
    }
  };

  status = () => this.json<Status>("/api/status");
  telemetry = () => this.json<Telemetry>("/api/system/telemetry");
  patchSettings = (patch: { provider?: string; privacy?: Record<string, boolean> }) =>
    this.send<Status>("PATCH", "/api/settings", patch);

  secrets = () => this.json<SecretStatus>("/api/secrets");
  setSecret = (name: string, value: string) =>
    this.send<SecretStatus>("PUT", `/api/secrets/${name}`, { value });
  deleteSecret = (name: string) => this.send<SecretStatus>("DELETE", `/api/secrets/${name}`);

  tools = () => this.json<ToolInfo[]>("/api/tools");
  setPermission = (name: string, mode: string) =>
    this.send("PUT", `/api/tools/${name}/permission`, { mode });
  audit = (limit = 100) => this.json<AuditEntry[]>(`/api/audit?limit=${limit}`);

  memories = () => this.json<{ categories: string[]; memories: Memory[] }>("/api/memories");
  addMemory = (content: string, category: string) =>
    this.send<Memory>("POST", "/api/memories", { content, category });
  editMemory = (id: number, patch: { content?: string; category?: string }) =>
    this.send<Memory>("PATCH", `/api/memories/${id}`, patch);
  deleteMemory = async (id: number) => {
    await this.request(`/api/memories/${id}`, { method: "DELETE" });
  };
  exportAll = async (): Promise<Blob> => (await this.request("/api/export")).blob();

  transcribe = async (wav: Blob): Promise<{ text: string; language: string; engine: string }> =>
    (
      await this.request("/api/voice/transcribe", {
        method: "POST",
        body: wav,
        headers: { "Content-Type": "audio/wav" },
      })
    ).json();

  /** Server-side speech. Rejects with status 503 when only the built-in voice is available. */
  speak = async (text: string): Promise<ArrayBuffer> =>
    (
      await this.request("/api/voice/speak", { method: "POST", body: JSON.stringify({ text }) })
    ).arrayBuffer();
}
