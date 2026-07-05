"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { usePipeline } from "@/lib/use-pipeline";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { StageCard } from "./stage-card";
import { SummaryCards } from "./summary-cards";
import { DetailsPanels } from "./details-panels";
import { LogConsole } from "./log-console";
import { Play, UploadCloud } from "lucide-react";

const GROUP_LABELS: Record<string, string> = {
  documents: "G1", storage: "G1", parser: "G1", ocr: "G1", slicer: "G1",
  term_normalization: "G2", entities: "G2", relations: "G2", confidence: "G2", entity_verifier: "G2",
  validation: "G3", contradictions: "G3", fact_versioning: "G3", expert_review: "G3",
  graph: "G4", graph_query: "G4", search: "G4", semantic_search: "G4", query_router: "G4",
};

export function PipelineTester({
  onDocumentIdChange,
  onPipelineComplete,
}: {
  onDocumentIdChange?: (id: string) => void;
  onPipelineComplete?: (docId: string) => void;
}) {
  const { state, run, reset, abort } = usePipeline();
  const [file, setFile] = useState<File | null>(null);
  const [asyncMode, setAsyncMode] = useState(true);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const completedRef = useRef<string | null>(null);

  const handleRun = useCallback(async () => {
    if (!file) return;
    completedRef.current = null;
    await run(file, { async: asyncMode });
  }, [file, run, asyncMode]);

  useEffect(() => {
    if (state.summary?.documentId && onDocumentIdChange) {
      onDocumentIdChange(state.summary.documentId);
    }
  }, [state.summary?.documentId, onDocumentIdChange]);

  // Detect pipeline completion: all stages have terminal status + we have a documentId
  useEffect(() => {
    if (!state.summary?.documentId || !onPipelineComplete) return;
    if (completedRef.current === state.summary.documentId) return;

    const stages = [
      "documents", "storage", "parser", "ocr", "slicer",
      "term_normalization", "entities", "entity_verifier", "relations", "confidence",
      "validation", "contradictions", "fact_versioning", "expert_review",
      "graph", "graph_query", "search", "semantic_search", "query_router",
    ] as const;

    const allDone = stages.every((s) => {
      const st = state.stages[s];
      return st && (st.status === "ok" || st.status === "skipped" || st.status === "mock" || st.status === "err");
    });

    if (allDone && !state.running) {
      completedRef.current = state.summary.documentId;
      onPipelineComplete(state.summary.documentId);
    }
  }, [state.stages, state.running, state.summary?.documentId, onPipelineComplete]);

  const stages = [
    "documents", "storage", "parser", "ocr", "slicer",
    "term_normalization", "entities", "entity_verifier", "relations", "confidence",
    "validation", "contradictions", "fact_versioning", "expert_review",
    "graph", "graph_query", "search", "semantic_search", "query_router",
  ] as const;

  const completed = stages.filter((s) => {
    const st = state.stages[s];
    return st && (st.status === "ok" || st.status === "skipped" || st.status === "mock");
  }).length;
  const progress = (completed / stages.length) * 100;

  return (
    <div className="space-y-6">
      {/* Config */}
      <div className="space-y-3">
        <div
          className="border border-dashed border-border rounded-xl p-6 text-center cursor-pointer hover:bg-secondary/30 transition-colors"
          onClick={() => fileInputRef.current?.click()}
          onDragOver={(e) => { e.preventDefault(); }}
          onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) setFile(f); }}
        >
          {file ? (
            <div>
              <p className="text-sm font-medium">{file.name}</p>
              <p className="text-xs text-muted-foreground">{(file.size / 1024).toFixed(0)} KB</p>
            </div>
          ) : (
            <div className="text-muted-foreground">
              <UploadCloud className="h-6 w-6 mx-auto mb-2 opacity-40" />
              <p className="text-sm">Перетащите файл или нажмите</p>
              <p className="text-xs mt-1 opacity-60">PDF · DOCX · TXT · XLSX</p>
            </div>
          )}
          <Input ref={fileInputRef} type="file" className="hidden" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </div>

        <div className="flex items-center gap-4">
          <div className="flex items-center gap-2">
            <Switch checked={asyncMode} onCheckedChange={setAsyncMode} disabled={state.running} />
            <Label className="text-xs text-muted-foreground">Async pipeline (19 этапов)</Label>
          </div>
          <Button onClick={handleRun} disabled={state.running || !file} size="sm" className="ml-auto">
            {state.running ? "Running..." : "Run"}
          </Button>
          {state.running && (
            <Button variant="ghost" size="sm" onClick={abort}>Stop</Button>
          )}
        </div>
      </div>

      {/* Progress bar */}
      {stages.length > 0 && (
        <div>
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs text-muted-foreground">{completed}/{stages.length} этапов</span>
            {state.jobId && (
              <span className="text-[10px] text-muted-foreground font-mono">job: {state.jobId.slice(0, 8)}</span>
            )}
          </div>
          <div className="h-1 bg-secondary rounded-full overflow-hidden">
            <div
              className="h-full bg-foreground transition-all duration-300"
              style={{ width: `${progress}%` }}
            />
          </div>
        </div>
      )}

      {/* Stages list — compact monochrome */}
      {stages.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-0">
          {stages.map((s) => (
            <StageCard key={s} stage={state.stages[s]} />
          ))}
        </div>
      )}

      {/* Summary */}
      {state.summary && <SummaryCards summary={state.summary} />}

      {/* Details */}
      {state.summary?.documentId && (
        <DetailsPanels documentId={state.summary.documentId} ocrStatus={state.summary.ocr_status} />
      )}

      {/* Log */}
      {state.log.length > 0 && <LogConsole log={state.log} />}
    </div>
  );
}
