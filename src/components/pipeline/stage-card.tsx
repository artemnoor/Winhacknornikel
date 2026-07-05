"use client";

import { StageResult } from "@/lib/api";

// Monochrome Vercel-style status — no colors, only opacity/weight
const STATUS_STYLE: Record<string, { dot: string; text: string; label: string }> = {
  pending: { dot: "bg-muted-foreground/20", text: "text-muted-foreground/50", label: "—" },
  running: { dot: "bg-foreground animate-pulse", text: "text-foreground", label: "running" },
  ok: { dot: "bg-foreground", text: "text-foreground", label: "done" },
  skipped: { dot: "bg-muted-foreground/40", text: "text-muted-foreground", label: "skip" },
  mock: { dot: "bg-muted-foreground/60", text: "text-muted-foreground", label: "mock" },
  err: { dot: "bg-destructive", text: "text-destructive", label: "error" },
};

export function StageCard({ stage }: { stage: StageResult }) {
  const status = stage?.status ?? "pending";
  const style = STATUS_STYLE[status] ?? STATUS_STYLE.pending;
  const elapsed = stage?.elapsedMs && stage.elapsedMs > 0 ? `${stage.elapsedMs.toFixed(0)}ms` : "";

  return (
    <div className="flex items-center gap-2 py-1.5">
      <div className={`h-1.5 w-1.5 rounded-full shrink-0 ${style.dot}`} />
      <span className={`text-xs font-medium ${style.text}`}>
        {stage?.module ?? "—"}
      </span>
      <span className="text-[10px] text-muted-foreground/50">{style.label}</span>
      {elapsed && (
        <span className="text-[10px] text-muted-foreground/40 ml-auto font-mono">{elapsed}</span>
      )}
    </div>
  );
}
