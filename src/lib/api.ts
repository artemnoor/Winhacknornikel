// API client for the «Научный клубок» modular monolith (Group 1).
// All requests go through the Next.js API proxy at /api/proxy/<path>,
// which forwards server-side to the FastAPI backend on port 8000.
// This avoids relying on Caddy's XTransformPort (fragile when backend
// process is killed by OOM in sandbox).

export type ModuleName =
  // Group 1
  | "documents"
  | "storage"
  | "parser"
  | "ocr"
  | "slicer"
  // Group 2
  | "term_normalization"
  | "entities"
  | "relations"
  | "confidence"
  | "entity_verifier"
  // Group 3
  | "validation"
  | "contradictions"
  | "fact_versioning"
  | "expert_review"
  // Group 4
  | "graph"
  | "graph_query"
  | "search"
  | "semantic_search"
  | "query_router";

export const MODULES: ModuleName[] = [
  // Group 1
  "documents",
  "storage",
  "parser",
  "ocr",
  "slicer",
  // Group 2
  "term_normalization",
  "entities",
  "relations",
  "confidence",
  "entity_verifier",
  // Group 3
  "validation",
  "contradictions",
  "fact_versioning",
  "expert_review",
  // Group 4
  "graph",
  "graph_query",
  "search",
  "semantic_search",
  "query_router",
];

export interface ModuleResponse<T = Record<string, unknown>> {
  status: string;
  module: string;
  version: string;
  data: T;
  warnings: string[];
  errors: string[];
  debug: Record<string, unknown>;
  confidence: number | null;
}

export interface StageResult {
  module: ModuleName;
  status: "pending" | "running" | "ok" | "skipped" | "mock" | "err";
  detail: string;
  elapsedMs: number;
  response?: ModuleResponse;
  error?: string;
}

function buildUrl(path: string): string {
  // Strip leading slash, then prefix with /api/proxy/
  const clean = path.replace(/^\/+/, "");
  return `/api/proxy/${clean}`;
}

export class ApiError extends Error {
  status: number;
  bodyText: string;
  constructor(status: number, bodyText: string, message?: string) {
    super(message || `HTTP ${status}`);
    this.status = status;
    this.bodyText = bodyText;
  }
}

export interface ApiFetchOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  isForm?: boolean;
  signal?: AbortSignal;
  timeoutMs?: number;
}

export async function apiFetch<T = ModuleResponse>(
  path: string,
  opts: ApiFetchOptions = {}
): Promise<T> {
  const { method = "GET", body, isForm = false, signal, timeoutMs = 60000 } = opts;

  const url = buildUrl(path);
  const finalOpts: RequestInit = {
    method,
    signal,
    headers: {},
  };

  if (body) {
    if (isForm) {
      finalOpts.body = body as FormData;
    } else {
      finalOpts.headers = { "Content-Type": "application/json" };
      finalOpts.body = JSON.stringify(body);
    }
  }

  // Apply timeout via AbortController if not already signaled.
  let timeoutHandle: ReturnType<typeof setTimeout> | undefined;
  let localController: AbortController | undefined;
  if (timeoutMs && !signal) {
    localController = new AbortController();
    timeoutHandle = setTimeout(() => localController?.abort(), timeoutMs);
    finalOpts.signal = localController.signal;
  } else if (signal && timeoutMs) {
    // Combine: caller's signal OR timeout.
    localController = new AbortController();
    const forward = () => localController?.abort();
    signal.addEventListener("abort", forward, { once: true });
    timeoutHandle = setTimeout(() => {
      localController?.abort();
    }, timeoutMs);
    finalOpts.signal = localController.signal;
  }

  try {
    const r = await fetch(url, finalOpts);
    const text = await r.text();
    let parsed: unknown;
    try {
      parsed = text ? JSON.parse(text) : {};
    } catch {
      parsed = { _raw: text };
    }
    if (!r.ok) {
      throw new ApiError(r.status, text, `HTTP ${r.status}: ${text.slice(0, 300)}`);
    }
    return parsed as T;
  } finally {
    if (timeoutHandle) clearTimeout(timeoutHandle);
  }
}

// ===== Module-specific helpers =====

export async function pingHealth(): Promise<{ ok: boolean; data?: unknown; error?: string }> {
  try {
    const r = await apiFetch<{ status: string; service: string; modules: ModuleName[] }>("/health");
    return { ok: true, data: r };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : String(e) };
  }
}

export async function uploadDocument(file: File, signal?: AbortSignal) {
  const fd = new FormData();
  fd.append("file", file);
  return apiFetch<ModuleResponse>("/api/v1/documents/upload", {
    method: "POST",
    body: fd,
    isForm: true,
    signal,
  });
}

export async function uploadToStorage(file: File, documentId: string, signal?: AbortSignal) {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("document_id", documentId);
  return apiFetch<ModuleResponse>("/api/v1/storage/upload", {
    method: "POST",
    body: fd,
    isForm: true,
    signal,
  });
}

export async function parseDocument(documentId: string, maxPages?: number, signal?: AbortSignal) {
  const body: Record<string, unknown> = { document_id: documentId };
  if (maxPages && maxPages > 0) {
    body.options = { max_pages: maxPages };
  }
  return apiFetch<ModuleResponse>("/api/v1/parser/parse-document", {
    method: "POST",
    body,
    signal,
  });
}

