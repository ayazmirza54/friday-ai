import { motion } from "framer-motion";
import { useRef, useState } from "react";
import type { Phase } from "../lib/types";

interface Props {
  phase: Phase;
  micAllowed: boolean;
  disabled: boolean;
  onSubmit: (text: string) => void;
  onMicToggle: () => void;
  onCancel: () => void;
}

/** Terminal-style prompt with the push-to-talk control. */
export function CommandBar({ phase, micAllowed, disabled, onSubmit, onMicToggle, onCancel }: Props) {
  const [text, setText] = useState("");
  const history = useRef<string[]>([]);
  const cursor = useRef(-1);
  const listening = phase === "listening";
  const busy = phase !== "idle" && phase !== "listening" && phase !== "speaking";

  const submit = () => {
    const value = text.trim();
    if (!value) return;
    history.current = [value, ...history.current.filter((h) => h !== value)].slice(0, 50);
    cursor.current = -1;
    onSubmit(value);
    setText("");
  };

  const recall = (step: number) => {
    const next = Math.max(-1, Math.min(history.current.length - 1, cursor.current + step));
    cursor.current = next;
    setText(next === -1 ? "" : history.current[next]);
  };

  return (
    <div className="flex items-center gap-3">
      <motion.button
        type="button"
        onClick={onMicToggle}
        disabled={!micAllowed || disabled}
        whileTap={{ scale: 0.92 }}
        aria-pressed={listening}
        aria-label={listening ? "Stop listening" : "Start listening"}
        title={micAllowed ? "Push to talk (hold Space)" : "Microphone is turned off in privacy settings"}
        className={`relative grid h-12 w-12 shrink-0 place-items-center rounded-full border transition-colors disabled:opacity-40 ${
          listening
            ? "border-arc-bright bg-arc/20 text-arc-bright"
            : "border-line bg-panel/70 text-arc hover:border-arc"
        }`}
      >
        {listening && (
          <motion.span
            className="absolute inset-0 rounded-full border border-arc"
            animate={{ scale: [1, 1.6], opacity: [0.8, 0] }}
            transition={{ duration: 1.2, repeat: Infinity }}
          />
        )}
        <MicIcon muted={!micAllowed} />
      </motion.button>

      <form
        className="flex h-12 flex-1 items-center gap-2 rounded-md border border-line bg-panel/70 px-3 font-mono text-sm backdrop-blur-md focus-within:border-arc"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <span className="text-arc" aria-hidden="true">
          &gt;_
        </span>
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "ArrowUp") {
              e.preventDefault();
              recall(1);
            } else if (e.key === "ArrowDown") {
              e.preventDefault();
              recall(-1);
            }
          }}
          disabled={disabled}
          spellCheck={false}
          autoComplete="off"
          aria-label="Command"
          placeholder={disabled ? "Connecting to the assistant core…" : "Type a command or question"}
          className="selectable h-full flex-1 bg-transparent text-ink outline-none placeholder:text-dim/70"
        />
        {busy || phase === "speaking" ? (
          <button
            type="button"
            onClick={onCancel}
            className="rounded border border-line px-2 py-1 text-xs text-warn hover:border-warn"
          >
            Stop
          </button>
        ) : (
          <button
            type="submit"
            disabled={!text.trim() || disabled}
            className="rounded border border-line px-2 py-1 text-xs text-arc hover:border-arc disabled:opacity-30"
          >
            Send ↵
          </button>
        )}
      </form>
    </div>
  );
}

function MicIcon({ muted }: { muted: boolean }) {
  return (
    <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" />
      {muted && <path d="M4 4l16 16" />}
    </svg>
  );
}
