/** Microphone capture: push-to-talk recording, voice-activity detection, WAV encoding. */

export const TARGET_SAMPLE_RATE = 16_000;

/** Encode mono float samples as 16-bit PCM WAV. */
export function encodeWav(samples: Float32Array, sampleRate: number): ArrayBuffer {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const ascii = (offset: number, text: string) => {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i));
  };
  ascii(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  ascii(8, "WAVE");
  ascii(12, "fmt ");
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // format: PCM
  view.setUint16(22, 1, true); // channels
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  ascii(36, "data");
  view.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buffer;
}

/** Root-mean-square level of a block of byte time-domain samples (0..1). */
export function rmsLevel(bytes: Uint8Array): number {
  let sum = 0;
  for (let i = 0; i < bytes.length; i++) {
    const v = (bytes[i] - 128) / 128;
    sum += v * v;
  }
  return Math.sqrt(sum / Math.max(bytes.length, 1));
}

export interface VadOptions {
  /** Level above which a frame counts as speech. */
  threshold: number;
  /** Silence after speech that ends the utterance. */
  silenceMs: number;
  /** Give up if nobody speaks for this long. */
  noSpeechMs: number;
  /** Hard cap on one utterance. */
  maxMs: number;
}

export const DEFAULT_VAD: VadOptions = {
  threshold: 0.035,
  silenceMs: 1100,
  noSpeechMs: 6000,
  maxMs: 45_000,
};

/**
 * Energy-based end-of-speech detector. Fed one level per frame; returns true
 * once the utterance should end. Pure, so it can be unit-tested.
 */
export class VoiceActivityDetector {
  private startedAt: number | null = null;
  private spokeAt: number | null = null;
  heardSpeech = false;

  constructor(private options: VadOptions = DEFAULT_VAD) {}

  update(level: number, now: number): boolean {
    this.startedAt ??= now;
    if (level >= this.options.threshold) {
      this.heardSpeech = true;
      this.spokeAt = now;
    }
    if (now - this.startedAt >= this.options.maxMs) return true;
    if (!this.heardSpeech) return now - this.startedAt >= this.options.noSpeechMs;
    return now - (this.spokeAt ?? now) >= this.options.silenceMs;
  }
}

export interface Recording {
  wav: Blob;
  heardSpeech: boolean;
  durationMs: number;
}

export class MicRecorder {
  private stream: MediaStream | null = null;
  private context: AudioContext | null = null;
  private recorder: MediaRecorder | null = null;
  private chunks: Blob[] = [];
  private timer: number | null = null;
  private vad = new VoiceActivityDetector();
  private startedAt = 0;
  analyser: AnalyserNode | null = null;

  get active(): boolean {
    return this.recorder !== null;
  }

  /**
   * Start capturing. `onAutoStop` fires when the speaker goes quiet; pass
   * `handsFree: false` for hold-to-talk, where only the user ends the clip.
   */
  async start(onAutoStop: () => void, handsFree = true): Promise<void> {
    if (this.active) return;
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
    this.context = new AudioContext();
    this.analyser = this.context.createAnalyser();
    this.analyser.fftSize = 1024;
    this.context.createMediaStreamSource(this.stream).connect(this.analyser);

    this.chunks = [];
    this.recorder = new MediaRecorder(this.stream);
    this.recorder.ondataavailable = (e) => e.data.size && this.chunks.push(e.data);
    this.recorder.start();
    this.startedAt = performance.now();

    this.vad = new VoiceActivityDetector();
    const frame = new Uint8Array(this.analyser.fftSize);
    this.timer = window.setInterval(() => {
      if (!this.analyser) return;
      this.analyser.getByteTimeDomainData(frame);
      if (this.vad.update(rmsLevel(frame), performance.now()) && handsFree) onAutoStop();
    }, 50);
  }

  /** Stop and return the clip as 16 kHz mono WAV. */
  async stop(): Promise<Recording | null> {
    const recorder = this.recorder;
    if (!recorder) return null;
    this.recorder = null;
    if (this.timer !== null) window.clearInterval(this.timer);
    this.timer = null;

    const stopped = new Promise<void>((resolve) => (recorder.onstop = () => resolve()));
    recorder.stop();
    await stopped;
    const durationMs = performance.now() - this.startedAt;
    const encoded = new Blob(this.chunks, { type: recorder.mimeType });
    const heardSpeech = this.vad.heardSpeech;
    const context = this.context;
    this.release();
    if (!context || encoded.size === 0) return null;
    try {
      const decoded = await context.decodeAudioData(await encoded.arrayBuffer());
      const samples = await resample(decoded, TARGET_SAMPLE_RATE);
      const wav = new Blob([encodeWav(samples, TARGET_SAMPLE_RATE)], { type: "audio/wav" });
      return { wav, heardSpeech, durationMs };
    } finally {
      void context.close();
    }
  }

  /** Abandon the clip (privacy: the microphone is released immediately). */
  cancel(): void {
    if (this.timer !== null) window.clearInterval(this.timer);
    this.timer = null;
    if (this.recorder && this.recorder.state !== "inactive") this.recorder.stop();
    this.recorder = null;
    void this.context?.close();
    this.release();
  }

  private release(): void {
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
    this.analyser = null;
    this.context = null;
  }
}

async function resample(buffer: AudioBuffer, rate: number): Promise<Float32Array> {
  const length = Math.max(1, Math.ceil(buffer.duration * rate));
  const offline = new OfflineAudioContext(1, length, rate);
  const source = offline.createBufferSource();
  source.buffer = buffer;
  source.connect(offline.destination);
  source.start();
  return (await offline.startRendering()).getChannelData(0);
}
