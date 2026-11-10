import { AnimatePresence, motion } from "framer-motion";
import { useEffect } from "react";
import type { ApprovalRequest } from "../lib/types";

interface Props {
  request: ApprovalRequest | undefined;
  queued: number;
  onDecision: (id: string, approved: boolean) => void;
}

/** Blocks the turn until the user allows or denies a sensitive action. */
export function ApprovalDialog({ request, queued, onDecision }: Props) {
  useEffect(() => {
    if (!request) return;
    const onKey = (e: KeyboardEvent) => {
      // Escape denies. There is deliberately no keyboard shortcut for "allow".
      if (e.key === "Escape") onDecision(request.id, false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [request, onDecision]);

  const danger = request?.destructive;
  return (
    <AnimatePresence>
      {request && (
        <motion.div
          className="fixed inset-0 z-40 grid place-items-center bg-void/70 backdrop-blur-sm"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
        >
          <motion.div
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="approval-title"
            initial={{ scale: 0.94, y: 12 }}
            animate={{ scale: 1, y: 0 }}
            exit={{ scale: 0.96, opacity: 0 }}
            className={`w-[min(560px,92vw)] rounded-md border bg-panel/95 p-5 shadow-2xl ${
              danger ? "border-danger/70 shadow-danger/20" : "border-warn/60 shadow-warn/10"
            }`}
          >
            <div className={`hud-label ${danger ? "!text-danger" : "!text-warn"}`}>
              {danger ? "Destructive action" : "Approval required"} · {request.risk} risk
            </div>
            <h2 id="approval-title" className="mt-1 text-lg text-ink">
              Allow <span className="font-mono text-arc">{request.tool}</span>?
            </h2>
            <pre className="scroll-thin selectable mt-3 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded border border-line bg-void/80 p-3 font-mono text-sm text-ink">
              {request.summary}
            </pre>
            <p className="mt-3 text-sm text-dim">{request.reason}.</p>
            {queued > 0 && <p className="mt-1 text-xs text-dim">{queued} more waiting.</p>}
            <div className="mt-5 flex justify-end gap-3">
              <button
                autoFocus
                onClick={() => onDecision(request.id, false)}
                className="rounded border border-line px-4 py-2 text-sm text-ink hover:border-arc hover:text-arc"
              >
                Deny <span className="ml-1 font-mono text-[10px] text-dim">Esc</span>
              </button>
              <button
                onClick={() => onDecision(request.id, true)}
                className={`rounded px-4 py-2 text-sm font-medium text-void ${
                  danger ? "bg-danger hover:bg-danger/85" : "bg-arc hover:bg-arc-bright"
                }`}
              >
                Allow once
              </button>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
