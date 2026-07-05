"use client";

import { ScrollArea } from "@/components/ui/scroll-area";

export interface LogEntry {
  ts: string;
  message: string;
  level: "info" | "ok" | "err" | "warn";
}

export function LogConsole({ log }: { log: LogEntry[] }) {
  return (
    <ScrollArea className="h-48 w-full rounded-lg border border-border bg-secondary/20">
      <div className="p-3 font-mono text-[11px] space-y-0.5">
        {log.map((entry, i) => (
          <div key={i} className="flex gap-2 leading-tight">
            <span className="text-muted-foreground/40 shrink-0">{entry.ts}</span>
            <span className="text-muted-foreground">{entry.message}</span>
          </div>
        ))}
      </div>
    </ScrollArea>
  );
}
