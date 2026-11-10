/** Speech output: sentence-level streaming, a playback queue and instant interruption. */

import type { Api } from "./api";

/**
 * Splits a token stream into speakable sentences so playback can begin while
 * the model is still writing.
 */
export class SentenceBuffer {
  private pending = "";

  push(delta: string): string[] {
    this.pending += delta;
    const out: string[] = [];
    // A sentence ends at . ! ? (or the Devanagari danda) followed by whitespace, or at a blank line.
    const boundary = /([.!?।]["')\]]?)(\s+)|(\n{2,})/g;
    let start = 0;
    let match: RegExpExecArray | null;
    while ((match = boundary.exec(this.pending)) !== null) {
      const end = match.index + (match[1]?.length ?? 0);
      const sentence = this.pending.slice(start, end).trim();
      // Avoid breaking on abbreviations and decimals such as "e.g." or "3.5".
      if (sentence.length < 12 && !match[3]) continue;
      if (sentence) out.push(sentence);
      start = boundary.lastIndex;
    }
    this.pending = this.pending.slice(start);
    return out;
  }

  flush(): string[] {
    const rest = this.pending.trim();
    this.pending = "";
    return rest ? [rest] : [];
  }
}

/** Text as it should be spoken: no markdown, URLs shortened to their host. */
export function speakable(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " code omitted ")
    .replace(/https?:\/\/(?:www\.)?([^/\s)]+)[^\s)]*/g, "$1")
    .replace(/[*_`#>]+/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

type Listener = (speaking: boolean) => void;

export class Speaker {
  private queue: string[] = [];
  private playing = false;
  private generation = 0;
  private context: AudioContext | null = null;
  private source: AudioBufferSourceNode | null = null;
  private serverVoice = true;
  private listeners = new Set<Listener>();
  analyser: AnalyserNode | null = null;
  enabled = true;

  constructor(private api: Api) {}

  /** `false` when the backend reported that only the built-in voice exists. */
  setServerVoice(available: boolean): void {
    this.serverVoice = available;
  }

  onChange(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  get speaking(): boolean {
    return this.playing;
  }

  say(text: string): void {
    const clean = speakable(text);
    if (!this.enabled || !clean) return;
    this.queue.push(clean);
    if (!this.playing) void this.drain();
  }

  /** Barge-in: silence immediately and drop everything queued. */
  stop(): void {
    this.generation++;
    this.queue = [];
    try {
      this.source?.stop();
    } catch {
      /* already stopped */
    }
    this.source = null;
    window.speechSynthesis?.cancel();
    this.setPlaying(false);
  }

  private setPlaying(value: boolean): void {
    if (this.playing === value) return;
    this.playing = value;
    this.listeners.forEach((l) => l(value));
  }

  private async drain(): Promise<void> {
    const generation = this.generation;
    this.setPlaying(true);
    while (this.queue.length && generation === this.generation) {
      const text = this.queue.shift()!;
      try {
        if (this.serverVoice) await this.playServer(text, generation);
        else await this.playBuiltIn(text);
      } catch {
        // Server voice failed (not configured or offline): use the built-in one from now on.
        this.serverVoice = false;
        if (generation === this.generation) await this.playBuiltIn(text).catch(() => undefined);
      }
    }
    if (generation === this.generation) this.setPlaying(false);
  }

  private async playServer(text: string, generation: number): Promise<void> {
    const data = await this.api.speak(text);
    if (generation !== this.generation) return;
    this.context ??= new AudioContext();
    if (this.context.state === "suspended") await this.context.resume();
    if (!this.analyser) {
      this.analyser = this.context.createAnalyser();
      this.analyser.fftSize = 1024;
      this.analyser.connect(this.context.destination);
    }
    const buffer = await this.context.decodeAudioData(data);
    if (generation !== this.generation) return;
    await new Promise<void>((resolve) => {
      const source = this.context!.createBufferSource();
      source.buffer = buffer;
      source.connect(this.analyser!);
      source.onended = () => resolve();
      this.source = source;
      source.start();
    });
  }

  private playBuiltIn(text: string): Promise<void> {
    return new Promise((resolve, reject) => {
      const synth = window.speechSynthesis;
      if (!synth) return reject(new Error("No speech synthesis available"));
      const utterance = new SpeechSynthesisUtterance(text);
      const voice = pickVoice(synth.getVoices());
      if (voice) utterance.voice = voice;
      utterance.rate = 1.03;
      utterance.pitch = 0.92;
      utterance.onend = () => resolve();
      utterance.onerror = () => resolve();
      synth.speak(utterance);
    });
  }
}

/** Prefer a natural-sounding English voice from whatever the OS provides. */
export function pickVoice(voices: SpeechSynthesisVoice[]): SpeechSynthesisVoice | undefined {
  const english = voices.filter((v) => v.lang.toLowerCase().startsWith("en"));
  const preferred = [/natural/i, /online/i, /ryan|guy|george|daniel|david/i, /en-gb/i];
  for (const pattern of preferred) {
    const hit = english.find((v) => pattern.test(v.name) || pattern.test(v.lang));
    if (hit) return hit;
  }
  return english[0] ?? voices[0];
}
