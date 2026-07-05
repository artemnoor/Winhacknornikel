"use client";

import { useEffect, useState } from "react";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Loader2, AlertTriangle, ShieldCheck, FileText, ChevronRight } from "lucide-react";
import {
  fetchContradictionsByDocument, fetchEntitiesByDocument,
  EntityItem, ContradictionItem,
} from "@/lib/api";

interface Props {
  documentId: string;
  onOpenSource: (target: { documentId: string; sliceId: string; page: number; highlightText?: string }) => void;
}

const TYPE_COLORS: Record<string, { bg: string; text: string; border: string; label: string }> = {
  Material:     { bg: "#fef3c7", text: "#92400e", border: "#fbbf24", label: "Материал" },
  Process:      { bg: "#dbeafe", text: "#1e40af", border: "#3b82f6", label: "Процесс" },
  Equipment:    { bg: "#ffedd5", text: "#9a3412", border: "#f97316", label: "Оборудование" },
  Property:     { bg: "#cffafe", text: "#155e75", border: "#06b6d4", label: "Свойство" },
  Parameter:    { bg: "#ede9fe", text: "#5b21b6", border: "#8b5cf6", label: "Параметр" },
  Result:       { bg: "#dcfce7", text: "#166534", border: "#22c55e", label: "Результат" },
  Unknown:      { bg: "#f9fafb", text: "#4b5563", border: "#9ca3af", label: "Неизвестно" },
};

function getColor(type: string) { return TYPE_COLORS[type] ?? TYPE_COLORS.Unknown; }

export function FactsPage({ documentId, onOpenSource }: Props) {
  const [loading, setLoading] = useState(true);
  const [contradictions, setContradictions] = useState<ContradictionItem[]>([]);
  const [entities, setEntities] = useState<EntityItem[]>([]);

  useEffect(() => {
    if (!documentId) { setLoading(false); return; }
    setLoading(true);
    Promise.all([
      fetchContradictionsByDocument(documentId),
      fetchEntitiesByDocument(documentId),
    ]).then(([coR, enR]) => {
      setContradictions(((coR.data as any)?.items ?? []).slice(0, 100));
      setEntities(((enR.data as any)?.items ?? []).filter((e: EntityItem) => e.confidence < 0.7).slice(0, 50));
    }).finally(() => setLoading(false));
  }, [documentId]);

  if (loading) return (
    <div className="flex items-center gap-2 text-sm text-muted-foreground py-12 justify-center h-full">
      <Loader2 className="h-4 w-4 animate-spin" /> Загрузка…
    </div>
  );
  if (!documentId) return (
    <div className="h-full flex items-center justify-center">
      <div className="text-center">
        <AlertTriangle className="h-8 w-8 mx-auto mb-3 text-muted-foreground opacity-40" />
        <p className="text-sm text-muted-foreground">Выберите документ в боковой панели</p>
      </div>
    </div>
  );

  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-4xl mx-auto px-6 py-6 space-y-6">
        {/* Contradictions */}
        <Card className="p-5">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-sm font-semibold flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-red-500" />
              Противоречия ({contradictions.length})
            </h3>
          </div>
          <div className="space-y-2">
            {contradictions.length === 0 && (
              <p className="text-xs text-muted-foreground italic">Противоречий не найдено.</p>
            )}
            {contradictions.map((c, i) => (
              <div
                key={i}
                className={`border-l-2 pl-3 py-2 ${
                  c.severity === "high" ? "border-l-red-500" :
                  c.severity === "medium" ? "border-l-amber-500" : "border-l-yellow-500"
                }`}
              >
                <div className="flex items-center gap-2 text-xs flex-wrap">
                  <Badge variant="outline" className="text-[9px]">{c.contradiction_type}</Badge>
                  <span className="text-muted-foreground">severity: {c.severity}</span>
                  <span className="text-muted-foreground">·</span>
                  <span className="text-muted-foreground">conf: {c.confidence?.toFixed(0)}%</span>
                  {c.slice_id && (
                    <button
                      onClick={() => onOpenSource({
                        documentId,
                        sliceId: c.slice_id,
                        page: c.page || 1,
                        highlightText: c.evidence_texts?.[0],
                      })}
                      className="source-ref-chip ml-auto"
                      title="Открыть источник"
                    >
                      <FileText className="h-2.5 w-2.5" />
                      стр.{c.page}
                    </button>
                  )}
                </div>
                <p className="text-xs mt-1">{c.conflict_reason}</p>
                {c.evidence_texts?.length > 0 && (
                  <p className="text-[10px] text-muted-foreground mt-1 italic">
                    «{c.evidence_texts[0].slice(0, 150)}{c.evidence_texts[0].length > 150 ? "…" : ""}»
                  </p>
                )}
              </div>
            ))}
          </div>
        </Card>

        {/* Facts needing review */}
        <Card className="p-5">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-sm font-semibold flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-amber-500" />
              Факты на проверке ({entities.length})
            </h3>
          </div>
          <div className="space-y-2">
            {entities.length === 0 && (
              <p className="text-xs text-muted-foreground italic">Все факты имеют высокую уверенность.</p>
            )}
            {entities.map((e, i) => {
              const c = getColor(e.entity_type);
              return (
                <button
                  key={i}
                  onClick={() => e.slice_id && onOpenSource({
                    documentId,
                    sliceId: e.slice_id,
                    page: e.page || 1,
                    highlightText: e.raw_text,
                  })}
                  className="w-full flex items-center gap-2 p-2 border border-border rounded-lg text-xs hover:bg-secondary/30 transition-colors text-left"
                >
                  <span
                    className="px-1.5 py-0.5 rounded text-[10px] font-medium shrink-0"
                    style={{ background: c.bg, color: c.text, border: `1px solid ${c.border}` }}
                  >
                    {c.label}
                  </span>
                  <span className="font-medium truncate flex-1">{e.raw_text}</span>
                  <span className="text-muted-foreground shrink-0">conf: {(e.confidence * 100).toFixed(0)}%</span>
                  <span className="text-muted-foreground shrink-0">стр. {e.page}</span>
                  <ChevronRight className="h-3 w-3 text-muted-foreground shrink-0" />
                </button>
              );
            })}
          </div>
        </Card>
      </div>
    </div>
  );
}
