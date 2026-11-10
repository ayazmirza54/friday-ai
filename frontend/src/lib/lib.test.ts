import { describe, expect, it } from "vitest";
import { DEFAULT_VAD, VoiceActivityDetector, encodeWav, rmsLevel } from "./audio";
import { formatDuration, formatRate, formatUptime, titleCase } from "./format";
import { SentenceBuffer, speakable } from "./speech";
import { derivePhase } from "../hooks/useAssistant";

describe("SentenceBuffer", () => {
  it("releases complete sentences as tokens arrive", () => {
    const buffer = new SentenceBuffer();
    expect(buffer.push("CPU is at twelve per")).toEqual([]);
    expect(buffer.push("cent. Memory is at ")).toEqual(["CPU is at twelve percent."]);
    expect(buffer.push("forty percent! Anything else")).toEqual(["Memory is at forty percent!"]);
    expect(buffer.flush()).toEqual(["Anything else"]);
    expect(buffer.flush()).toEqual([]);
  });

  it("does not split on abbreviations or decimals", () => {
    const buffer = new SentenceBuffer();
    const out = [...buffer.push("Use e.g. the 3.5 GB file. Then stop. "), ...buffer.flush()];
    expect(out).toEqual(["Use e.g. the 3.5 GB file.", "Then stop."]);
  });

  it("splits on blank lines and Hindi sentence marks", () => {
    const buffer = new SentenceBuffer();
    expect(buffer.push("पहला वाक्य यहाँ है। दूसरा वाक्य\n\nNext")).toEqual([
      "पहला वाक्य यहाँ है।",
      "दूसरा वाक्य",
    ]);
  });
});

describe("speakable", () => {
  it("removes markdown and shortens links", () => {
    expect(speakable("**Done** — see `x` at https://www.example.com/a/b?c=1 now")).toBe(
      "Done — see x at example.com now",
    );
    expect(speakable("```js\nlet a = 1\n```")).toBe("code omitted");
  });
});

describe("audio", () => {
  it("encodes a valid 16-bit mono WAV", () => {
    const wav = new DataView(encodeWav(new Float32Array([0, 1, -1, 0.5]), 16_000));
    const tag = (o: number) => String.fromCharCode(...[0, 1, 2, 3].map((i) => wav.getUint8(o + i)));
    expect([tag(0), tag(8), tag(12), tag(36)]).toEqual(["RIFF", "WAVE", "fmt ", "data"]);
    expect(wav.byteLength).toBe(44 + 8);
    expect(wav.getUint32(24, true)).toBe(16_000);
    expect(wav.getUint16(22, true)).toBe(1);
    expect(wav.getInt16(46, true)).toBe(32767);
    expect(wav.getInt16(48, true)).toBe(-32768);
  });

  it("measures level", () => {
    expect(rmsLevel(new Uint8Array(64).fill(128))).toBe(0);
    expect(rmsLevel(new Uint8Array(64).fill(255))).toBeGreaterThan(0.9);
  });

  it("ends an utterance after trailing silence", () => {
    const vad = new VoiceActivityDetector();
    expect(vad.update(0.2, 0)).toBe(false);
    expect(vad.update(0.2, 500)).toBe(false);
    expect(vad.update(0.0, 500 + DEFAULT_VAD.silenceMs - 1)).toBe(false);
    expect(vad.update(0.0, 500 + DEFAULT_VAD.silenceMs)).toBe(true);
    expect(vad.heardSpeech).toBe(true);
  });

  it("gives up when nobody speaks, and caps long utterances", () => {
    const quiet = new VoiceActivityDetector();
    expect(quiet.update(0.001, 0)).toBe(false);
    expect(quiet.update(0.001, DEFAULT_VAD.noSpeechMs)).toBe(true);
    expect(quiet.heardSpeech).toBe(false);
    const long = new VoiceActivityDetector();
    long.update(0.5, 0);
    expect(long.update(0.5, DEFAULT_VAD.maxMs)).toBe(true);
  });
});

describe("format", () => {
  it("formats rates, uptime and durations", () => {
    expect(formatRate(512)).toBe("512 B/s");
    expect(formatRate(1536)).toBe("1.5 KB/s");
    expect(formatRate(50 * 1024 * 1024)).toBe("50 MB/s");
    expect(formatUptime(90)).toBe("1m");
    expect(formatUptime(3 * 3600 + 120)).toBe("3h 2m");
    expect(formatUptime(2 * 86_400 + 3600)).toBe("2d 1h");
    expect(formatDuration(250)).toBe("250 ms");
    expect(formatDuration(2500)).toBe("2.5 s");
    expect(titleCase("credential_store")).toBe("Credential Store");
  });
});

describe("derivePhase", () => {
  const base = { backend: "idle" as const, listening: false, transcribing: false, speaking: false };
  it("prioritises the microphone, then the backend, then playback", () => {
    expect(derivePhase(base)).toBe("idle");
    expect(derivePhase({ ...base, speaking: true })).toBe("speaking");
    expect(derivePhase({ ...base, speaking: true, backend: "executing" })).toBe("executing");
    expect(derivePhase({ ...base, backend: "thinking", listening: true })).toBe("listening");
    expect(derivePhase({ ...base, transcribing: true })).toBe("transcribing");
  });
});
