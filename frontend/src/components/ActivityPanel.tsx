import { AnimatePresence, motion } from "framer-motion";
import { formatClock, formatDuration } from "../lib/format";
import type { Activity, PlanStep } from "../lib/types";
import { Panel } from "./Panel";

const STATUS: Record<Activity["status"], { label: string; className: string }> = {
  running: { label: "RUN", className: "text-arc animate-pulse" },
  awaiting: { label: "ASK", className: "text-warn animate-pulse" },
  ok: { label: "OK", className: "text-ok" },
  error: { label: "ERR", className: "text-danger" },
  denied: { label: "DENIED", className: "text-warn" },
  blocked: { label: "BLOCKED", className: "text-danger" },
};

const STEP_MARK: Record<PlanStep["status"], string> = {
  pending: "○",
  in_progress: "◐",
  done: "●",
  failed: "✕",
  skipped: "–",
};

export function ActivityPanel({ activity, plan }: { activity: Activity[]; plan: PlanStep[] }) {
  return (
    <Panel title="Task execution" aside={activity.length ? `${activity.length} actions` : undefined} className="h-full">
      <div className="scroll-thin selectable flex h-full flex-col gap-3 overflow-y-auto pr-1">
        {plan.length > 0 && (
          <ol className="rounded border border-line/60 bg-deep/60 p-3">
            <li className="hud-label mb-2">Plan</li>
            {plan.map((step, index) => (
              <li
                key={index}
                className={`flex gap-2 py-0.5 text-sm ${
                  step.status === "done" || step.status === "skipped" ? "text-dim" : "text-ink"
                }`}
              >
                <span
                  className={`w-4 text-center font-mono ${
                    step.status === "in_progress" ? "animate-pulse text-arc" : step.status === "failed" ? "text-danger" : "text-arc/70"
                  }`}
                >
                  {STEP_MARK[step.status]}
                </span>
                <span className={step.status === "done" ? "line-through decoration-dim/50" : ""}>
                  {step.title}
                </span>
              </li>
            ))}
          </ol>
        )}

        {activity.length === 0 && plan.length === 0 && (
          <p className="pt-6 text-center text-sm text-dim">
            Actions the assistant takes on this machine appear here, with their outcome.
          </p>
        )}

        <ul className="space-y-2 font-mono text-xs">
          <AnimatePresence initial={false}>
            {activity.map((a) => {
              const status = STATUS[a.status];
              return (
                <motion.li
                  key={a.id}
                  layout
                  initial={{ opacity: 0, x: 12 }}
                  animate={{ opacity: 1, x: 0 }}
                  className="rounded border border-line/50 bg-deep/50 p-2"
                >
                  <div className="flex items-center gap-2">
                    <span className="text-dim">{formatClock(a.at)}</span>
                    <span className="text-arc">{a.name}</span>
                    {a.risk !== "safe" && (
                      <span className={a.risk === "high" ? "text-warn" : "text-dim"}>[{a.risk}]</span>
                    )}
                    <span className={`ml-auto ${status.className}`}>{status.label}</span>
                  </div>
                  <div className="mt-1 break-words text-ink/90">
                    <span className="text-dim">&gt; </span>
                    {a.summary}
                  </div>
                  {a.status === "denied" && <div className="mt-1 text-[11px] text-dim">You declined this action.</div>}
                  {a.preview && a.status !== "denied" && (
                    <pre className="scroll-thin mt-1 max-h-20 overflow-auto whitespace-pre-wrap break-words text-[11px] leading-snug text-dim">
                      {a.preview}
                    </pre>
                  )}
                  {a.durationMs !== undefined && a.status !== "denied" && a.status !== "blocked" && (
                    <div className="mt-1 text-right text-[10px] text-dim">{formatDuration(a.durationMs)}</div>
                  )}
                </motion.li>
              );
            })}
          </AnimatePresence>
        </ul>
      </div>
    </Panel>
  );
}
