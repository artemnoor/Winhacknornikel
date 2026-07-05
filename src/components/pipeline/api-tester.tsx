"use client";

import { useState } from "react";
import { apiFetch } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";

interface SavedRequest {
  method: "GET" | "POST";
  path: string;
  body: string;
}

const PRESETS: SavedRequest[] = [
  { method: "GET", path: "/health", body: "" },
  // Group 1
  { method: "GET", path: "/api/v1/documents/health", body: "" },
  { method: "GET", path: "/api/v1/documents/status", body: "" },
  { method: "GET", path: "/api/v1/documents/mock", body: "" },
  { method: "GET", path: "/api/v1/documents", body: "" },
  { method: "GET", path: "/api/v1/storage/health", body: "" },
  { method: "GET", path: "/api/v1/storage/status", body: "" },
  { method: "GET", path: "/api/v1/storage/artifacts", body: "" },
  { method: "GET", path: "/api/v1/parser/health", body: "" },
  { method: "GET", path: "/api/v1/parser/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/parser/parse-document",
    body: '{\n  "document_id": "PASTE_DOCUMENT_ID"\n}',
  },
  { method: "GET", path: "/api/v1/ocr/health", body: "" },
  { method: "GET", path: "/api/v1/ocr/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/ocr/run-document",
    body: '{\n  "document_id": "PASTE_DOCUMENT_ID",\n  "options": {\n    "preferred_backend": "auto",\n    "skip_text_pages": true,\n    "skip_text_min_chars": 50\n  }\n}',
  },
  { method: "GET", path: "/api/v1/slicer/health", body: "" },
  { method: "GET", path: "/api/v1/slicer/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/slicer/slice-document",
    body: '{\n  "document_id": "PASTE_DOCUMENT_ID"\n}',
  },
  // Group 2 — term_normalization
  { method: "GET", path: "/api/v1/term_normalization/health", body: "" },
  { method: "GET", path: "/api/v1/term_normalization/status", body: "" },
  { method: "GET", path: "/api/v1/term_normalization/dictionaries", body: "" },
  {
    method: "POST",
    path: "/api/v1/term_normalization/normalize-text",
    body: '{\n  "text": "Heap leaching uses nickel. SO2 removed by gas treatment.",\n  "language_hint": "auto",\n  "mode": "balanced"\n}',
  },
  // Group 2 — entities
  { method: "GET", path: "/api/v1/entities/health", body: "" },
  { method: "GET", path: "/api/v1/entities/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/entities/extract-from-text",
    body: '{\n  "text": "Heap leaching uses nickel.",\n  "language_hint": "auto"\n}',
  },
  // Group 2 — relations
  { method: "GET", path: "/api/v1/relations/health", body: "" },
  { method: "GET", path: "/api/v1/relations/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/relations/extract-from-data",
    body: '{\n  "document_id": "PASTE_DOCUMENT_ID",\n  "entities": [],\n  "slices": [],\n  "normalized_terms": []\n}',
  },
  // Group 2 — confidence
  { method: "GET", path: "/api/v1/confidence/health", body: "" },
  { method: "GET", path: "/api/v1/confidence/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/confidence/evaluate",
    body: '{\n  "document_id": "PASTE_DOCUMENT_ID",\n  "entities": [],\n  "relations": [],\n  "slices": [],\n  "normalized_terms": []\n}',
  },
  // Group 3 — validation
  { method: "GET", path: "/api/v1/validation/health", body: "" },
  { method: "GET", path: "/api/v1/validation/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/validation/validate",
    body: '{\n  "document_id": "PASTE_DOCUMENT_ID",\n  "entities": [],\n  "relations": [],\n  "confidence_results": [],\n  "slices": [],\n  "normalized_terms": []\n}',
  },
  // Group 3 — contradictions
  { method: "GET", path: "/api/v1/contradictions/health", body: "" },
  { method: "GET", path: "/api/v1/contradictions/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/contradictions/detect",
    body: '{\n  "document_id": "PASTE_DOCUMENT_ID",\n  "entities": [],\n  "relations": [],\n  "confidence_results": [],\n  "validation_results": [],\n  "slices": [],\n  "normalized_terms": []\n}',
  },
  // Group 3 — fact_versioning
  { method: "GET", path: "/api/v1/fact_versioning/health", body: "" },
  { method: "GET", path: "/api/v1/fact_versioning/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/fact_versioning/create-version",
    body: '{\n  "fact_id": "fact:entity:123",\n  "fact_type": "entity",\n  "snapshot": {"raw_text": "nickel"},\n  "created_by": "pipeline",\n  "source_module": "entities",\n  "change_type": "initial",\n  "change_reason": "Initial extraction"\n}',
  },
  // Group 3 — expert_review
  { method: "GET", path: "/api/v1/expert_review/health", body: "" },
  { method: "GET", path: "/api/v1/expert_review/status", body: "" },
  { method: "GET", path: "/api/v1/expert_review/pending", body: "" },
  {
    method: "POST",
    path: "/api/v1/expert_review/approve",
    body: '{\n  "target_type": "entity",\n  "target_id": "PASTE_ENTITY_ID",\n  "reviewer_id": "expert-001",\n  "reviewer_role": "expert",\n  "action": "approve",\n  "comment": "Confirmed"\n}',
  },
  {
    method: "POST",
    path: "/api/v1/expert_review/reject",
    body: '{\n  "target_type": "entity",\n  "target_id": "PASTE_ENTITY_ID",\n  "reviewer_id": "expert-001",\n  "reviewer_role": "expert",\n  "action": "reject",\n  "comment": "Wrong"\n}',
  },
  {
    method: "POST",
    path: "/api/v1/expert_review/resolve-contradiction",
    body: '{\n  "target_type": "contradiction",\n  "target_id": "PASTE_CONTRADICTION_ID",\n  "reviewer_id": "expert-001",\n  "reviewer_role": "expert",\n  "action": "resolve_contradiction",\n  "comment": "Resolved",\n  "resolution_decision": "select_first"\n}',
  },
  // Jobs
  { method: "GET", path: "/api/v1/jobs", body: "" },
  // Group 4 — graph
  { method: "GET", path: "/api/v1/graph/health", body: "" },
  { method: "GET", path: "/api/v1/graph/status", body: "" },
  { method: "GET", path: "/api/v1/graph/stats", body: "" },
  {
    method: "POST",
    path: "/api/v1/graph/build",
    body: '{\n  "document_id": "PASTE_DOCUMENT_ID",\n  "entities": [],\n  "relations": [],\n  "confidence_results": [],\n  "validation_results": [],\n  "contradictions": [],\n  "expert_review_results": [],\n  "fact_versions": []\n}',
  },
  // Group 4 — graph_query
  { method: "GET", path: "/api/v1/graph_query/health", body: "" },
  { method: "GET", path: "/api/v1/graph_query/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/graph_query/path",
    body: '{\n  "document_id": "PASTE_DOCUMENT_ID",\n  "source_node_id": "PASTE_NODE_ID",\n  "target_node_id": "PASTE_NODE_ID"\n}',
  },
  // Group 4 — search
  { method: "GET", path: "/api/v1/search/health", body: "" },
  { method: "GET", path: "/api/v1/search/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/search/query",
    body: '{\n  "query": "никеля pH",\n  "document_id": "PASTE_DOCUMENT_ID",\n  "limit": 10\n}',
  },
  // Group 4 — semantic_search
  { method: "GET", path: "/api/v1/semantic_search/health", body: "" },
  { method: "GET", path: "/api/v1/semantic_search/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/semantic_search/query",
    body: '{\n  "query": "heap leaching nickel process",\n  "document_id": "PASTE_DOCUMENT_ID",\n  "limit": 10\n}',
  },
  // Group 4 — query_router
  { method: "GET", path: "/api/v1/query_router/health", body: "" },
  { method: "GET", path: "/api/v1/query_router/status", body: "" },
  {
    method: "POST",
    path: "/api/v1/query_router/route",
    body: '{\n  "query": "какие связи у никеля?",\n  "document_id": "PASTE_DOCUMENT_ID"\n}',
  },
];

