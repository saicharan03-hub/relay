import { useEffect, useRef, useState } from "react";
import type { Job } from "../lib/types";

export type LiveState = "connecting" | "live" | "reconnecting";

/**
 * WebSocket with automatic reconnection (exponential backoff + full jitter, the same idea the server uses for retries).
 * The handler lives in a ref so a reconnect never depends on component re-renders.
 */
export function useLive(token: string | null, onJob: (job: Job) => void): LiveState {
  const [state, setState] = useState<LiveState>("connecting");
  const handler = useRef(onJob);
  handler.current = onJob;

  useEffect(() => {
    if (!token) return;
    let ws: WebSocket | null = null;
    let closedByUs = false;
    let attempt = 0;
    let timer: number | undefined;
    let ping: number | undefined;

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(token)}`);
      ws.onopen = () => { attempt = 0; setState("live"); ping = window.setInterval(() => ws?.readyState === 1 && ws.send("ping"), 20000); };
      ws.onmessage = (e) => {
        const msg = JSON.parse(e.data);
        if (msg.type === "job") handler.current(msg.job as Job);
      };
      ws.onclose = () => {
        window.clearInterval(ping);
        if (closedByUs) return;
        setState("reconnecting");
        const delay = Math.random() * Math.min(15000, 500 * 2 ** attempt++);
        timer = window.setTimeout(connect, Math.max(400, delay));
      };
    };
    connect();
    return () => { closedByUs = true; window.clearTimeout(timer); window.clearInterval(ping); ws?.close(); };
  }, [token]);

  return state;
}
