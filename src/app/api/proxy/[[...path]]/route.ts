// Server-side proxy to the FastAPI backend.
// The backend URL is configurable so the same app can run locally and in Docker.

import { NextRequest, NextResponse } from "next/server";

const BACKEND_URL = (process.env.BACKEND_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

async function handler(req: NextRequest, ctx: { params: Promise<{ path?: string[] }> }) {
  const { path = [] } = await ctx.params;
  const targetPath = "/" + (path as string[]).join("/");
  const search = req.nextUrl.search;
  const url = `${BACKEND_URL}${targetPath}${search}`;

  // Clone headers but drop host (uvicorn will set its own).
  const headers = new Headers(req.headers);
  headers.delete("host");
  // Do NOT delete content-length — needed for multipart/form-data uploads

  // Body: pass through for POST/PUT. For multipart/form-data we need to pass
  // the raw body bytes; Next.js gives us req.body (ReadableStream).
  const init: RequestInit = {
    method: req.method,
    headers,
    redirect: "manual",
  };

  if (req.method !== "GET" && req.method !== "HEAD") {
    // Pass the raw body through — works for both JSON and multipart/form-data.
    init.body = await req.arrayBuffer();
    // Note: do NOT set content-type manually; the browser-set boundary for
    // multipart/form-data is already in the cloned headers.
  }

  try {
    const backendRes = await fetch(url, init);
    const body = await backendRes.arrayBuffer();
    const respHeaders = new Headers();
    backendRes.headers.forEach((value, key) => {
      // Drop transfer-encoding / content-encoding — Next.js handles these.
      if (key.toLowerCase() === "transfer-encoding") return;
      if (key.toLowerCase() === "content-encoding") return;
      if (key.toLowerCase() === "content-length") return;
      respHeaders.set(key, value);
    });
    return new NextResponse(body, {
      status: backendRes.status,
      statusText: backendRes.statusText,
      headers: respHeaders,
    });
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    return NextResponse.json(
      {
        error: "backend_unreachable",
        message: `Cannot reach FastAPI backend at ${BACKEND_URL}: ${msg}`,
        hint: "Start the backend locally on 127.0.0.1:8000 or set BACKEND_URL to the running service.",
      },
      { status: 502 }
    );
  }
}

export const GET = handler;
export const POST = handler;
export const PUT = handler;
export const DELETE = handler;
export const PATCH = handler;
