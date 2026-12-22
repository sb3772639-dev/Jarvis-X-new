"use client";

/** WebSocket live status (spec §17) — real-time pushes, polling nahi.
 *
 * - Connects to {API_BASE}/ws?token=... (same localStorage token store
 *   the REST client uses — WS cannot set Authorization headers).
 * - Auto-reconnect with capped backoff (1s -> 15s); token bhi har
 *   reconnect par fresh read hota hai (login ke baad apne aap jud jata).
 * - Har frame JSON ho to onEvent ko milta hai; hello/pong bhi "last"
 *   me dikhte hain taake UI live-ness honestly dikha sake.
 */
import { useEffect, useRef, useState } from "react";
import { API_BASE, tokens } from "@/lib/api";

export type LiveEvent = { type: string; [k: string]: unknown };

export function useLiveStatus(onEvent?: (e: LiveEvent) => void): {
  connected: boolean;
  last: LiveEvent | null;
} {
  const [connected, setConnected] = useState(false);
  const [last, setLast] = useState<LiveEvent | null>(null);
  const cb = useRef(onEvent);
  useEffect(() => {
    cb.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let stopped = false;
    let delay = 1000;

    function connect() {
      if (stopped) return;
      const token = tokens.access;
      if (!token) {
        // abhi login nahi — phir bhi retry taa ke login ke turant baad
        // live channel khul jaye (yahan koi pretend nahi karta).
        window.setTimeout(connect, 3000);
        return;
      }
      const wsUrl =
        API_BASE.replace(/^http/, "ws") +
        `/ws?token=${encodeURIComponent(token)}`;
      try {
        socket = new WebSocket(wsUrl);
      } catch {
        window.setTimeout(connect, delay);
        return;
      }
      socket.onopen = () => {
        setConnected(true);
        delay = 1000;
      };
      socket.onmessage = (m) => {
        try {
          const ev = JSON.parse(m.data) as LiveEvent;
          setLast(ev);
          cb.current?.(ev);
        } catch {
          /* non-JSON frame — ignore, koi crash nahi */
        }
      };
      socket.onclose = () => {
        setConnected(false);
        if (stopped) return;
        window.setTimeout(connect, delay);
        delay = Math.min(delay * 2, 15000);
      };
      socket.onerror = () => {
        socket?.close(); // onclose khud retry schedule karega
      };
    }

    connect();
    return () => {
      stopped = true;
      socket?.close();
    };
  }, []);

  return { connected, last };
}
