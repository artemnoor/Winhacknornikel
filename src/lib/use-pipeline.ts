// Pipeline runner hook — orchestrates upload → storage → parse → ocr → slice.
// Two modes:
//   1. Synchronous (default) — runs the pipeline inline, all stages awaited.
//   2. Background job — POST /api/v1/jobs/upload, then poll /api/v1/jobs/{id}
//      for status. Live log via WebSocket (pipeline-log-service on :3003).

"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  apiFetch,
  ModuleName,
  ModuleResponse,
  parseDocument,
  runOcr,
  sliceDocument,
  StageResult,
  uploadDocument,
  uploadToStorage,
} from "./api";
import { subscribeToJob } from "./log-socket";

export interface PipelineSummary {
  documentId: string | null;
  artifactId: string | null;
  page_count: number;
  block_count: number;
  ocr_status: string;
  ocr_block_count: number;
  slice_count: number;
  total_elapsed_ms: number;
}

export interface HistoryEntry {
  id: string;
  timestamp: number;
  filename: string;
  fileSize: number;
  summary: PipelineSummary;
}

export interface PipelineState {
  running: boolean;
  mode: "sync" | "async";
  jobId: string | null;
  stages: Record<ModuleName, StageResult>;
  log: { ts: string; message: string; level: "info" | "ok" | "err" | "warn" }[];
  summary: PipelineSummary | null;
  rawResponses: Partial<Record<ModuleName, unknown>>;
  history: HistoryEntry[];
}

const EMPTY_STAGES: Record<ModuleName, StageResult> = {
  documents: { module: "documents", status: "pending", detail: "", elapsedMs: 0 },
  storage: { module: "storage", status: "pending", detail: "", elapsedMs: 0 },
  parser: { module: "parser", status: "pending", detail: "", elapsedMs: 0 },
  ocr: { module: "ocr", status: "pending", detail: "", elapsedMs: 0 },
  slicer: { module: "slicer", status: "pending", detail: "", elapsedMs: 0 },
  term_normalization: { module: "term_normalization", status: "pending", detail: "", elapsedMs: 0 },
  entities: { module: "entities", status: "pending", detail: "", elapsedMs: 0 },
  relations: { module: "relations", status: "pending", detail: "", elapsedMs: 0 },
  confidence: { module: "confidence", status: "pending", detail: "", elapsedMs: 0 },
  entity_verifier: { module: "entity_verifier", status: "pending", detail: "", elapsedMs: 0 },
  validation: { module: "validation", status: "pending", detail: "", elapsedMs: 0 },
  contradictions: { module: "contradictions", status: "pending", detail: "", elapsedMs: 0 },
  fact_versioning: { module: "fact_versioning", status: "pending", detail: "", elapsedMs: 0 },
  expert_review: { module: "expert_review", status: "pending", detail: "", elapsedMs: 0 },
  graph: { module: "graph", status: "pending", detail: "", elapsedMs: 0 },
  graph_query: { module: "graph_query", status: "pending", detail: "", elapsedMs: 0 },
  search: { module: "search", status: "pending", detail: "", elapsedMs: 0 },
  semantic_search: { module: "semantic_search", status: "pending", detail: "", elapsedMs: 0 },
  query_router: { module: "query_router", status: "pending", detail: "", elapsedMs: 0 },
};

const EMPTY_SUMMARY: PipelineSummary = {
  documentId: null,
  artifactId: null,
  page_count: 0,
  block_count: 0,
  ocr_status: "—",
  ocr_block_count: 0,
  slice_count: 0,
  total_elapsed_ms: 0,
};

const HISTORY_KEY = "nk_pipeline_history";
const HISTORY_MAX = 5;

function loadHistory(): HistoryEntry[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as HistoryEntry[];
    if (!Array.isArray(parsed)) return [];
    return parsed.slice(0, HISTORY_MAX);
  } catch {
    return [];
  }
}

function saveHistory(entries: HistoryEntry[]): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.setItem(HISTORY_KEY, JSON.stringify(entries.slice(0, HISTORY_MAX)));
  } catch {
    // ignore quota / private mode
  }
}

