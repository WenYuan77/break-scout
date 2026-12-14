import type { AppConfig, EvalResults, LevelId, MissionId, Stats } from "./types";

export class ApiError extends Error {
  code: string;
  constructor(code: string, message: string) {
    super(message);
    this.code = code;
  }
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) throw new ApiError("http", `Request failed (${response.status})`);
  return response.json() as Promise<T>;
}

export const fetchConfig = () => getJson<AppConfig>("/api/config");
export const fetchStats = () => getJson<Stats>("/api/stats");
export const fetchEvals = () => getJson<EvalResults>("/api/evals");

export interface ChatParams {
  sessionId: string;
  conversationId: string | null;
  message: string;
  level: LevelId;
  mission: MissionId;
  lang: string;
}

/**
 * Sends one turn and invokes `onEvent` for every server-sent event.
 * The endpoint is a POST, so this reads the stream by hand rather than
 * using EventSource (which only supports GET).
 */
export async function streamChat(
  params: ChatParams,
  onEvent: (event: string, data: any) => void,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "content-type": "application/json" },
    signal,
    body: JSON.stringify({
      session_id: params.sessionId,
      conversation_id: params.conversationId,
      message: params.message,
      level: params.level,
      mission: params.mission,
      lang: params.lang,
    }),
  });

  if (!response.ok || !response.body) {
    let code = "http";
    let message = "The server could not take that message.";
    try {
      const detail = await response.json();
      code = detail.code ?? code;
      message = detail.message ?? message;
    } catch {
      /* keep defaults */
    }
    throw new ApiError(code, message);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      let event = "message";
      let data = "";
      for (const line of frame.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) onEvent(event, JSON.parse(data));
      boundary = buffer.indexOf("\n\n");
    }
  }
}