export async function runOcr(
  documentId: string,
  options: {
    preferredBackend?: "auto" | "paddle" | "tesseract" | "mock";
    skipTextPages?: boolean;
    skipTextMinChars?: number;
    maxPages?: number;
  } = {},
  signal?: AbortSignal
) {
  const opts = {
    preferred_backend: options.preferredBackend ?? "auto",
    skip_text_pages: options.skipTextPages ?? true,
    skip_text_min_chars: options.skipTextMinChars ?? 50,
    fallback_to_mock: true,
    max_pages: options.maxPages && options.maxPages > 0 ? options.maxPages : null,
  };
  return apiFetch<ModuleResponse>("/api/v1/ocr/run-document", {
    method: "POST",
    body: { document_id: documentId, options: opts },
    signal,
  });
}

export async function sliceDocument(documentId: string, signal?: AbortSignal) {
  return apiFetch<ModuleResponse>("/api/v1/slicer/slice-document", {
    method: "POST",
    body: { document_id: documentId },
    signal,
  });
}

// ===== Collection fetchers (with hard limits to avoid UI hangs) =====

export async function fetchPages(documentId: string, limit = 5, offset = 0) {
  return apiFetch<ModuleResponse>(
    `/api/v1/parser/documents/${documentId}/pages?limit=${limit}&offset=${offset}`
  );
}

export async function fetchBlocks(documentId: string, limit = 20, offset = 0) {
  return apiFetch<ModuleResponse>(
    `/api/v1/parser/documents/${documentId}/blocks?limit=${limit}&offset=${offset}`
  );
}

export async function fetchTables(documentId: string, limit = 10, offset = 0) {
  return apiFetch<ModuleResponse>(
    `/api/v1/parser/documents/${documentId}/tables?limit=${limit}&offset=${offset}`
  );
}

export async function fetchSlices(documentId: string) {
  return apiFetch<ModuleResponse>(`/api/v1/slicer/documents/${documentId}/slices`);
}

export async function fetchOcrBlocks(documentId: string) {
  return apiFetch<ModuleResponse>(`/api/v1/ocr/documents/${documentId}/ocr-blocks`);
}

export async function fetchModuleStatus(module: ModuleName) {
  return apiFetch<ModuleResponse>(`/api/v1/${module}/status`);
}

export async function fetchModuleHealth(module: ModuleName) {
  return apiFetch<ModuleResponse>(`/api/v1/${module}/health`);
}

export async function fetchDocumentsList() {
  return apiFetch<ModuleResponse>(`/api/v1/documents`);
}

// ===== Slice visualization helpers =====

export async function fetchEntitiesByDocument(documentId: string) {
  return apiFetch<ModuleResponse>(`/api/v1/entities/documents/${documentId}`);
}

export async function fetchRelationsByDocument(documentId: string) {
  return apiFetch<ModuleResponse>(`/api/v1/relations/documents/${documentId}`);
}

export async function fetchContradictionsByDocument(documentId: string) {
  return apiFetch<ModuleResponse>(`/api/v1/contradictions/documents/${documentId}`);
}

export async function fetchConfidenceByDocument(documentId: string) {
  return apiFetch<ModuleResponse>(`/api/v1/confidence/documents/${documentId}`);
}

// ===== Type helpers for slice visualization =====

export interface EntityItem {
  entity_id: string;
  entity_type: string;
  status: string;
  raw_text: string;
  normalized_text: string;
  canonical_id: string | null;
  confidence: number;
  confidence_reason: string;
  extraction_method: string;
  slice_id: string;
  page: number;
  text_span: string;
  start_char: number;
  end_char: number;
  matched_alias?: string | null;
  aliases?: string[];
  synonyms?: string[];
  source_text?: string | null;
  language?: string | null;
}

export interface RelationEntityRef {
  entity_id: string;
  entity_type: string;
  raw_text: string;
  normalized_text: string;
  canonical_id: string | null;
  confidence: number;
  status: string;
  slice_id?: string | null;
  page?: number | null;
}

export interface RelationItem {
  relation_id: string;
  relation_type: string;
  status: string;
  source_entity_id: string;
  target_entity_id: string;
  source_entity: RelationEntityRef;
  target_entity: RelationEntityRef;
  slice_id: string;
  page: number;
  evidence_text: string;
  text_span: string;
  confidence: number;
  confidence_reason: string;
  extraction_method: string;
  matched_rule?: string | null;
  matched_trigger?: string | null;
  sentence_index?: number | null;
  evidence_start?: number | null;
  evidence_end?: number | null;
  source_span_start?: number | null;
  source_span_end?: number | null;
  target_span_start?: number | null;
  target_span_end?: number | null;
}

export interface ContradictionItem {
  contradiction_id: string;
  contradiction_type: string;
  status: string;
  severity: string;
  confidence: number;
  confidence_level: string;
  conflict_reason: string;
  required_review: boolean;
  slice_id: string;
  page: number;
  conflicting_item_ids: string[];
  evidence_texts: string[];
  source_item_ids: string[];
  target_item_ids: string[];
  source_labels: string[];
}

export interface ConfidenceItem {
  score_id: string;
  item_type: "entity" | "relation";
  item_id: string;
  entity_id?: string | null;
  relation_id?: string | null;
  status: string;
  confidence: number;
  confidence_level: string;
  confidence_reason: string;
  score_breakdown?: Record<string, number>;
  slice_id: string;
  page: number;
  raw_text?: string;
  normalized_text?: string;
}

export interface SlicerSlice {
  slice_id: string;
  document_id: string;
  slice_index: number;
  title: string;
  slice_type: string;
  page_start: number;
  page_end: number;
  block_ids: string[];
  blocks: Array<{
    block_id: string;
    page_number: number;
    kind: string;
    text: string;
    bbox: number[] | null;
    source_backend: string;
    source_kind: string;
    order_index: number;
    confidence: number | null;
    heading_level: number | null;
  }>;
  text: string;
  confidence: number | null;
  source_kinds: string[];
  source_backends: string[];
}
