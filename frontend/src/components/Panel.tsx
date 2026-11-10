import type { ReactNode } from "react";

interface PanelProps {
  title: string;
  aside?: ReactNode;
  children: ReactNode;
  className?: string;
}

/** HUD frame: glass surface with corner brackets and a mono caption. */
export function Panel({ title, aside, children, className = "" }: PanelProps) {
  return (
    <section
      className={`relative flex min-h-0 flex-col rounded-md border border-line/70 bg-panel/55 backdrop-blur-md ${className}`}
    >
      <Corner className="left-0 top-0 border-l border-t" />
      <Corner className="right-0 top-0 border-r border-t" />
      <Corner className="bottom-0 left-0 border-b border-l" />
      <Corner className="bottom-0 right-0 border-b border-r" />
      <header className="flex shrink-0 items-center justify-between px-4 pb-2 pt-3">
        <h2 className="hud-label">{title}</h2>
        {aside && <div className="hud-label !tracking-[0.12em] text-arc/80">{aside}</div>}
      </header>
      <div className="min-h-0 flex-1 px-4 pb-4">{children}</div>
    </section>
  );
}

function Corner({ className }: { className: string }) {
  return <span className={`pointer-events-none absolute h-2.5 w-2.5 border-arc/70 ${className}`} />;
}

export function Dot({ tone }: { tone: "ok" | "warn" | "off" | "danger" | "busy" }) {
  const color = {
    ok: "bg-ok shadow-[0_0_8px] shadow-ok",
    warn: "bg-warn shadow-[0_0_8px] shadow-warn",
    danger: "bg-danger shadow-[0_0_8px] shadow-danger",
    busy: "bg-arc shadow-[0_0_8px] shadow-arc animate-pulse",
    off: "bg-dim/50",
  }[tone];
  return <span className={`inline-block h-1.5 w-1.5 shrink-0 rounded-full ${color}`} />;
}
