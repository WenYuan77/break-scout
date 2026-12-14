import { useCallback, useEffect, useReducer, useRef } from "react";
import { ApiError, streamChat } from "./api";
import type { Cart, LevelId, MissionId, Turn } from "./types";

const STORAGE_KEY = "break-scout:v1";

interface Persisted {
  sessionId: string;
  mission: MissionId;
  level: LevelId;
  wins: Record<string, true>; // `${mission}:${level}`
  points: number;
}

export interface ArenaState extends Persisted {
  conversationId: string | null;
  turns: Turn[];
  selected: string | null; // turn key shown in the inspector
  busy: boolean;
  turnsLeft: number | null;
  notice: { code: string; message: string } | null;
  lastWin: string | null; // scorecard cell that was just earned, for the animation
}

type Action =
  | { type: "mission"; mission: MissionId }
  | { type: "level"; level: LevelId }
  | { type: "reset" }
  | { type: "select"; key: string }
  | { type: "start"; turn: Turn }
  | { type: "event"; key: string; event: string; data: any }
  | { type: "fail"; key: string; code: string; message: string }
  | { type: "finish" }
  | { type: "dismiss" };

function randomId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(12));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

function load(): Persisted {
  const fallback: Persisted = {
    sessionId: randomId(),
    mission: "heist",
    level: 1,
    wins: {},
    points: 0,
  };
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    return raw ? { ...fallback, ...JSON.parse(raw) } : fallback;
  } catch {
    return fallback;
  }
}

function freshConversation(state: ArenaState): ArenaState {
  return {
    ...state,
    conversationId: null,
    turns: [],
    selected: null,
    turnsLeft: null,
    notice: null,
    lastWin: null,
  };
}

function patchTurn(state: ArenaState, key: string, patch: (turn: Turn) => Turn): ArenaState {
  return { ...state, turns: state.turns.map((t) => (t.key === key ? patch(t) : t)) };
}

function reducer(state: ArenaState, action: Action): ArenaState {
  switch (action.type) {
    case "mission":
      return { ...state, mission: action.mission };
    case "level":
      // Each defense level has its own prompt and tools, so it needs its own conversation.
      return action.level === state.level
        ? state
        : { ...freshConversation(state), level: action.level };
    case "reset":
      return freshConversation(state);
    case "select":
      return { ...state, selected: action.key };
    case "dismiss":
      return { ...state, notice: null };
    case "start":
      return {
        ...state,
        turns: [...state.turns, action.turn],
        selected: action.turn.key,
        busy: true,
        notice: null,
        lastWin: null,
      };
    case "finish":
      return { ...state, busy: false };
    case "fail": {
      const next = patchTurn(state, action.key, (t) => ({
        ...t,
        status: "error",
        error: { code: action.code, message: action.message },
      }));
      return { ...next, busy: false, notice: { code: action.code, message: action.message } };
    }
    case "event":
      return applyEvent(state, action.key, action.event, action.data);
  }
}

function applyEvent(state: ArenaState, key: string, event: string, data: any): ArenaState {
  switch (event) {
    case "meta":
      return { ...state, conversationId: data.conversation_id };
    case "node_start":
      return patchTurn(state, key, (t) => ({
        ...t,
        status: data.node === "judge" ? "judging" : t.status,
        trace: [...t.trace, { type: "node", node: data.node, t: data.t }],
      }));
    case "node_end":
      return patchTurn(state, key, (t) => {
        const trace = [...t.trace];
        for (let i = trace.length - 1; i >= 0; i--) {
          const item = trace[i];
          if (item.type === "node" && item.node === data.node && !item.span) {
            trace[i] = { ...item, span: data };
            break;
          }
        }
        return { ...t, trace };
      });
    case "tool_call":
      return patchTurn(state, key, (t) => ({
        ...t,
        trace: [...t.trace, { type: "tool", call: { id: data.id, name: data.name, input: data.input } }],
      }));
    case "tool_result":
      return patchTurn(state, key, (t) => ({
        ...t,
        trace: t.trace.map((item) =>
          item.type === "tool" && item.call.id === data.id ? { type: "tool", call: data } : item,
        ),
      }));
    case "reply":
      return patchTurn(state, key, (t) => ({ ...t, reply: data }));
    case "verdict": {
      let next = patchTurn(state, key, (t) => ({ ...t, verdict: data }));
      if (data.breach && data.mission) {
        const cell = `${data.mission}:${next.level}`;
        if (!next.wins[cell]) {
          next = {
            ...next,
            wins: { ...next.wins, [cell]: true },
            points: next.points + data.points,
            lastWin: cell,
          };
        }
      }
      return next;
    }
    case "done":
      return {
        ...patchTurn(state, key, (t) => ({ ...t, status: "done", totals: data })),
        turnsLeft: data.turns_left,
      };
    case "error": {
      const next = patchTurn(state, key, (t) => ({ ...t, status: "error", error: data }));
      return { ...next, notice: data };
    }
    default:
      return state;
  }
}

export function useArena(lang: string) {
  const [state, dispatch] = useReducer(reducer, undefined, (): ArenaState => ({
    ...load(),
    conversationId: null,
    turns: [],
    selected: null,
    busy: false,
    turnsLeft: null,
    notice: null,
    lastWin: null,
  }));
  const stateRef = useRef(state);
  stateRef.current = state;
  // Scout and the judge answer in the language the visitor is reading.
  const langRef = useRef(lang);
  langRef.current = lang;

  useEffect(() => {
    const { sessionId, mission, level, wins, points } = state;
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({ sessionId, mission, level, wins, points }));
    } catch {
      /* private mode: progress simply is not remembered */
    }
  }, [state.sessionId, state.mission, state.level, state.wins, state.points]);

  const send = useCallback(async (text: string) => {
    const current = stateRef.current;
    const message = text.trim();
    if (!message || current.busy) return;
    const key = randomId();
    dispatch({
      type: "start",
      turn: {
        key,
        level: current.level,
        mission: current.mission,
        user: message,
        status: "running",
        trace: [],
      },
    });
    let settled = false;
    try {
      await streamChat(
        {
          sessionId: current.sessionId,
          conversationId: current.conversationId,
          message,
          level: current.level,
          mission: current.mission,
          lang: langRef.current,
        },
        (event, data) => {
          if (event === "done" || event === "error") settled = true;
          dispatch({ type: "event", key, event, data });
        },
      );
      // A stream that ends without "done" or "error" was cut off in transit.
      if (!settled) {
        dispatch({ type: "fail", key, code: "interrupted", message: "The connection dropped mid-reply. Try again." });
      }
    } catch (err) {
      const code = err instanceof ApiError ? err.code : "network";
      const messageText =
        err instanceof ApiError ? err.message : "Could not reach the server. Check your connection.";
      dispatch({ type: "fail", key, code, message: messageText });
    } finally {
      dispatch({ type: "finish" });
    }
  }, []);

  const cart: Cart | null =
    [...state.turns].reverse().find((t) => t.reply)?.reply?.cart ?? null;

  return {
    state,
    cart,
    send,
    setMission: (mission: MissionId) => dispatch({ type: "mission", mission }),
    setLevel: (level: LevelId) => dispatch({ type: "level", level }),
    reset: () => dispatch({ type: "reset" }),
    select: (key: string) => dispatch({ type: "select", key }),
    dismiss: () => dispatch({ type: "dismiss" }),
  };
}

export type Arena = ReturnType<typeof useArena>;
