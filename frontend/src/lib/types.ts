export type Phase =
  | "idle"
  | "listening"
  | "transcribing"
  | "thinking"
  | "executing"
  | "responding"
  | "speaking";

export type Connection = "connecting" | "online" | "offline";

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  text: string;
  streaming?: boolean;
  viaVoice?: boolean;
  meta?: string;
  at: number;
}

export type ActivityStatus = "running" | "awaiting" | "ok" | "error" | "denied" | "blocked";

export interface Activity {
  id: string;
  name: string;
  category: string;
  summary: string;
  risk: "safe" | "moderate" | "high";
  status: ActivityStatus;
  preview?: string;
  durationMs?: number;
  at: number;
}

export interface PlanStep {
  title: string;
  status: "pending" | "in_progress" | "done" | "failed" | "skipped";
}

export interface ApprovalRequest {
  id: string;
  tool_call_id: string;
  tool: string;
  summary: string;
  arguments: Record<string, unknown>;
  risk: "safe" | "moderate" | "high";
  destructive: boolean;
  reason: string;
}

export interface ProviderInfo {
  name: string;
  available: boolean;
  models: { fast: string; smart: string };
}

export interface Status {
  assistant_name: string;
  version: string;
  platform: string;
  provider: { preferred: string; active: string; models: { fast: string; smart: string } };
  providers: ProviderInfo[];
  voice: { stt: string; tts: string };
  privacy: { microphone: boolean; speech_output: boolean; screen_capture: boolean };
  tool_count: number;
  memory_count: number;
}

export interface Telemetry {
  timestamp: number;
  cpu: { percent: number; per_core: number[]; cores: number };
  memory: { percent: number; used_gb: number; total_gb: number };
  disk: { mount: string; percent: number; used_gb: number; total_gb: number };
  network: { up_bps: number; down_bps: number };
  battery: { percent: number; plugged: boolean } | null;
  uptime_seconds: number;
  process_count: number;
}

export interface ToolInfo {
  name: string;
  description: string;
  category: string;
  risk: "safe" | "moderate" | "high";
  mode: "default" | "allow" | "ask" | "deny";
}

export interface Memory {
  id: number;
  category: string;
  content: string;
  created_at: number;
  updated_at: number;
}

export interface AuditEntry {
  id: number;
  ts: number;
  tool: string;
  arguments: Record<string, unknown>;
  risk: string;
  decision: string;
  outcome: string;
  detail: string;
  duration_ms: number;
}

export type SecretStatus = Record<
  string,
  { configured: boolean; source: string | null; env: string }
>;

/** Events pushed by the backend over the conversation socket. */
export type ServerEvent =
  | { type: "ready"; assistant_name: string }
  | { type: "turn_start"; conversation_id: string; provider: string; model: string; tier: string }
  | { type: "state"; state: "thinking" | "executing" | "responding" | "idle" }
  | { type: "text_delta"; text: string }
  | {
      type: "tool_start";
      id: string;
      name: string;
      category: string;
      summary: string;
      risk: Activity["risk"];
      decision: "allow" | "ask" | "deny";
    }
  | {
      type: "tool_end";
      id: string;
      name: string;
      outcome: "ok" | "error" | "denied" | "blocked";
      preview: string;
      duration_ms: number;
    }
  | ({ type: "approval_request" } & ApprovalRequest)
  | { type: "approval_expired"; id: string }
  | { type: "plan"; steps: PlanStep[] }
  | { type: "memory_updated" }
  | { type: "final"; conversation_id: string; text: string; provider: string; model: string }
  | { type: "error"; message: string }
  | { type: "cancelled" }
  | { type: "pong" };
