import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useState } from "react";
import { ActivityPanel } from "./components/ActivityPanel";
import { ApprovalDialog } from "./components/ApprovalDialog";
import { CommandBar } from "./components/CommandBar";
import { Orb, PHASE_LABEL } from "./components/Orb";
import { Dot } from "./components/Panel";
import { SettingsDrawer } from "./components/SettingsDrawer";
import { StatusPanel } from "./components/StatusPanel";
import { TelemetryPanel } from "./components/TelemetryPanel";
import { Timeline } from "./components/Timeline";
import { Waveform } from "./components/Waveform";
import { useAssistant } from "./hooks/useAssistant";

function isTyping(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName);
}

export default function App() {
  const jarvis = useAssistant();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [clock, setClock] = useState(() => new Date());
  const name = jarvis.status?.assistant_name ?? "Jarvis";
  const online = jarvis.connection === "online";
  const micAllowed = jarvis.status?.privacy.microphone ?? true;
  const { startListening, stopListening, cancel, phase } = jarvis;

  useEffect(() => {
    const timer = window.setInterval(() => setClock(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  // Hold Space to talk; Escape interrupts whatever the assistant is doing.
  useEffect(() => {
    let held = false;
    const blocked = () => settingsOpen || jarvis.approvals.length > 0 || !micAllowed || !online;
    const down = (e: KeyboardEvent) => {
      if (e.code === "Space" && !e.repeat && !isTyping(e.target) && !blocked()) {
        e.preventDefault();
        held = true;
        void startListening(false);
      } else if (e.key === "Escape" && !settingsOpen && jarvis.approvals.length === 0) {
        cancel();
      }
    };
    const up = (e: KeyboardEvent) => {
      if (e.code === "Space" && held) {
        held = false;
        void stopListening();
      }
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
    };
  }, [settingsOpen, jarvis.approvals.length, micAllowed, online, startListening, stopListening, cancel]);

  const lastUser = [...jarvis.messages].reverse().find((m) => m.role === "user");
  const lastReply = [...jarvis.messages].reverse().find((m) => m.role !== "user");
  const showReply = lastReply && (!lastUser || lastReply.at >= lastUser.at);

  return (
    <div className="relative flex h-full flex-col gap-3 p-4">
      {/* Top bar */}
      <header className="flex shrink-0 items-center gap-4">
        <div className="flex items-baseline gap-3">
          <h1 className="font-mono text-lg tracking-[0.35em] text-arc">{name.toUpperCase()}</h1>
          <span className="hud-label hidden sm:inline">Desktop intelligence</span>
        </div>
        <div className="ml-auto flex items-center gap-4">
          <span className="hud-label flex items-center gap-2">
            <Dot tone={online ? "ok" : jarvis.connection === "connecting" ? "busy" : "danger"} />
            {online ? "Core online" : jarvis.connection === "connecting" ? "Connecting" : "Core offline"}
          </span>
          {jarvis.status && (
            <span className="hud-label hidden md:inline">
              Model <span className="text-arc">{jarvis.status.provider.active}</span>
            </span>
          )}
          <time className="font-mono text-sm tabular-nums text-ink/80">
            {clock.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
          </time>
          <button
            onClick={jarvis.newConversation}
            className="rounded border border-line px-3 py-1.5 text-xs text-ink hover:border-arc hover:text-arc"
          >
            New session
          </button>
          <button
            onClick={() => setSettingsOpen(true)}
            className="rounded border border-line px-3 py-1.5 text-xs text-ink hover:border-arc hover:text-arc"
          >
            Settings
          </button>
        </div>
      </header>

      {/* Main grid */}
      <main className="grid min-h-0 flex-1 grid-cols-[minmax(250px,300px)_minmax(0,1fr)_minmax(280px,360px)] gap-3">
        <div className="scroll-thin flex min-h-0 flex-col gap-3 overflow-y-auto">
          <TelemetryPanel api={jarvis.api} online={online} />
          <StatusPanel status={jarvis.status} connection={jarvis.connection} />
        </div>

        <div className="flex min-h-0 flex-col">
          <div className="flex shrink-0 flex-col items-center pt-1">
            <Orb phase={phase} analyser={jarvis.analyser} size={250} />
            <div className="hud-label mt-2 flex h-4 items-center gap-2 !text-arc">
              <AnimatePresence mode="wait">
                <motion.span
                  key={phase}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={{ duration: 0.18 }}
                >
                  {PHASE_LABEL[phase]}
                </motion.span>
              </AnimatePresence>
              {jarvis.turn && phase !== "idle" && phase !== "listening" && (
                <span className="text-dim">· {jarvis.turn.model}</span>
              )}
            </div>
            <div className="w-full max-w-2xl">
              <Waveform analyser={jarvis.analyser} phase={phase} height={56} />
            </div>
            {/* Live caption: what was heard, and what is being said. */}
            <div className="selectable h-[4.5rem] w-full max-w-2xl overflow-hidden text-center" aria-live="polite">
              {lastUser && (
                <p className="truncate font-mono text-xs text-volt">
                  <span className="text-dim">you › </span>
                  {lastUser.text}
                </p>
              )}
              {showReply && (
                <p className={`mt-1 line-clamp-2 text-[15px] leading-snug ${lastReply.role === "system" ? "text-warn" : "text-ink"}`}>
                  {lastReply.text}
                </p>
              )}
            </div>
          </div>
          <div className="min-h-0 flex-1">
            <Timeline messages={jarvis.messages} name={name} />
          </div>
          <div className="shrink-0 pt-3">
            <CommandBar
              phase={phase}
              micAllowed={micAllowed}
              disabled={!online}
              onSubmit={(text) => jarvis.sendText(text)}
              onMicToggle={() => (phase === "listening" ? void stopListening() : void startListening(true))}
              onCancel={cancel}
            />
          </div>
        </div>

        <ActivityPanel activity={jarvis.activity} plan={jarvis.plan} />
      </main>

      <ApprovalDialog
        request={jarvis.approvals[0]}
        queued={Math.max(0, jarvis.approvals.length - 1)}
        onDecision={jarvis.respondApproval}
      />
      <SettingsDrawer
        open={settingsOpen}
        api={jarvis.api}
        status={jarvis.status}
        memoryVersion={jarvis.memoryVersion}
        onClose={() => setSettingsOpen(false)}
        onChanged={() => void jarvis.refreshStatus()}
      />
    </div>
  );
}
