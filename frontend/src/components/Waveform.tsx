import { useEffect, useRef } from "react";
import type { Phase } from "../lib/types";

interface WaveformProps {
  analyser: () => AnalyserNode | null;
  phase: Phase;
  height?: number;
}

/** Live oscilloscope of the microphone or the assistant's voice; a slow idle line otherwise. */
export function Waveform({ analyser, phase, height = 72 }: WaveformProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const phaseRef = useRef(phase);
  phaseRef.current = phase;

  useEffect(() => {
    const canvas = canvasRef.current!;
    const ctx = canvas.getContext("2d")!;
    const samples = new Uint8Array(1024);
    let raf = 0;

    const draw = (time: number) => {
      const ratio = window.devicePixelRatio || 1;
      const width = canvas.clientWidth;
      if (canvas.width !== width * ratio) {
        canvas.width = width * ratio;
        canvas.height = height * ratio;
      }
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, width, height);

      const node = analyser();
      const mid = height / 2;
      const points = 160;
      const busy = phaseRef.current !== "idle";
      ctx.lineWidth = 1.6;
      ctx.lineJoin = "round";
      const gradient = ctx.createLinearGradient(0, 0, width, 0);
      gradient.addColorStop(0, "rgba(34,211,238,0)");
      gradient.addColorStop(0.2, "rgba(34,211,238,0.9)");
      gradient.addColorStop(0.8, "rgba(59,130,246,0.9)");
      gradient.addColorStop(1, "rgba(59,130,246,0)");
      ctx.strokeStyle = gradient;
      ctx.shadowColor = "#22d3ee";
      ctx.shadowBlur = node ? 12 : 4;

      if (node) node.getByteTimeDomainData(samples);
      ctx.beginPath();
      for (let i = 0; i <= points; i++) {
        const x = (i / points) * width;
        // Taper the ends so the trace fades into the panel.
        const envelope = Math.sin((i / points) * Math.PI);
        let y: number;
        if (node) {
          const v = (samples[Math.floor((i / points) * (samples.length - 1))] - 128) / 128;
          y = mid + v * mid * 1.7 * envelope;
        } else {
          const amplitude = busy ? 7 : 2.5;
          const speed = busy ? 260 : 900;
          y =
            mid +
            envelope *
              amplitude *
              (Math.sin(i / 7 + time / speed) + 0.5 * Math.sin(i / 3.1 - time / (speed * 0.6)));
        }
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [analyser, height]);

  return <canvas ref={canvasRef} className="w-full" style={{ height }} aria-hidden="true" />;
}
