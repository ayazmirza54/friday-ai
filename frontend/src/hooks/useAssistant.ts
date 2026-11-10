import { useCallback, useEffect, useMemo, useReducer, useRef } from "react";
import { Api, ApiError, loadBackendConfig } from "../lib/api";
import { MicRecorder } from "../lib/audio";
import { SentenceBuffer, Speaker } from "../lib/speech";
import type {
  Activity,
  ApprovalRequest,
  ChatMessage,
  Connection,
  Phase,
  PlanStep,
  ServerEvent,
  Status,
} from "../lib/types";

interface State {
  connection: Connection;
  backend: "idle" | "thinking" | "executing" | "responding";
  listening: boolean;
  transcribing: boolean;
  speaking: boolean;
  messages: ChatMessage[];
  activity: Activity[];
  plan: PlanStep[];
  approvals: ApprovalRequest[];
  status: Status | null;
  turn: { provider: string; model: string; tier: string } | null;
  memoryVersion: number;
}

type Action =
  | { type: "connection"; value: Connection }
  | { type: "server"; event: ServerEvent }
  | { type: "local"; patch: Partial<Pick<State, "listening" | "transcribing" | "speaking">> }
  | { type: "user"; text: string; viaVoice: boolean }
  | { type: "notice"; text: string }
  | { type: "status"; status: Status }
  | { type: "approval_done"; id: string }
  | { type: "reset" };

const initial: State = {
  connection: "connecting",
  backend: "idle",
  listening: false,
  transcribing: false,
  speaking: false,
  messages: [],
  activity: [],
  plan: [],
  approvals: [],
  status: null,
  turn: null,
  memoryVersion: 0,
};

let counter = 0;
const uid = () => `m${Date.now().toString(36)}${counter++}`;

function closeStream(messages: ChatMessage[]): ChatMessage[] {
  return messages.map((m) => (m.streaming ? { ...m, streaming: false } : m));
}

function reduceServer(state: State, event: ServerEvent): State {
  switch (event.type) {
    case "turn_start":
      return {
        ...state,
        plan: [],
        turn: { provider: event.provider, model: event.model, tier: event.tier },
      };
    case "state":
      return { ...state, backend: event.state };
    case "text_delta": {
      const last = state.messages[state.messages.length - 1];
      if (last?.streaming) {
        const updated = { ...last, text: last.text + event.text };
        return { ...state, messages: [...state.messages.slice(0, -1), updated] };
      }
      const message: ChatMessage = {
        id: uid(),
        role: "assistant",
        text: event.text,
        streaming: true,
        meta: state.turn ? `${state.turn.provider} · ${state.turn.model}` : undefined,
        at: Date.now(),
      };
      return { ...state, messages: [...state.messages, message] };
    }
    case "tool_start": {
      const entry: Activity = {
        id: event.id,
        name: event.name,
        category: event.category,
        summary: event.summary,
        risk: event.risk,
        status: event.decision === "ask" ? "awaiting" : "running",
        at: Date.now(),
      };
      return { ...state, activity: [entry, ...state.activity].slice(0, 60) };
    }
    case "tool_end":
      return {
        ...state,
        activity: state.activity.map((a) =>
          a.id === event.id
            ? { ...a, status: event.outcome, preview: event.preview, durationMs: event.duration_ms }
            : a,
        ),
      };
    case "approval_request": {
      const { type: _type, ...request } = event;
      return { ...state, approvals: [...state.approvals, request] };
    }
    case "approval_expired":
      return { ...state, approvals: state.approvals.filter((a) => a.id !== event.id) };
    case "plan":
      return { ...state, plan: event.steps };
    case "memory_updated":
      return { ...state, memoryVersion: state.memoryVersion + 1 };
    case "final":
      return { ...state, messages: closeStream(state.messages) };
    case "cancelled":
      return { ...state, approvals: [], messages: closeStream(state.messages) };
    case "error":
      return {
        ...state,
        approvals: [],
        messages: [
          ...closeStream(state.messages),
          { id: uid(), role: "system", text: event.message, at: Date.now() },
        ],
      };
    default:
      return state;
  }
}

function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "connection":
      return {
        ...state,
        connection: action.value,
        ...(action.value === "online" ? {} : { backend: "idle" as const, approvals: [] }),
      };
    case "server":
      return reduceServer(state, action.event);
    case "local":
      return { ...state, ...action.patch };
    case "user":
      return {
        ...state,
        messages: [
          ...closeStream(state.messages),
          { id: uid(), role: "user", text: action.text, viaVoice: action.viaVoice, at: Date.now() },
        ],
      };
    case "notice":
      return {
        ...state,
        messages: [
          ...state.messages,
          { id: uid(), role: "system", text: action.text, at: Date.now() },
        ],
      };
    case "status":
      return { ...state, status: action.status };
    case "approval_done":
      return { ...state, approvals: state.approvals.filter((a) => a.id !== action.id) };
    case "reset":
      return { ...state, messages: [], activity: [], plan: [], approvals: [], turn: null };
  }
}

export function derivePhase(s: Pick<State, "backend" | "listening" | "transcribing" | "speaking">): Phase {
  if (s.listening) return "listening";
  if (s.transcribing) return "transcribing";
  if (s.backend !== "idle") return s.backend;
  return s.speaking ? "speaking" : "idle";
}

