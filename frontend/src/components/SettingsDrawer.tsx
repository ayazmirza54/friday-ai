import { AnimatePresence, motion } from "framer-motion";
import { useCallback, useEffect, useState } from "react";
import type { Api } from "../lib/api";
import { formatDuration, providerName, titleCase } from "../lib/format";
import type { AuditEntry, Memory, SecretStatus, Status, ToolInfo } from "../lib/types";

type Tab = "models" | "permissions" | "memory" | "privacy" | "audit";
const TABS: { id: Tab; label: string }[] = [
  { id: "models", label: "Models" },
  { id: "permissions", label: "Permissions" },
  { id: "memory", label: "Memory" },
  { id: "privacy", label: "Privacy" },
  { id: "audit", label: "Audit trail" },
];

interface Props {
  open: boolean;
  api: Api | null;
  status: Status | null;
  memoryVersion: number;
  onClose: () => void;
  onChanged: () => void;
}

export function SettingsDrawer({ open, api, status, memoryVersion, onClose, onChanged }: Props) {
  const [tab, setTab] = useState<Tab>("models");

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  return (
    <AnimatePresence>
      {open && api && (
        <>
          <motion.div
            className="fixed inset-0 z-20 bg-void/60"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
          />
          <motion.aside
            role="dialog"
            aria-label="Settings"
            className="fixed inset-y-0 right-0 z-30 flex w-[min(560px,100vw)] flex-col border-l border-line bg-deep/95 backdrop-blur-xl"
            initial={{ x: "100%" }}
            animate={{ x: 0 }}
            exit={{ x: "100%" }}
            transition={{ type: "spring", stiffness: 320, damping: 34 }}
          >
            <header className="flex items-center justify-between px-5 pb-3 pt-5">
              <h2 className="hud-label !text-arc">Control settings</h2>
              <button onClick={onClose} className="text-dim hover:text-arc" aria-label="Close settings">
                ✕
              </button>
            </header>
            <nav className="flex gap-1 border-b border-line px-5" role="tablist">
              {TABS.map((t) => (
                <button
                  key={t.id}
                  role="tab"
                  aria-selected={tab === t.id}
                  onClick={() => setTab(t.id)}
                  className={`-mb-px border-b-2 px-3 py-2 text-sm transition-colors ${
                    tab === t.id ? "border-arc text-arc" : "border-transparent text-dim hover:text-ink"
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </nav>
            <div className="scroll-thin selectable min-h-0 flex-1 overflow-y-auto p-5">
              {tab === "models" && <ModelsTab api={api} status={status} onChanged={onChanged} />}
              {tab === "permissions" && <PermissionsTab api={api} />}
              {tab === "memory" && <MemoryTab api={api} version={memoryVersion} onChanged={onChanged} />}
              {tab === "privacy" && <PrivacyTab api={api} status={status} onChanged={onChanged} />}
              {tab === "audit" && <AuditTab api={api} />}
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}

const field =
  "rounded border border-line bg-void/70 px-2 py-1.5 text-sm text-ink outline-none focus:border-arc";
const button =
  "rounded border border-line px-3 py-1.5 text-sm text-arc hover:border-arc disabled:opacity-40";

function Hint({ children }: { children: React.ReactNode }) {
  return <p className="mb-4 text-sm leading-relaxed text-dim">{children}</p>;
}

function useAsync<T>(load: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const reload = useCallback(() => {
    load().then(setData, (e: Error) => setError(e.message));
  }, deps);
  useEffect(reload, [reload]);
  return { data, error, reload, setError };
}

// --- Models ---------------------------------------------------------------------
function ModelsTab({ api, status, onChanged }: { api: Api; status: Status | null; onChanged: () => void }) {
  const { data: secrets, reload, error, setError } = useAsync<SecretStatus>(() => api.secrets(), [api]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});

  const save = async (name: string) => {
    try {
      await api.setSecret(name, drafts[name]);
      setDrafts((d) => ({ ...d, [name]: "" }));
      setError(null);
      reload();
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  return (
    <div>
      <Hint>
        Requests are routed automatically: quick commands go to the fast model, analysis and
        multi-step work to the smart one. Keys are stored in your operating system's credential
        store and are never shown again or written to disk by Jarvis.
      </Hint>
      <label className="hud-label mb-1 block">Provider</label>
      <select
        className={`${field} mb-5 w-full`}
        value={status?.provider.preferred ?? "auto"}
        onChange={async (e) => {
          await api.patchSettings({ provider: e.target.value });
          onChanged();
        }}
      >
        <option value="auto">Automatic (best available)</option>
        {status?.providers.map((p) => (
          <option key={p.name} value={p.name}>
            {providerName(p.name)} {p.available ? "" : "— not configured"}
          </option>
        ))}
      </select>

      <table className="mb-5 w-full text-left font-mono text-xs">
        <thead className="hud-label">
          <tr>
            <th className="pb-1 font-normal">Provider</th>
            <th className="pb-1 font-normal">Fast</th>
            <th className="pb-1 font-normal">Smart</th>
          </tr>
        </thead>
        <tbody>
          {status?.providers.map((p) => (
            <tr key={p.name} className={`border-t border-line/40 ${status.provider.active === p.name ? "text-arc" : "text-ink/80"}`}>
              <td className="py-1.5">{p.name}</td>
              <td>{p.models.fast}</td>
              <td>{p.models.smart}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="hud-label mb-2">API keys</div>
      {secrets &&
        Object.entries(secrets).map(([name, info]) => (
          <div key={name} className="mb-3">
            <div className="mb-1 flex items-center justify-between text-sm">
              <span>{providerName(name)}</span>
              <span className={`font-mono text-[11px] ${info.configured ? "text-ok" : "text-dim"}`}>
                {info.configured ? `Stored in ${titleCase(info.source ?? "")}` : "Not set"}
              </span>
            </div>
            <div className="flex gap-2">
              <input
                type="password"
                autoComplete="off"
                className={`${field} flex-1 font-mono`}
                placeholder={info.env}
                value={drafts[name] ?? ""}
                onChange={(e) => setDrafts((d) => ({ ...d, [name]: e.target.value }))}
              />
              <button className={button} disabled={!drafts[name]?.trim()} onClick={() => save(name)}>
                Save
              </button>
              {info.source === "credential_store" && (
                <button
                  className={`${button} !text-danger`}
                  onClick={async () => {
                    await api.deleteSecret(name);
                    reload();
                    onChanged();
                  }}
                >
                  Remove
                </button>
              )}
            </div>
          </div>
        ))}
      {error && <p className="mt-2 text-sm text-danger">{error}</p>}
    </div>
  );
}

// --- Permissions ------------------------------------------------------------------
function PermissionsTab({ api }: { api: Api }) {
  const { data: tools, reload } = useAsync<ToolInfo[]>(() => api.tools(), [api]);
  const riskTone = { safe: "text-ok", moderate: "text-arc", high: "text-warn" } as const;
  return (
    <div>
      <Hint>
        By default read-only tools run freely, high-risk tools ask first, and anything destructive
        always asks. After the assistant reads a web page or file, every action in that request
        needs your approval, whatever is set here.
      </Hint>
      <ul className="space-y-3">
        {tools?.map((t) => (
          <li key={t.name} className="flex items-start gap-3 border-b border-line/40 pb-3">
            <div className="min-w-0 flex-1">
              <div className="font-mono text-sm text-ink">
                {t.name} <span className={`ml-1 text-[11px] ${riskTone[t.risk]}`}>{t.risk}</span>
              </div>
              <p className="mt-0.5 line-clamp-2 text-xs text-dim">{t.description}</p>
            </div>
            <select
              aria-label={`Permission for ${t.name}`}
              className={field}
              value={t.mode}
              onChange={async (e) => {
                await api.setPermission(t.name, e.target.value);
                reload();
              }}
            >
              <option value="default">Default</option>
              <option value="allow">Always allow</option>
              <option value="ask">Always ask</option>
              <option value="deny">Never</option>
            </select>
          </li>
        ))}
      </ul>
    </div>
  );
}

// --- Memory -----------------------------------------------------------------------
function MemoryTab({ api, version, onChanged }: { api: Api; version: number; onChanged: () => void }) {
  const { data, reload } = useAsync(() => api.memories(), [api, version]);
  const [draft, setDraft] = useState("");
  const [category, setCategory] = useState("preference");
  const [editing, setEditing] = useState<{ id: number; text: string } | null>(null);
  const refresh = () => {
    reload();
    onChanged();
  };

  const exportData = async () => {
    const url = URL.createObjectURL(await api.exportAll());
    const link = document.createElement("a");
    link.href = url;
    link.download = "jarvis-export.json";
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div>
      <Hint>
        What the assistant remembers between conversations. Everything is stored locally in
        SQLite; you can edit, delete or export it at any time.
      </Hint>
      <form
        className="mb-5 flex gap-2"
        onSubmit={async (e) => {
          e.preventDefault();
          if (!draft.trim()) return;
          await api.addMemory(draft, category);
          setDraft("");
          refresh();
        }}
      >
        <select className={field} value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
          {data?.categories.map((c) => (
            <option key={c} value={c}>
              {titleCase(c)}
            </option>
          ))}
        </select>
        <input
          className={`${field} flex-1`}
          placeholder="Add a memory, e.g. “My projects live in D:\dev”"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <button className={button} disabled={!draft.trim()}>
          Add
        </button>
      </form>

      <ul className="space-y-2">
        {data?.memories.map((m: Memory) => (
          <li key={m.id} className="rounded border border-line/50 bg-void/40 p-3">
            <div className="hud-label mb-1 flex justify-between !tracking-[0.14em]">
              <span className="text-arc">{titleCase(m.category)}</span>
              <span>#{m.id}</span>
            </div>
            {editing?.id === m.id ? (
              <div className="flex gap-2">
                <input
                  autoFocus
                  className={`${field} flex-1`}
                  value={editing.text}
                  onChange={(e) => setEditing({ id: m.id, text: e.target.value })}
                />
                <button
                  className={button}
                  onClick={async () => {
                    await api.editMemory(m.id, { content: editing.text });
                    setEditing(null);
                    refresh();
                  }}
                >
                  Save
                </button>
              </div>
            ) : (
              <div className="flex items-start gap-3">
                <p className="flex-1 text-sm text-ink">{m.content}</p>
                <button className="text-xs text-dim hover:text-arc" onClick={() => setEditing({ id: m.id, text: m.content })}>
                  Edit
                </button>
                <button
                  className="text-xs text-dim hover:text-danger"
                  onClick={async () => {
                    await api.deleteMemory(m.id);
                    refresh();
                  }}
                >
                  Delete
                </button>
              </div>
            )}
          </li>
        ))}
        {data?.memories.length === 0 && <li className="text-sm text-dim">Nothing saved yet.</li>}
      </ul>
      <button className={`${button} mt-5`} onClick={exportData}>
        Export memories and conversations
      </button>
    </div>
  );
}

// --- Privacy ----------------------------------------------------------------------
function PrivacyTab({ api, status, onChanged }: { api: Api; status: Status | null; onChanged: () => void }) {
  const toggle = async (key: string, value: boolean) => {
    await api.patchSettings({ privacy: { [key]: value } });
    onChanged();
  };
  const rows = [
    {
      key: "microphone",
      title: "Microphone",
      text: "Audio is captured only while you hold push-to-talk and is discarded after transcription.",
    },
    { key: "speech_output", title: "Spoken replies", text: "Read responses aloud." },
    {
      key: "screen_capture",
      title: "Screen capture",
      text: "Reserved for screenshot understanding (Phase 2). Nothing captures the screen today.",
    },
  ] as const;
  return (
    <div>
      <Hint>
        Conversations, memories and the audit trail stay on this computer. Only the text of your
        requests (and tool results) is sent to the model provider you select; with Ollama or
        offline mode nothing leaves the machine.
      </Hint>
      <ul className="space-y-4">
        {rows.map((row) => {
          const on = status?.privacy[row.key] ?? false;
          return (
            <li key={row.key} className="flex items-start gap-4">
              <button
                role="switch"
                aria-checked={on}
                aria-label={row.title}
                onClick={() => toggle(row.key, !on)}
                className={`relative mt-0.5 h-5 w-10 shrink-0 rounded-full border transition-colors ${
                  on ? "border-arc bg-arc/30" : "border-line bg-void"
                }`}
              >
                <motion.span
                  layout
                  className={`absolute top-0.5 h-3.5 w-3.5 rounded-full ${on ? "right-0.5 bg-arc" : "left-0.5 bg-dim"}`}
                />
              </button>
              <div>
                <div className="text-sm text-ink">{row.title}</div>
                <p className="text-xs text-dim">{row.text}</p>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// --- Audit ------------------------------------------------------------------------
function AuditTab({ api }: { api: Api }) {
  const { data } = useAsync<AuditEntry[]>(() => api.audit(200), [api]);
  const tone: Record<string, string> = {
    ok: "text-ok",
    error: "text-danger",
    denied: "text-warn",
    blocked: "text-danger",
    cancelled: "text-dim",
  };
  return (
    <div>
      <Hint>Every tool call the assistant attempted, including those you declined or that were blocked.</Hint>
      <ul className="space-y-2 font-mono text-xs">
        {data?.map((entry) => (
          <li key={entry.id} className="rounded border border-line/50 bg-void/40 p-2">
            <div className="flex gap-2">
              <span className="text-dim">{new Date(entry.ts * 1000).toLocaleString()}</span>
              <span className="text-arc">{entry.tool}</span>
              <span className="text-dim">{entry.risk}</span>
              <span className={`ml-auto ${tone[entry.outcome] ?? "text-ink"}`}>
                {entry.decision} → {entry.outcome}
              </span>
            </div>
            <div className="mt-1 break-words text-ink/80">{JSON.stringify(entry.arguments)}</div>
            {entry.duration_ms > 0 && <div className="text-right text-[10px] text-dim">{formatDuration(entry.duration_ms)}</div>}
          </li>
        ))}
        {data?.length === 0 && <li className="font-sans text-sm text-dim">No actions recorded yet.</li>}
      </ul>
    </div>
  );
}
