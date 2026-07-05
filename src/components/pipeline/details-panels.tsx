"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import {
  fetchBlocks,
  fetchOcrBlocks,
  fetchPages,
  fetchSlices,
  fetchTables,
  ModuleResponse,
} from "@/lib/api";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Loader2 } from "lucide-react";

type DetailKey = "blocks" | "pages" | "tables" | "slices" | "ocr-blocks";

export function DetailsPanels({
  documentId,
  ocrStatus,
}: {
  documentId: string;
  ocrStatus: string;
}) {
  const [active, setActive] = useState<DetailKey>("blocks");
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<ModuleResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    async (key: DetailKey) => {
      setLoading(true);
      setError(null);
      setData(null);
      try {
        let r: ModuleResponse;
        switch (key) {
          case "blocks":
            r = await fetchBlocks(documentId, 20, 0);
            break;
          case "pages":
            r = await fetchPages(documentId, 5, 0);
            break;
          case "tables":
            r = await fetchTables(documentId, 10, 0);
            break;
          case "slices":
            r = await fetchSlices(documentId);
            break;
          case "ocr-blocks":
            r = await fetchOcrBlocks(documentId);
            break;
        }
        setData(r);
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      } finally {
        setLoading(false);
      }
    },
    [documentId]
  );

  useEffect(() => {
    // Defer to avoid setState inside the effect's sync phase.
    const t = setTimeout(() => load(active), 0);
    return () => clearTimeout(t);
  }, [active, load]);

  return (
    <div className="space-y-3">
      <Tabs value={active} onValueChange={(v) => setActive(v as DetailKey)}>
        <TabsList className="grid w-full max-w-2xl grid-cols-5">
          <TabsTrigger value="blocks">Blocks (20)</TabsTrigger>
          <TabsTrigger value="pages">Pages (5)</TabsTrigger>
          <TabsTrigger value="tables">Tables (10)</TabsTrigger>
          <TabsTrigger value="slices">Slices</TabsTrigger>
          <TabsTrigger value="ocr-blocks">OCR blocks</TabsTrigger>
        </TabsList>
        <TabsContent value={active} className="mt-3">
          {loading && (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading…
            </div>
          )}
          {error && (
            <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950 p-3 rounded border border-red-200 dark:border-red-900">
              {error}
              {active === "ocr-blocks" && ocrStatus !== "real" && (
                <p className="mt-2 text-xs">
                  OCR blocks доступны только если OCR статус = real. Текущий: <strong>{ocrStatus}</strong>.
                  Для текстовых документов OCR корректно пропускается (parser уже достал текст).
                </p>
              )}
            </div>
          )}
          {data && !loading && !error && (
            <DetailView kind={active} data={data} />
          )}
        </TabsContent>
      </Tabs>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" onClick={() => load(active)} disabled={loading}>
          Reload
        </Button>
      </div>
    </div>
  );
}