export function ApiTester() {
  const [method, setMethod] = useState<"GET" | "POST">("GET");
  const [path, setPath] = useState("/health");
  const [body, setBody] = useState("");
  const [loading, setLoading] = useState(false);
  const [response, setResponse] = useState<string | null>(null);
  const [status, setStatus] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState<number | null>(null);

  const send = async () => {
    setLoading(true);
    setError(null);
    setResponse(null);
    setStatus(null);
    setElapsed(null);

    let parsedBody: unknown = undefined;
    if (method === "POST" && body.trim()) {
      try {
        parsedBody = JSON.parse(body);
      } catch (e) {
        setError(`Invalid JSON body: ${e instanceof Error ? e.message : String(e)}`);
        setLoading(false);
        return;
      }
    }

    const t0 = performance.now();
    try {
      const r = await apiFetch({
        path,
        opts: { method, body: parsedBody, timeoutMs: 120000 },
      });
      const ms = performance.now() - t0;
      setResponse(JSON.stringify(r, null, 2));
      setStatus(200);
      setElapsed(ms);
    } catch (e) {
      const ms = performance.now() - t0;
      setElapsed(ms);
      if (e && typeof e === "object" && "status" in e && "bodyText" in e) {
        setStatus(e.status as number);
        try {
          const parsed = JSON.parse((e as { bodyText: string }).bodyText);
          setResponse(JSON.stringify(parsed, null, 2));
        } catch {
          setResponse((e as { bodyText: string }).bodyText);
        }
      } else {
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setLoading(false);
    }
  };

  const applyPreset = (p: SavedRequest) => {
    setMethod(p.method);
    setPath(p.path);
    setBody(p.body);
    setResponse(null);
    setError(null);
    setStatus(null);
    setElapsed(null);
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
      {/* Presets */}
      <Card className="lg:col-span-1">
        <CardHeader>
          <CardTitle className="text-base">Пресеты</CardTitle>
          <CardDescription>Часто используемые endpoints</CardDescription>
        </CardHeader>
        <CardContent className="space-y-1 max-h-[600px] overflow-y-auto">
          {PRESETS.map((p, i) => (
            <button
              key={i}
              onClick={() => applyPreset(p)}
              className="w-full text-left text-xs p-2 rounded border border-slate-200 dark:border-slate-800 hover:bg-slate-100 dark:hover:bg-slate-900 transition-colors"
            >
              <div className="flex items-center gap-2">
                <Badge
                  variant={p.method === "GET" ? "secondary" : "default"}
                  className="text-[10px] py-0 px-1"
                >
                  {p.method}
                </Badge>
                <span className="font-mono truncate">{p.path}</span>
              </div>
            </button>
          ))}
        </CardContent>
      </Card>

      {/* Editor + response */}
      <Card className="lg:col-span-2">
        <CardHeader>
          <CardTitle className="text-base">Запрос</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex gap-2">
            <select
              value={method}
              onChange={(e) => setMethod(e.target.value as "GET" | "POST")}
              className="px-2 py-1 border rounded text-sm font-mono"
            >
              <option value="GET">GET</option>
              <option value="POST">POST</option>
            </select>
            <Input
              value={path}
              onChange={(e) => setPath(e.target.value)}
              className="font-mono"
              placeholder="/api/v1/documents/health"
            />
            <Button onClick={send} disabled={loading}>
              {loading ? "Sending…" : "Send"}
            </Button>
          </div>

          {method === "POST" && (
            <div className="space-y-2">
              <Label htmlFor="body">Body (JSON)</Label>
              <Textarea
                id="body"
                value={body}
                onChange={(e) => setBody(e.target.value)}
                className="font-mono text-xs min-h-[120px]"
                placeholder='{"document_id": "..."}'
              />
            </div>
          )}

          {error && (
            <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950 p-3 rounded border border-red-200 dark:border-red-900">
              {error}
            </div>
          )}

          {status !== null && (
            <div className="flex items-center gap-2 text-xs">
              <Badge variant={status >= 200 && status < 300 ? "default" : "destructive"}>
                HTTP {status}
              </Badge>
              {elapsed !== null && (
                <span className="text-muted-foreground">{elapsed.toFixed(0)}ms</span>
              )}
            </div>
          )}

          {response && (
            <div className="space-y-2">
              <Label>Response</Label>
              <pre className="text-xs bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded p-3 overflow-auto max-h-[400px] font-mono">
                {response.length > 100000 ? response.slice(0, 100000) + "\n…(truncated)" : response}
              </pre>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