export function usePipeline() {
  const [state, setState] = useState<PipelineState>({
    running: false,
    mode: "sync",
    jobId: null,
    stages: { ...EMPTY_STAGES },
    log: [],
    summary: null,
    rawResponses: {},
    history: [], // loaded in useEffect to avoid hydration mismatch
  });
  const abortRef = useRef<AbortController | null>(null);

  // Load history from localStorage AFTER mount (client-only) to avoid SSR mismatch.
  useEffect(() => {
    const stored = loadHistory();
    if (stored.length > 0) {
      setState((s) => ({ ...s, history: stored }));
    }
  }, []);

  const pushLog = useCallback(
    (message: string, level: "info" | "ok" | "err" | "warn" = "info") => {
      const ts = new Date().toLocaleTimeString("ru-RU", { hour12: false });
      setState((s) => ({
        ...s,
        log: [...s.log, { ts, message, level }].slice(-200),
      }));
    },
    []
  );

  const updateStage = useCallback(
    (module: ModuleName, partial: Partial<StageResult>) => {
      setState((s) => ({
        ...s,
        stages: {
          ...s.stages,
          [module]: { ...s.stages[module], ...partial },
        },
      }));
    },
    []
  );

  const addToHistory = useCallback((filename: string, fileSize: number, summary: PipelineSummary) => {
    setState((s) => {
      const entry: HistoryEntry = {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        timestamp: Date.now(),
        filename,
        fileSize,
        summary,
      };
      const next = [entry, ...s.history].slice(0, HISTORY_MAX);
      saveHistory(next);
      return { ...s, history: next };
    });
  }, []);

  const clearHistory = useCallback(() => {
    saveHistory([]);
    setState((s) => ({ ...s, history: [] }));
  }, []);

  const reset = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setState({
      running: false,
      mode: "sync",
      jobId: null,
      stages: { ...EMPTY_STAGES },
      log: [],
      summary: null,
      rawResponses: {},
      history: [],
    });
  }, []);

  const abort = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    setState((s) => ({ ...s, running: false }));
    pushLog("Pipeline aborted by user", "warn");
  }, [pushLog]);

  // ===== Sync mode: run all stages inline =====
  const runSync = useCallback(
    async (
      file: File,
      options: {
        ocrBackend?: "auto" | "paddle" | "tesseract" | "mock";
        skipTextPages?: boolean;
        skipTextMinChars?: number;
        maxPages?: number;
      } = {}
    ) => {
      if (abortRef.current) abortRef.current.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setState((s) => ({
        ...s,
        running: true,
        mode: "sync",
        jobId: null,
        stages: { ...EMPTY_STAGES },
        log: [],
        summary: null,
        rawResponses: {},
      }));

      const totalStart = performance.now();
      let documentId: string | null = null;
      let artifactId: string | null = null;
      let page_count = 0;
      let block_count = 0;
      let ocr_status = "—";
      let ocr_block_count = 0;
      let slice_count = 0;

      try {
        // 1. documents upload
        updateStage("documents", { status: "running", detail: "uploading…" });
        pushLog(`documents: uploading "${file.name}" (${file.size} bytes)`, "info");
        const t0 = performance.now();
        const doc = await uploadDocument(file, controller.signal);
        const docMs = performance.now() - t0;
        const docData = doc.data as Record<string, unknown>;
        documentId = docData.document_id as string;
        updateStage("documents", {
          status: "ok",
          detail: `id=${documentId.slice(0, 8)}… size=${file.size}B`,
          elapsedMs: docMs,
          response: doc,
        });
        pushLog(`documents: ok ${docMs.toFixed(0)}ms — id=${documentId.slice(0, 8)}…`, "ok");
        setState((s) => ({ ...s, rawResponses: { ...s.rawResponses, documents: doc } }));

        // 2. storage upload
        updateStage("storage", { status: "running", detail: "uploading…" });
        pushLog(`storage: uploading artifact linked to ${documentId.slice(0, 8)}…`, "info");
        const t1 = performance.now();
        const art = await uploadToStorage(file, documentId, controller.signal);
        const stoMs = performance.now() - t1;
        const artData = art.data as Record<string, unknown>;
        artifactId = artData.artifact_id as string;
        updateStage("storage", {
          status: "ok",
          detail: `id=${artifactId.slice(0, 8)}… uri=${artData.storage_uri}`,
          elapsedMs: stoMs,
          response: art,
        });
        pushLog(`storage: ok ${stoMs.toFixed(0)}ms — uri=${artData.storage_uri}`, "ok");
        setState((s) => ({ ...s, rawResponses: { ...s.rawResponses, storage: art } }));

        // 3. parser
        updateStage("parser", { status: "running", detail: "parsing…" });
        pushLog(`parser: parsing document ${documentId.slice(0, 8)}…`, "info");
        const t2 = performance.now();
        const parsed = await parseDocument(documentId, options.maxPages, controller.signal);
        const parseMs = performance.now() - t2;
        const pData = parsed.data as Record<string, unknown>;
        page_count = (pData.page_count as number) || 0;
        block_count = (pData.block_count as number) || 0;
        const table_count = (pData.table_count as number) || 0;
        const parser_backend = (pData.parser_backend as string) || "?";
        updateStage("parser", {
          status: "ok",
          detail: `backend=${parser_backend} pages=${page_count} blocks=${block_count} tables=${table_count}`,
          elapsedMs: parseMs,
          response: parsed,
        });
        pushLog(
          `parser: ok ${parseMs.toFixed(0)}ms — backend=${parser_backend}, ${page_count} pages, ${block_count} blocks`,
          "ok"
        );
        setState((s) => ({ ...s, rawResponses: { ...s.rawResponses, parser: parsed } }));

        // 4. ocr
        updateStage("ocr", { status: "running", detail: "running…" });
        pushLog(
          `ocr: running (backend=${options.ocrBackend ?? "auto"}, skip_text=${options.skipTextPages ?? true})`,
          "info"
        );
        const t3 = performance.now();
        const ocr = await runOcr(documentId, options, controller.signal);
        const ocrMs = performance.now() - t3;
        ocr_status = ocr.status;
        let ocrDetail = "";
        if (ocr.status === "skipped") {
          const skippedCount = (ocr.data as Record<string, unknown>).skipped_count as number;
          ocrDetail = `skipped ${skippedCount} pages (parser already has text)`;
          pushLog(`ocr: skipped ${ocrMs.toFixed(0)}ms — ${skippedCount} pages already have text`, "warn");
        } else if (ocr.status === "mock") {
          ocrDetail = "mock fallback (no real OCR ran)";
          pushLog(`ocr: mock ${ocrMs.toFixed(0)}ms — fell back to mock`, "warn");
        } else if (ocr.status === "real") {
          const oData = ocr.data as Record<string, unknown>;
          ocr_block_count = (oData.block_count as number) || 0;
          ocrDetail = `backend=${oData.ocr_backend} pages=${oData.page_count} blocks=${oData.block_count}`;
          pushLog(
            `ocr: real ${ocrMs.toFixed(0)}ms — backend=${oData.ocr_backend}, ${oData.page_count} pages, ${ocr_block_count} blocks`,
            "ok"
          );
        }
        updateStage("ocr", {
          status: ocr.status as StageResult["status"],
          detail: ocrDetail,
          elapsedMs: ocrMs,
          response: ocr,
        });
        setState((s) => ({ ...s, rawResponses: { ...s.rawResponses, ocr: ocr } }));

        // 5. slicer
        updateStage("slicer", { status: "running", detail: "slicing…" });
        pushLog(`slicer: slicing document ${documentId.slice(0, 8)}…`, "info");
        const t4 = performance.now();
        const sliced = await sliceDocument(documentId, controller.signal);
        const sliceMs = performance.now() - t4;
        const sData = sliced.data as Record<string, unknown>;
        slice_count = (sData.slice_count as number) || 0;
        const slicer_backend = (sData.slicer_backend as string) || "?";
        updateStage("slicer", {
          status: "ok",
          detail: `backend=${slicer_backend} slices=${slice_count} blocks=${sData.block_count}`,
          elapsedMs: sliceMs,
          response: sliced,
        });
        pushLog(
          `slicer: ok ${sliceMs.toFixed(0)}ms — ${slice_count} slices from ${sData.block_count} blocks`,
          "ok"
        );
        setState((s) => ({ ...s, rawResponses: { ...s.rawResponses, slicer: sliced } }));

        const totalMs = performance.now() - totalStart;
        const summary: PipelineSummary = {
          documentId,
          artifactId,
          page_count,
          block_count,
          ocr_status,
          ocr_block_count,
          slice_count,
          total_elapsed_ms: totalMs,
        };
        setState((s) => ({ ...s, summary }));
        addToHistory(file.name, file.size, summary);
        pushLog(`=== Pipeline complete in ${totalMs.toFixed(0)}ms ===`, "ok");
      } catch (e) {
        const elapsed = performance.now() - totalStart;
        const msg = e instanceof Error ? e.message : String(e);
        if (e instanceof ApiError) {
          pushLog(`Pipeline error after ${elapsed.toFixed(0)}ms: ${e.message}`, "err");
        } else if (e instanceof DOMException && e.name === "AbortError") {
          pushLog(`Pipeline aborted after ${elapsed.toFixed(0)}ms`, "warn");
        } else {
          pushLog(`Pipeline error after ${elapsed.toFixed(0)}ms: ${msg}`, "err");
        }

        setState((s) => {
          const next = { ...s.stages };
          for (const m of ["documents", "storage", "parser", "ocr", "slicer"] as ModuleName[]) {
            if (next[m].status === "running" || next[m].status === "pending") {
              next[m] = {
                ...next[m],
                status: "err",
                detail: msg.slice(0, 200),
              };
              break;
            }
          }
          const partialSummary: PipelineSummary = {
            documentId,
            artifactId,
            page_count,
            block_count,
            ocr_status,
            ocr_block_count,
            slice_count,
            total_elapsed_ms: elapsed,
          };
          return {
            ...s,
            stages: next,
            summary: partialSummary,
          };
        });
      } finally {
        setState((s) => ({ ...s, running: false }));
        abortRef.current = null;
      }
    },
    [pushLog, updateStage, addToHistory]
  );

  // ===== Async mode: POST /api/v1/jobs/upload, poll /api/v1/jobs/{id} =====
  const runAsync = useCallback(
    async (
      file: File,
      options: {
        ocrBackend?: "auto" | "paddle" | "tesseract" | "mock";
        skipTextPages?: boolean;
        skipTextMinChars?: number;
        maxPages?: number;
      } = {}
    ) => {
      setState((s) => ({
        ...s,
        running: true,
        mode: "async",
        stages: { ...EMPTY_STAGES },
        log: [],
        summary: null,
        rawResponses: {},
      }));

      pushLog(`[async] uploading "${file.name}" to /api/v1/jobs/upload`, "info");

      // Build multipart form.
      const fd = new FormData();
      fd.append("file", file);
      fd.append(
        "ocr_options_json",
        JSON.stringify({
          preferred_backend: options.ocrBackend ?? "auto",
          skip_text_pages: options.skipTextPages ?? true,
          skip_text_min_chars: options.skipTextMinChars ?? 50,
          fallback_to_mock: true,
        })
      );
      if (options.maxPages && options.maxPages > 0) {
        fd.append("max_pages", String(options.maxPages));
      }

      try {
        const jobResp = await apiFetch<{ data: { job_id: string; status: string } }>("/api/v1/jobs/upload", {
          method: "POST",
          body: fd,
          isForm: true,
        });
        const jobId = jobResp.data.job_id;
        setState((s) => ({ ...s, jobId }));
        pushLog(`[async] job created: ${jobId.slice(0, 8)}…`, "ok");

        // Subscribe to live log via WebSocket.
        const unsubscribe = subscribeToJob(jobId, (entry) => {
          const ts = new Date(entry.ts * 1000).toLocaleTimeString("ru-RU", { hour12: false });
          const level =
            entry.status === "ok"
              ? "ok"
              : entry.status === "failed"
              ? "err"
              : entry.status === "cancelled"
              ? "warn"
              : "info";
          pushLog(`[ws] ${entry.stage}: ${entry.message}`, level);
        });

        // Poll until terminal state.
        const pollInterval = setInterval(async () => {
          try {
            const r = await apiFetch<{ data: { status: string; stages: Record<string, unknown>; summary: unknown; error?: string } }>(
              `/api/v1/jobs/${jobId}`
            );
            const jobData = r.data;
            // Update stages from polled data.
            for (const [stageName, stageData] of Object.entries(jobData.stages)) {
              if (stageName in EMPTY_STAGES) {
                const sd = stageData as Record<string, unknown>;
                updateStage(stageName as ModuleName, {
                  status: sd ? "ok" : "pending",
                  detail: JSON.stringify(sd).slice(0, 150),
                  elapsedMs: (sd?.elapsed_ms as number) || 0,
                });
              }
            }
            if (jobData.status === "ok" || jobData.status === "failed" || jobData.status === "cancelled") {
              clearInterval(pollInterval);
              unsubscribe();
              if (jobData.status === "ok" && jobData.summary) {
                const summary = jobData.summary as PipelineSummary;
                setState((s) => ({ ...s, summary, running: false }));
                addToHistory(file.name, file.size, summary);
                pushLog(`[async] pipeline complete`, "ok");
              } else {
                pushLog(`[async] pipeline ${jobData.status}: ${jobData.error ?? ""}`, jobData.status === "ok" ? "ok" : "err");
                setState((s) => ({ ...s, running: false }));
              }
            }
          } catch (e) {
            // Polling error — keep going, will retry next interval.
          }
        }, 1000);

        // Save cancel handle for abort().
        abortRef.current = new AbortController();
        abortRef.current.signal.addEventListener("abort", async () => {
          clearInterval(pollInterval);
          unsubscribe();
          try {
            await apiFetch(`/api/v1/jobs/${jobId}`, { method: "DELETE" });
            pushLog(`[async] job cancelled`, "warn");
          } catch {}
          setState((s) => ({ ...s, running: false }));
        });
      } catch (e) {
        const msg = e instanceof Error ? e.message : String(e);
        pushLog(`[async] failed to start job: ${msg}`, "err");
        setState((s) => ({ ...s, running: false }));
      }
    },
    [pushLog, updateStage, addToHistory]
  );

  const run = useCallback(
    (file: File, options: { async?: boolean } & Parameters<typeof runSync>[1] = {}) => {
      if (options.async) {
        return runAsync(file, options);
      }
      return runSync(file, options);
    },
    [runSync, runAsync]
  );

  return { state, run, reset, abort, clearHistory };
}
