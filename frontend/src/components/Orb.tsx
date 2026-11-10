import { motion, useAnimationFrame, useMotionValue, useSpring } from "framer-motion";
import { useRef } from "react";
import { rmsLevel } from "../lib/audio";
import type { Phase } from "../lib/types";

interface OrbProps {
  phase: Phase;
  analyser: () => AnalyserNode | null;
  size?: number;
}

const LOOK: Record<Phase, { hue: string; glow: number; spin: number; label: string }> = {
  idle: { hue: "#22d3ee", glow: 0.35, spin: 1, label: "Standing by" },
  listening: { hue: "#7df3ff", glow: 0.9, spin: 1.6, label: "Listening" },
  transcribing: { hue: "#7df3ff", glow: 0.6, spin: 2.4, label: "Transcribing" },
  thinking: { hue: "#3b82f6", glow: 0.7, spin: 3.2, label: "Thinking" },
  executing: { hue: "#60a5fa", glow: 0.8, spin: 4, label: "Executing" },
  responding: { hue: "#22d3ee", glow: 0.75, spin: 1.8, label: "Responding" },
  speaking: { hue: "#22d3ee", glow: 0.85, spin: 1.4, label: "Speaking" },
};

/** The assistant's presence: concentric rings around a core that breathes with the audio. */
export function Orb({ phase, analyser, size = 300 }: OrbProps) {
  const look = LOOK[phase];
  const level = useMotionValue(0);
  const smooth = useSpring(level, { stiffness: 260, damping: 22 });
  const frame = useRef(new Uint8Array(1024));

  useAnimationFrame((time) => {
    const node = analyser();
    if (node) {
      node.getByteTimeDomainData(frame.current);
      level.set(Math.min(1, rmsLevel(frame.current) * 4.5));
    } else if (phase === "idle") {
      level.set(0.04 + 0.04 * Math.sin(time / 1400));
    } else {
      // No audio to follow: a synthetic pulse keeps the core alive while working.
      level.set(0.18 + 0.14 * Math.sin(time / (260 / Math.sqrt(look.spin))));
    }
  });

  const ring = (radius: number, dash: string, seconds: number, reverse = false, width = 1.2) => (
    <motion.circle
      cx="150"
      cy="150"
      r={radius}
      fill="none"
      stroke={look.hue}
      strokeWidth={width}
      strokeDasharray={dash}
      strokeLinecap="round"
      style={{ originX: "150px", originY: "150px" }}
      animate={{ rotate: reverse ? -360 : 360, stroke: look.hue }}
      transition={{
        rotate: { duration: seconds / look.spin, ease: "linear", repeat: Infinity },
        stroke: { duration: 0.6 },
      }}
    />
  );

  return (
    <div
      className="relative grid place-items-center"
      style={{ width: size, height: size }}
      role="img"
      aria-label={`Assistant status: ${look.label}`}
    >
      <motion.div
        className="absolute inset-0 rounded-full blur-3xl"
        animate={{ backgroundColor: look.hue, opacity: look.glow * 0.28 }}
        transition={{ duration: 0.8 }}
      />
      <svg viewBox="0 0 300 300" className="absolute inset-0 h-full w-full">
        <defs>
          <radialGradient id="orb-core" cx="50%" cy="45%" r="55%">
            <stop offset="0%" stopColor="#e6fdff" stopOpacity="0.95" />
            <stop offset="35%" stopColor={look.hue} stopOpacity="0.75" />
            <stop offset="100%" stopColor={look.hue} stopOpacity="0" />
          </radialGradient>
        </defs>
        <g opacity="0.9">
          {ring(142, "2 10", 90, false, 1)}
          {ring(128, "70 18 8 18", 26, true)}
          {ring(112, "180 40 20 40", 18, false, 2)}
          {ring(96, "4 6", 40, true, 1)}
          {ring(82, "110 30", 12, false, 1.5)}
        </g>
        {/* Tick marks, like a bezel. */}
        <g stroke={look.hue} strokeOpacity="0.35">
          {Array.from({ length: 60 }, (_, i) => {
            const angle = (i / 60) * Math.PI * 2;
            const inner = i % 5 === 0 ? 146 : 148;
            return (
              <line
                key={i}
                x1={150 + Math.cos(angle) * inner}
                y1={150 + Math.sin(angle) * inner}
                x2={150 + Math.cos(angle) * 150}
                y2={150 + Math.sin(angle) * 150}
                strokeWidth={i % 5 === 0 ? 1.2 : 0.6}
              />
            );
          })}
        </g>
      </svg>
      <OrbCore level={smooth} glow={look.glow} hue={look.hue} />
    </div>
  );
}

function OrbCore({
  level,
  glow,
  hue,
}: {
  level: ReturnType<typeof useSpring>;
  glow: number;
  hue: string;
}) {
  const scale = useMotionValue(1);
  const halo = useMotionValue(0.4);
  useAnimationFrame(() => {
    const v = level.get();
    scale.set(0.86 + v * 0.42);
    halo.set(0.25 + glow * 0.3 + v * 0.45);
  });
  return (
    <motion.div className="relative grid place-items-center" style={{ scale }}>
      <motion.div
        className="absolute h-40 w-40 rounded-full"
        style={{ opacity: halo, boxShadow: `0 0 70px 18px ${hue}`, transition: "box-shadow .6s" }}
      />
      <svg viewBox="0 0 120 120" className="h-36 w-36">
        <circle cx="60" cy="60" r="58" fill="url(#orb-core)" />
        <circle cx="60" cy="60" r="34" fill="none" stroke="#e6fdff" strokeOpacity="0.5" />
        <circle cx="60" cy="60" r="20" fill="#e6fdff" fillOpacity="0.85" />
      </svg>
    </motion.div>
  );
}

export const PHASE_LABEL: Record<Phase, string> = Object.fromEntries(
  Object.entries(LOOK).map(([key, value]) => [key, value.label]),
) as Record<Phase, string>;
