"use client";

import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";

export function RawJsonPanel({ responses }: { responses: Record<string, unknown> }) {
  const keys = Object.keys(responses);
  if (keys.length === 0) return null;

  return (
    <Accordion type="single" collapsible className="w-full">
      {keys.map((k) => {
        const json = JSON.stringify(responses[k], null, 2);
        const truncated = json.length > 50000 ? json.slice(0, 50000) + "\n…(truncated)" : json;
        return (
          <AccordionItem key={k} value={k}>
            <AccordionTrigger className="font-mono text-sm">
              {k} <span className="text-xs text-muted-foreground ml-2">({(json.length / 1024).toFixed(1)} KB)</span>
            </AccordionTrigger>
            <AccordionContent>
              <pre className="text-xs bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 rounded p-3 overflow-auto max-h-96 font-mono">
                {truncated}
              </pre>
            </AccordionContent>
          </AccordionItem>
        );
      })}
    </Accordion>
  );
}
