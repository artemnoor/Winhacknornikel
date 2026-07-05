// WebSocket client for live pipeline log streaming.
// Connects to the pipeline-log-service mini-service on port 3003.
// Falls back gracefully when the service is unavailable (the pipeline hook
// continues to log to React state regardless).

"use client";

import { io, Socket } from "socket.io-client";

const LOG_SERVICE_PORT = 3003;

let socket: Socket | null = null;

export function getLogSocket(): Socket {
  if (socket) return socket;

  // Connect via Caddy gateway — path "/" with XTransformPort=3003.
  socket = io("/", {
    transports: ["websocket", "polling"],
    query: { XTransformPort: String(LOG_SERVICE_PORT) },
    reconnection: true,
    reconnectionAttempts: 10,
    reconnectionDelay: 1000,
    timeout: 5000,
    autoConnect: true,
  });

  socket.on("connect", () => {
     
    console.log("[pipeline-log] connected:", socket?.id);
  });
  socket.on("disconnect", (reason: string) => {
     
    console.log("[pipeline-log] disconnected:", reason);
  });
  socket.on("connect_error", (err: Error) => {
    // Silent — pipeline still works without live log; user just sees
    // polling-based updates instead of real-time.
    if (process.env.NODE_ENV === "development") {
       
      console.warn("[pipeline-log] connect_error:", err.message);
    }
  });

  return socket;
}

export function subscribeToJob(
  jobId: string,
  onLog: (entry: { ts: number; stage: string; status: string; message: string }) => void
): () => void {
  const s = getLogSocket();
  s.emit("subscribe:job", jobId);
  const handler = (payload: { job_id: string; ts: number; stage: string; status: string; message: string }) => {
    if (payload.job_id === jobId) {
      onLog(payload);
    }
  };
  s.on("pipeline:log", handler);
  return () => {
    s.off("pipeline:log", handler);
    s.emit("unsubscribe:job", jobId);
  };
}
