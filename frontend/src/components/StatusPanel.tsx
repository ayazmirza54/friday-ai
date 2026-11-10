import { providerName } from "../lib/format";
import type { Connection, Status } from "../lib/types";
import { Dot, Panel } from "./Panel";

const VOICE_LABEL: Record<string, string> = {
  faster_whisper: "Whisper (local)",
  openai: "OpenAI (cloud)",
  piper: "Piper (local)",
  browser: "System voice",
  none: "Not installed",
};

export function StatusPanel({ status, connection }: { status: Status | null; connection: Connection }) {
  const online = connection === "online";
  return (
    <Panel title="Integrations" aside={status ? `v${status.version}` : undefined}>
      <ul className="space-y-2 text-sm">
        <Line
          tone={online ? "ok" : connection === "connecting" ? "busy" : "danger"}
          name="Assistant core"
          value={online ? "Online" : connection === "connecting" ? "Connecting" : "Offline"}
        />
        {status?.providers.map((p) => {
          const active = status.provider.active === p.name;
          return (
            <Line
              key={p.name}
              tone={active ? "ok" : p.available ? "warn" : "off"}
              name={providerName(p.name)}
              value={active ? "Active" : p.available ? "Ready" : "Not configured"}
              muted={!p.available}
            />
          );
        })}
        {status && (
          <>
            <Line
              tone={status.voice.stt === "none" ? "off" : "ok"}
              name="Speech recognition"
              value={VOICE_LABEL[status.voice.stt] ?? status.voice.stt}
              muted={status.voice.stt === "none"}
            />
            <Line tone="ok" name="Speech synthesis" value={VOICE_LABEL[status.voice.tts] ?? status.voice.tts} />
            <Line
              tone={status.privacy.microphone ? "ok" : "warn"}
              name="Microphone"
              value={status.privacy.microphone ? "Allowed" : "Blocked"}
            />
            <Line tone="ok" name="Tools" value={`${status.tool_count} registered`} />
            <Line tone="ok" name="Memory" value={`${status.memory_count} saved`} />
          </>
        )}
      </ul>
      {status && (
        <p className="hud-label mt-3 truncate !tracking-[0.12em]" title={status.platform}>
          {status.platform}
        </p>
      )}
    </Panel>
  );
}

function Line({
  tone,
  name,
  value,
  muted,
}: {
  tone: "ok" | "warn" | "off" | "danger" | "busy";
  name: string;
  value: string;
  muted?: boolean;
}) {
  return (
    <li className={`flex items-center gap-2 ${muted ? "opacity-50" : ""}`}>
      <Dot tone={tone} />
      <span className="flex-1 truncate">{name}</span>
      <span className="font-mono text-[11px] text-dim">{value}</span>
    </li>
  );
}
