import { useCallback, useEffect, useRef, useState } from "react";
import { getWsUrl } from "../lib/config";

export interface UseWebSocketOptions {
  onJson: (event: Record<string, unknown>) => void;
  onAudioFrame: (pcm24k: ArrayBuffer) => void;
  onScreenFrame: (url: string) => void;
}

const BIN_AUDIO_PCM_24K = 0x01;
const BIN_SCREEN_JPEG = 0x02;

export function useWebSocket({ onJson, onAudioFrame, onScreenFrame }: UseWebSocketOptions) {
  const [connected, setConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const heartbeatTimerRef = useRef<number | null>(null);
  const lastObjectUrlRef = useRef<string | null>(null);
  const unmountedRef = useRef(false);

  const callbacksRef = useRef({ onJson, onAudioFrame, onScreenFrame });
  callbacksRef.current = { onJson, onAudioFrame, onScreenFrame };

  const connect = useCallback(() => {
    if (unmountedRef.current) return;
    if (wsRef.current && (wsRef.current.readyState === WebSocket.OPEN || wsRef.current.readyState === WebSocket.CONNECTING)) {
      return;
    }

    const ws = new WebSocket(getWsUrl());
    ws.binaryType = "arraybuffer";
    wsRef.current = ws;

    ws.onopen = () => {
      if (unmountedRef.current) {
        ws.close();
        return;
      }
      setConnected(true);
      if (heartbeatTimerRef.current !== null) {
        window.clearInterval(heartbeatTimerRef.current);
      }
      heartbeatTimerRef.current = window.setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: "ping" }));
        }
      }, 20000);
    };

    ws.onmessage = (event: MessageEvent) => {
      if (typeof event.data === "string") {
        try {
          const parsed = JSON.parse(event.data) as Record<string, unknown>;
          callbacksRef.current.onJson(parsed);
        } catch {
          // ignore malformed payload
        }
        return;
      }

      if (event.data instanceof ArrayBuffer && event.data.byteLength > 1) {
        const view = new Uint8Array(event.data);
        const tag = view[0];
        const payload = event.data.slice(1);
        if (tag === BIN_AUDIO_PCM_24K) {
          callbacksRef.current.onAudioFrame(payload);
        } else if (tag === BIN_SCREEN_JPEG) {
          const blob = new Blob([payload], { type: "image/jpeg" });
          const nextUrl = URL.createObjectURL(blob);
          const prevUrl = lastObjectUrlRef.current;
          lastObjectUrlRef.current = nextUrl;
          callbacksRef.current.onScreenFrame(nextUrl);
          if (prevUrl) {
            // Revoke previous frame after a short tick so <img> finishes swapping cleanly
            window.setTimeout(() => URL.revokeObjectURL(prevUrl), 250);
          }
        }
      }
    };

    ws.onclose = () => {
      setConnected(false);
      if (heartbeatTimerRef.current !== null) {
        window.clearInterval(heartbeatTimerRef.current);
        heartbeatTimerRef.current = null;
      }
      if (!unmountedRef.current) {
        reconnectTimerRef.current = window.setTimeout(connect, 1800);
      }
    };

    ws.onerror = () => {
      // onclose handles reconnect cleanly
    };
  }, []);

  useEffect(() => {
    unmountedRef.current = false;
    connect();
    return () => {
      unmountedRef.current = true;
      if (reconnectTimerRef.current !== null) {
        window.clearTimeout(reconnectTimerRef.current);
      }
      if (heartbeatTimerRef.current !== null) {
        window.clearInterval(heartbeatTimerRef.current);
      }
      if (lastObjectUrlRef.current) {
        URL.revokeObjectURL(lastObjectUrlRef.current);
        lastObjectUrlRef.current = null;
      }
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [connect]);

  const sendJson = useCallback((payload: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
      return true;
    }
    return false;
  }, []);

  const sendBinary = useCallback((buffer: ArrayBuffer) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(buffer);
      return true;
    }
    return false;
  }, []);

  return { connected, sendJson, sendBinary };
}
