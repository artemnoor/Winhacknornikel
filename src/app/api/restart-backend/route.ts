// Server-side endpoint to (re)start the FastAPI backend.
// Useful in sandbox where the backend process is periodically killed.

import { NextRequest, NextResponse } from "next/server";
import { spawn } from "child_process";
import { existsSync, readFileSync, writeFileSync, unlinkSync } from "fs";
import { join } from "path";
import { setTimeout as sleep } from "timers/promises";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const BACKEND_URL = (process.env.BACKEND_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
const BACKEND_MANAGED_EXTERNALLY = /^(1|true|yes)$/i.test(process.env.BACKEND_MANAGED_EXTERNALLY ?? "");
const DEFAULT_BACKEND_DIR = join(process.cwd(), "nornikel_modular_monolith", "backend");
const SANDBOX_BACKEND_DIR = "/home/z/my-project/nornikel_modular_monolith/backend";
const BACKEND_DIR = process.env.BACKEND_DIR ?? (existsSync(DEFAULT_BACKEND_DIR) ? DEFAULT_BACKEND_DIR : SANDBOX_BACKEND_DIR);
const PIDFILE = "/tmp/uvicorn.pid";
const LOGFILE = "/tmp/uvicorn.log";

async function isBackendAlive(): Promise<boolean> {
  try {
    const r = await fetch(`${BACKEND_URL}/health`, {
      signal: AbortSignal.timeout(2000),
    });
    return r.ok;
  } catch {
    return false;
  }
}

async function killOldBackend(): Promise<void> {
  if (existsSync(PIDFILE)) {
    try {
      const pid = parseInt(readFileSync(PIDFILE, "utf-8").trim(), 10);
      if (pid) {
        try {
          process.kill(pid, "SIGTERM");
          await sleep(500);
          try {
            process.kill(pid, "SIGKILL");
          } catch {}
        } catch {}
      }
    } catch {
      // ignore
    }
    try {
      unlinkSync(PIDFILE);
    } catch {}
  }
  // Also kill any stray uvicorn processes.
  try {
    if (process.platform !== "win32") {
      const { execSync } = await import("child_process");
      execSync("pkill -f 'uvicorn app.main:app' 2>/dev/null || true");
    }
  } catch {}
}

function spawnBackend(): number {
  const out = spawn(
    "python",
    ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
    {
      cwd: BACKEND_DIR,
      detached: true,
      stdio: ["ignore", "ignore", "ignore"],
      env: {
        ...process.env,
        PYTHONUNBUFFERED: "1",
      },
    }
  );
  out.unref();
  if (out.pid) {
    writeFileSync(PIDFILE, String(out.pid));
  }
  return out.pid ?? 0;
}

export async function POST(_req: NextRequest) {
  if (BACKEND_MANAGED_EXTERNALLY) {
    return NextResponse.json({
      ok: true,
      message: `Backend is managed externally at ${BACKEND_URL}; auto-start is disabled.`,
      action: "managed-externally",
    });
  }

  const wasAlive = await isBackendAlive();
  if (wasAlive) {
    return NextResponse.json({
      ok: true,
      message: `Backend already running at ${BACKEND_URL}`,
      action: "none",
    });
  }

  if (!existsSync(BACKEND_DIR)) {
    return NextResponse.json(
      {
        ok: false,
        message: `Backend directory not found: ${BACKEND_DIR}`,
        action: "missing-backend",
      },
      { status: 500 }
    );
  }

  await killOldBackend();
  await sleep(500);
  const pid = spawnBackend();

  // Wait up to 8 seconds for backend to come up.
  for (let i = 0; i < 16; i++) {
    await sleep(500);
    if (await isBackendAlive()) {
      return NextResponse.json({
        ok: true,
        message: `Backend started, pid=${pid}`,
        action: "started",
        pid,
      });
    }
  }

  return NextResponse.json(
    {
      ok: false,
      message: `Backend failed to start within 8s (pid=${pid}). Check ${LOGFILE}.`,
      action: "failed",
      pid,
    },
    { status: 502 }
  );
}

export async function GET() {
  const alive = await isBackendAlive();
  let pid: number | null = null;
  if (existsSync(PIDFILE)) {
    try {
      pid = parseInt(readFileSync(PIDFILE, "utf-8").trim(), 10) || null;
    } catch {}
  }
  return NextResponse.json({
    alive,
    pid,
    log_path: LOGFILE,
    backend_url: BACKEND_URL,
    managed_externally: BACKEND_MANAGED_EXTERNALLY,
  });
}
