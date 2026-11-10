import { motion } from "framer-motion";
import { useEffect, useState } from "react";
import type { Api } from "../lib/api";
import { formatRate, formatUptime } from "../lib/format";
import type { Telemetry } from "../lib/types";
import { Panel } from "./Panel";

const HISTORY = 48;

export function TelemetryPanel({ api, online }: { api: Api | null; online: boolean }) {
  const [sample, setSample] = useState<Telemetry | null>(null);
  const [cpuHistory, setCpuHistory] = useState<number[]>([]);

  useEffect(() => {
    if (!api || !online) return;
    let alive = true;
    const tick = async () => {
      try {
        const next = await api.telemetry();
        if (!alive) return;
        setSample(next);
        setCpuHistory((h) => [...h, next.cpu.percent].slice(-HISTORY));
      } catch {
        /* next tick retries */
      }
    };
    void tick();
    const timer = window.setInterval(tick, 2000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [api, online]);

  return (
    <Panel title="System telemetry" aside={sample ? `${sample.cpu.cores} cores` : "—"}>
      <div className="grid grid-cols-3 gap-2">
        <Gauge label="CPU" value={sample?.cpu.percent} />
        <Gauge
          label="Memory"
          value={sample?.memory.percent}
          detail={sample && `${sample.memory.used_gb.toFixed(1)} / ${sample.memory.total_gb.toFixed(0)} GB`}
        />
        <Gauge
          label="Disk"
          value={sample?.disk.percent}
          detail={sample && `${Math.round(sample.disk.used_gb)} / ${Math.round(sample.disk.total_gb)} GB`}
        />
      </div>

      <div className="mt-4">
        <div className="hud-label mb-1 flex justify-between">
          <span>CPU load</span>
          <span className="text-ink/70">{sample ? `${sample.cpu.percent.toFixed(0)}%` : ""}</span>
        </div>
        <Sparkline values={cpuHistory} />
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 font-mono text-xs">
        <Row label="Net ↓" value={sample ? formatRate(sample.network.down_bps) : "—"} />
        <Row label="Net ↑" value={sample ? formatRate(sample.network.up_bps) : "—"} />
        <Row label="Uptime" value={sample ? formatUptime(sample.uptime_seconds) : "—"} />
        <Row label="Processes" value={sample ? String(sample.process_count) : "—"} />
        {sample?.battery && (
          <Row
            label="Battery"
            value={`${sample.battery.percent}%${sample.battery.plugged ? " ⚡" : ""}`}
          />
        )}
      </dl>
    </Panel>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between border-b border-line/40 pb-1">
      <dt className="text-dim">{label}</dt>
      <dd className="tabular-nums text-ink">{value}</dd>
    </div>
  );
}

function Gauge({ label, value, detail }: { label: string; value?: number; detail?: string | null }) {
  const radius = 30;
  const arc = Math.PI * 1.5 * radius; // 270° sweep
  const circumference = 2 * Math.PI * radius;
  const pct = Math.max(0, Math.min(100, value ?? 0));
  const tone = pct > 90 ? "#fb7185" : pct > 75 ? "#fbbf24" : "#22d3ee";
  return (
    <div className="flex flex-col items-center">
      <div className="relative h-[76px] w-[76px]">
        <svg viewBox="0 0 76 76" className="h-full w-full rotate-[135deg]">
          <circle
            cx="38" cy="38" r={radius} fill="none" stroke="#12314a" strokeWidth="5"
            strokeLinecap="round" strokeDasharray={`${arc} ${circumference}`}
          />
          <motion.circle
            cx="38" cy="38" r={radius} fill="none" strokeWidth="5" strokeLinecap="round"
            initial={false}
            animate={{ strokeDasharray: `${(pct / 100) * arc} ${circumference}`, stroke: tone }}
            transition={{ type: "spring", stiffness: 60, damping: 18 }}
            style={{ filter: `drop-shadow(0 0 4px ${tone})` }}
          />
        </svg>
        <div className="absolute inset-0 grid place-items-center font-mono text-sm tabular-nums">
          {value === undefined ? "—" : `${pct.toFixed(0)}%`}
        </div>
      </div>
      <div className="hud-label mt-0.5">{label}</div>
      <div className="h-3 font-mono text-[10px] text-dim">{detail}</div>
    </div>
  );
}

function Sparkline({ values }: { values: number[] }) {
  const width = 260;
  const height = 40;
  const points = values.map((v, i) => {
    const x = (i / (HISTORY - 1)) * width;
    const y = height - 2 - (Math.min(100, v) / 100) * (height - 4);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const last = points[points.length - 1]?.split(",")[0] ?? "0";
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-10 w-full" preserveAspectRatio="none">
      <defs>
        <linearGradient id="spark-fill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#22d3ee" stopOpacity="0.35" />
          <stop offset="100%" stopColor="#22d3ee" stopOpacity="0" />
        </linearGradient>
      </defs>
      <line x1="0" y1={height - 1} x2={width} y2={height - 1} stroke="#12314a" />
      {points.length > 1 && (
        <>
          <polygon points={`0,${height} ${points.join(" ")} ${last},${height}`} fill="url(#spark-fill)" />
          <polyline
            points={points.join(" ")} fill="none" stroke="#22d3ee" strokeWidth="1.5"
            vectorEffect="non-scaling-stroke"
          />
        </>
      )}
    </svg>
  );
}