function DetailView({ kind, data }: { kind: DetailKey; data: ModuleResponse }) {
  const d = data.data as Record<string, unknown>;
  const items = (d.items as Record<string, unknown>[]) ?? [];

  if (kind === "blocks") {
    return (
      <div className="space-y-2 max-h-96 overflow-y-auto pr-2">
        <p className="text-xs text-muted-foreground">
          total: {String(d.count)} · returned: {String(d.returned_count)}
        </p>
        {items.map((b, i) => (
          <div key={String(b.block_id ?? i)} className="text-xs border-l-2 border-slate-300 dark:border-slate-700 pl-2 py-1">
            <div className="flex gap-2 text-muted-foreground">
              <span className="font-mono">{String(b.block_id ?? "")}</span>
              <span>·</span>
              <span>page {String(b.page_number ?? "")}</span>
              <span>·</span>
              <span>{String(b.kind ?? "text")}</span>
              <span>·</span>
              <span>{String(b.source_backend ?? "")}</span>
            </div>
            <p className="font-mono break-all mt-1 leading-snug">
              {String(b.text ?? "").slice(0, 200)}
              {String(b.text ?? "").length > 200 && "…"}
            </p>
          </div>
        ))}
      </div>
    );
  }

  if (kind === "pages") {
    return (
      <div className="space-y-2 max-h-96 overflow-y-auto pr-2">
        <p className="text-xs text-muted-foreground">
          total: {String(d.count)} · returned: {String(d.returned_count)}
        </p>
        {items.map((p, i) => (
          <div key={i} className="text-xs border-l-2 border-slate-300 dark:border-slate-700 pl-2 py-1 space-y-1">
            <div className="flex flex-wrap gap-x-2 gap-y-1 text-muted-foreground">
              <span>page {String(p.page_number ?? "")}</span>
              <span>·</span>
              <span>text_length={String(p.text_length ?? 0)}</span>
              <span>·</span>
              <span>blocks={String(p.block_count ?? 0)}</span>
              <span>·</span>
              <span>tables={String(p.table_count ?? 0)}</span>
              <span>·</span>
              <span>images={String(p.image_count ?? 0)}</span>
            </div>
            <p className="font-mono break-all text-muted-foreground leading-snug">
              {String(p.text ?? "").slice(0, 150)}
              {String(p.text ?? "").length > 150 && "…"}
            </p>
          </div>
        ))}
      </div>
    );
  }

  if (kind === "tables") {
    return (
      <div className="space-y-2 max-h-96 overflow-y-auto pr-2">
        <p className="text-xs text-muted-foreground">
          total: {String(d.count)} · returned: {String(d.returned_count)}
        </p>
        {items.length === 0 && (
          <p className="text-xs text-muted-foreground">No tables found in this document.</p>
        )}
        {items.map((t, i) => {
          const rows = (t.rows as unknown[][]) ?? [];
          return (
            <div key={i} className="border border-slate-200 dark:border-slate-800 rounded p-2 space-y-1">
              <p className="text-xs font-mono text-muted-foreground">
                {String(t.table_id ?? `table-${i}`)} · page {String(t.page_number ?? "")} · {rows.length} rows · {t.source_backend as string}
              </p>
              <div className="overflow-x-auto">
                <table className="text-xs border-collapse">
                  <tbody>
                    {rows.slice(0, 8).map((row, ri) => (
                      <tr key={ri}>
                        {row.map((cell, ci) => (
                          <td key={ci} className="border border-slate-200 dark:border-slate-800 px-2 py-1 font-mono">
                            {String(cell ?? "")}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {rows.length > 8 && (
                  <p className="text-xs text-muted-foreground mt-1">… +{rows.length - 8} more rows</p>
                )}
              </div>
            </div>
          );
        })}
      </div>
    );
  }

  if (kind === "slices") {
    return (
      <div className="space-y-2 max-h-96 overflow-y-auto pr-2">
        <p className="text-xs text-muted-foreground">
          total: {String(d.count)}
        </p>
        {items.map((s, i) => (
          <div key={i} className="text-xs border-l-2 border-emerald-400 dark:border-emerald-700 pl-2 py-1 space-y-1">
            <div className="flex flex-wrap gap-x-2 gap-y-1">
              <span className="font-mono font-semibold">slice {String(s.slice_index ?? i)}</span>
              <span className="text-muted-foreground">·</span>
              <span className="px-1.5 py-0.5 rounded bg-emerald-100 dark:bg-emerald-900 text-emerald-700 dark:text-emerald-300">
                {String(s.slice_type ?? "?")}
              </span>
              <span className="text-muted-foreground">·</span>
              <span className="text-muted-foreground">pages {String(s.page_start ?? "")}-{String(s.page_end ?? "")}</span>
              <span className="text-muted-foreground">·</span>
              <span className="text-muted-foreground">{(s.block_ids as unknown[])?.length ?? 0} blocks</span>
              {s.confidence != null && (
                <>
                  <span className="text-muted-foreground">·</span>
                  <span className="text-muted-foreground">conf={(s.confidence as number).toFixed(2)}</span>
                </>
              )}
            </div>
            <p className="font-semibold break-words">
              {String(s.title ?? "").slice(0, 120)}
            </p>
            <p className="font-mono break-all text-muted-foreground leading-snug">
              {String(s.text ?? "").slice(0, 300)}
              {String(s.text ?? "").length > 300 && "…"}
            </p>
          </div>
        ))}
      </div>
    );
  }

  // ocr-blocks
  return (
    <div className="space-y-2 max-h-96 overflow-y-auto pr-2">
      <p className="text-xs text-muted-foreground">
        count: {String(d.count)}
      </p>
      {items.length === 0 && (
        <p className="text-xs text-muted-foreground">No OCR blocks (OCR was skipped or fell back to mock).</p>
      )}
      {items.map((b, i) => (
        <div key={i} className="text-xs border-l-2 border-blue-400 dark:border-blue-700 pl-2 py-1">
          <div className="flex gap-2 text-muted-foreground">
            <span className="font-mono">{String(b.block_id ?? "")}</span>
            <span>·</span>
            <span>page {String(b.page_number ?? "")}</span>
            <span>·</span>
            <span>backend={String(b.source_backend ?? "")}</span>
            {b.confidence != null && (
              <>
                <span>·</span>
                <span>conf={(b.confidence as number).toFixed(1)}</span>
              </>
            )}
          </div>
          <p className="font-mono break-all mt-1">{String(b.text ?? "")}</p>
        </div>
      ))}
    </div>
  );
}