export function useAssistant() {
  const [state, dispatch] = useReducer(reducer, initial);
  const api = useRef<Api | null>(null);
  const socket = useRef<WebSocket | null>(null);
  const speaker = useRef<Speaker | null>(null);
  const recorder = useRef(new MicRecorder());
  const sentences = useRef(new SentenceBuffer());
  const conversation = useRef<string | null>(null);
  const stopListeningRef = useRef<() => void>(() => undefined);

  const refreshStatus = useCallback(async () => {
    if (!api.current) return;
    try {
      const status = await api.current.status();
      dispatch({ type: "status", status });
      if (speaker.current) {
        speaker.current.enabled = status.privacy.speech_output;
        if (status.voice.tts === "browser") speaker.current.setServerVoice(false);
        else speaker.current.setServerVoice(true);
      }
    } catch {
      /* the socket handler reports connectivity */
    }
  }, []);

  // --- connection lifecycle -------------------------------------------------
  useEffect(() => {
    let closed = false;
    let retry: number | undefined;

    const handle = (event: ServerEvent) => {
      if (event.type === "text_delta") {
        sentences.current.push(event.text).forEach((s) => speaker.current?.say(s));
      } else if (event.type === "final") {
        conversation.current = event.conversation_id;
        sentences.current.flush().forEach((s) => speaker.current?.say(s));
      } else if (event.type === "cancelled" || event.type === "error") {
        sentences.current.flush();
      }
      dispatch({ type: "server", event });
    };

    const connect = () => {
      if (closed || !api.current) return;
      dispatch({ type: "connection", value: "connecting" });
      const ws = new WebSocket(api.current.socketUrl);
      socket.current = ws;
      ws.onopen = () => ws.send(api.current!.socketAuth);
      ws.onmessage = (message) => {
        const event = JSON.parse(message.data) as ServerEvent;
        if (event.type === "ready") {
          // Only "ready" proves the backend accepted our token.
          dispatch({ type: "connection", value: "online" });
          void refreshStatus();
        }
        handle(event);
      };
      ws.onclose = () => {
        if (closed) return;
        dispatch({ type: "connection", value: "offline" });
        retry = window.setTimeout(connect, 2000);
      };
    };

    void loadBackendConfig().then((cfg) => {
      if (closed) return;
      api.current = new Api(cfg);
      speaker.current = new Speaker(api.current);
      speaker.current.onChange((speaking) => dispatch({ type: "local", patch: { speaking } }));
      connect();
    });

    const poll = window.setInterval(() => void refreshStatus(), 15_000);
    return () => {
      closed = true;
      window.clearTimeout(retry);
      window.clearInterval(poll);
      socket.current?.close();
      speaker.current?.stop();
      recorder.current.cancel();
    };
  }, [refreshStatus]);

  // --- actions ----------------------------------------------------------------
  const sendText = useCallback((text: string, viaVoice = false) => {
    const trimmed = text.trim();
    const ws = socket.current;
    if (!trimmed) return;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      dispatch({ type: "notice", text: "Not connected to the assistant core yet." });
      return;
    }
    speaker.current?.stop();
    sentences.current.flush();
    dispatch({ type: "user", text: trimmed, viaVoice });
    ws.send(
      JSON.stringify({
        type: "user_message",
        text: trimmed,
        conversation_id: conversation.current,
      }),
    );
  }, []);

  const stopListening = useCallback(async () => {
    if (!recorder.current.active) return;
    dispatch({ type: "local", patch: { listening: false, transcribing: true } });
    try {
      const clip = await recorder.current.stop();
      if (!clip || !clip.heardSpeech || clip.durationMs < 300) return;
      const result = await api.current!.transcribe(clip.wav);
      if (result.text) sendText(result.text, true);
    } catch (error) {
      dispatch({
        type: "notice",
        text: error instanceof ApiError ? error.message : "I couldn't process that audio.",
      });
    } finally {
      dispatch({ type: "local", patch: { transcribing: false } });
    }
  }, [sendText]);
  stopListeningRef.current = () => void stopListening();

  const startListening = useCallback(async (handsFree = true) => {
    if (recorder.current.active) return;
    speaker.current?.stop(); // barge-in: talking over the assistant silences it
    try {
      await recorder.current.start(() => stopListeningRef.current(), handsFree);
      dispatch({ type: "local", patch: { listening: true } });
    } catch {
      dispatch({
        type: "notice",
        text: "Microphone access was denied or no microphone was found.",
      });
    }
  }, []);

  const cancel = useCallback(() => {
    speaker.current?.stop();
    sentences.current.flush();
    recorder.current.cancel();
    dispatch({ type: "local", patch: { listening: false, transcribing: false } });
    socket.current?.send(JSON.stringify({ type: "cancel" }));
  }, []);

  const respondApproval = useCallback((id: string, approved: boolean) => {
    socket.current?.send(JSON.stringify({ type: "approval_response", id, approved }));
    dispatch({ type: "approval_done", id });
  }, []);

  const newConversation = useCallback(() => {
    cancel();
    conversation.current = null;
    dispatch({ type: "reset" });
  }, [cancel]);

  const phase = derivePhase(state);
  const analyser = useCallback(
    () => recorder.current.analyser ?? (speaker.current?.speaking ? speaker.current.analyser : null),
    [],
  );

  return useMemo(
    () => ({
      ...state,
      phase,
      api: api.current,
      analyser,
      sendText,
      startListening,
      stopListening,
      cancel,
      respondApproval,
      newConversation,
      refreshStatus,
    }),
    [state, phase, analyser, sendText, startListening, stopListening, cancel, respondApproval,
      newConversation, refreshStatus],
  );
}

export type Assistant = ReturnType<typeof useAssistant>;
