import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useRef } from "react";
import { formatClock } from "../lib/format";
import type { ChatMessage } from "../lib/types";
import { Panel } from "./Panel";

export function Timeline({ messages, name }: { messages: ChatMessage[]; name: string }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [messages]);

  return (
    <Panel title="Conversation" aside={messages.length ? `${messages.length} entries` : undefined} className="h-full">
      <div className="scroll-thin selectable h-full space-y-3 overflow-y-auto pr-1" aria-live="polite">
        {messages.length === 0 && (
          <p className="pt-6 text-center text-sm text-dim">
            Hold <Key>Space</Key> or press the microphone and speak, or type a command below.
          </p>
        )}
        <AnimatePresence initial={false}>
          {messages.map((m) => (
            <motion.article
              key={m.id}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.25 }}
              className={
                m.role === "user"
                  ? "border-l-2 border-volt/70 pl-3"
                  : m.role === "assistant"
                    ? "border-l-2 border-arc/80 pl-3"
                    : "border-l-2 border-warn/70 pl-3"
              }
            >
              <header className="hud-label mb-0.5 flex gap-2 !tracking-[0.14em]">
                <span className={m.role === "assistant" ? "text-arc" : m.role === "user" ? "text-volt" : "text-warn"}>
                  {m.role === "assistant" ? name : m.role === "user" ? "You" : "Notice"}
                </span>
                <span>{formatClock(m.at)}</span>
                {m.viaVoice && <span>voice</span>}
                {m.meta && <span className="normal-case tracking-normal">{m.meta}</span>}
              </header>
              <p className="whitespace-pre-wrap text-[15px] leading-relaxed text-ink">
                {m.text}
                {m.streaming && (
                  <motion.span
                    className="ml-0.5 inline-block h-4 w-[7px] translate-y-0.5 bg-arc"
                    animate={{ opacity: [1, 0.2, 1] }}
                    transition={{ duration: 0.9, repeat: Infinity }}
                  />
                )}
              </p>
            </motion.article>
          ))}
        </AnimatePresence>
        <div ref={end} />
      </div>
    </Panel>
  );
}

export function Key({ children }: { children: React.ReactNode }) {
  return (
    <kbd className="rounded border border-line bg-deep px-1.5 py-0.5 font-mono text-[11px] text-arc">
      {children}
    </kbd>
  );
}
