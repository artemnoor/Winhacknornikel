"use client";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { HistoryEntry, PipelineSummary } from "@/lib/use-pipeline";
import { Trash2, GitCompareArrows } from "lucide-react";
import { useState } from "react";

interface HistoryPanelProps {
  history: HistoryEntry[];
  onClear: () => void;
  currentSummary: PipelineSummary | null;
}

export function HistoryPanel({ history, onClear, currentSummary }: HistoryPanelProps) {
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());

  const toggleSelect = (id: string) => {
    setSelectedIds((s) => {
      const next = new Set(s);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
        // Max 2 selected for compare.
        if (next.size > 2) {
          const first = next.values().next().value;
          if (first) next.delete(first);
        }
      }
      return next;
    });
  };

  const selectedEntries = history.filter((h) => selectedIds.has(h.id));

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between space-y-0">
        <CardTitle className="text-sm">История запусков</CardTitle>
        {history.length > 0 && (
          <Button variant="ghost" size="sm" onClick={onClear} className="h-7 text-xs">
            <Trash2 className="h-3 w-3 mr-1" /> Clear
          </Button>
        )}
      </CardHeader>
      <CardContent className="space-y-2">
        {history.length === 0 && (
          <p className="text-xs text-muted-foreground">
            После запуска pipeline здесь появятся последние 5 запусков. Сохраняются в localStorage.
          </p>
        )}
        {history.map((entry) => (
          <button
            key={entry.id}
            onClick={() => toggleSelect(entry.id)}
            className={`w-full text-left text-xs p-2 rounded border transition-colors ${
              selectedIds.has(entry.id)
                ? "border-emerald-500 bg-emerald-50 dark:bg-emerald-950"
                : "border-slate-200 dark:border-slate-800 hover:bg-slate-100 dark:hover:bg-slate-900"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium truncate">{entry.filename}</span>
              <span className="text-muted-foreground shrink-0">
                {new Date(entry.timestamp).toLocaleTimeString("ru-RU", { hour12: false })}
              </span>
            </div>
            <div className="flex flex-wrap gap-1 mt-1 text-muted-foreground">
              <span>{entry.summary?.page_count ?? "—"}p</span>
              <span>·</span>
              <span>{entry.summary?.block_count ?? "—"}b</span>
              <span>·</span>
              <span>{entry.summary?.slice_count ?? "—"}s</span>
              <span>·</span>
              <span>{entry.summary?.ocr_status ?? "—"}</span>
              <span>·</span>
              <span>
                {typeof entry.summary?.total_elapsed_ms === "number"
                  ? `${entry.summary.total_elapsed_ms.toFixed(0)}ms`
                  : "—"}
              </span>
            </div>
          </button>
        ))}

        {/* Compare button */}
        {selectedEntries.length === 2 && (
          <CompareView
            left={selectedEntries[0]}
            right={selectedEntries[1]}
            currentSummary={currentSummary}
          />
        )}
        {selectedEntries.length === 1 && (
          <p className="text-xs text-muted-foreground italic">
            Выберите ещё один запуск для сравнения
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function CompareView({
  left,
  right,
  currentSummary,
}: {
  left: HistoryEntry;
  right: HistoryEntry;
  currentSummary: PipelineSummary | null;
}) {
  const fields: { key: keyof PipelineSummary; label: string; format: (v: unknown) => string }[] = [
    { key: "page_count", label: "Pages", format: (v) => String(v) },
    { key: "block_count", label: "Blocks", format: (v) => String(v) },
    { key: "ocr_status", label: "OCR", format: (v) => String(v) },
    { key: "ocr_block_count", label: "OCR blocks", format: (v) => String(v) },
    { key: "slice_count", label: "Slices", format: (v) => String(v) },
    {
      key: "total_elapsed_ms",
      label: "Time",
      format: (v) => typeof v === "number" ? `${v.toFixed(0)}ms` : "—",
    },
  ];

  return (
    <div className="mt-3 p-3 border rounded-lg bg-slate-50 dark:bg-slate-900 space-y-2">
      <div className="flex items-center gap-2 text-xs font-medium">
        <GitCompareArrows className="h-4 w-4" />
        Сравнение
      </div>
      <table className="w-full text-xs">
        <thead>
          <tr className="text-muted-foreground">
            <th className="text-left font-normal py-1"></th>
            <th className="text-right font-normal py-1 truncate max-w-[80px]">
              {left.filename.slice(0, 12)}
            </th>
            <th className="text-right font-normal py-1 truncate max-w-[80px]">
              {right.filename.slice(0, 12)}
            </th>
            <th className="text-right font-normal py-1">Δ</th>
          </tr>
        </thead>
        <tbody>
          {fields.map(({ key, label, format }) => {
            const lv = left.summary[key];
            const rv = right.summary[key];
            const lnum = typeof lv === "number" ? lv : 0;
            const rnum = typeof rv === "number" ? rv : 0;
            const diff = rnum - lnum;
            const diffStr = diff > 0 ? `+${diff}` : String(diff);
            const diffColor =
              diff > 0
                ? "text-emerald-600"
                : diff < 0
                ? "text-red-600"
                : "text-muted-foreground";
            return (
              <tr key={String(key)} className="border-t border-slate-200 dark:border-slate-800">
                <td className="py-1 text-muted-foreground">{label}</td>
                <td className="py-1 text-right font-mono">{format(lv)}</td>
                <td className="py-1 text-right font-mono">{format(rv)}</td>
                <td className={`py-1 text-right font-mono ${diffColor}`}>
                  {typeof lv === "number" && typeof rv === "number" ? diffStr : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
