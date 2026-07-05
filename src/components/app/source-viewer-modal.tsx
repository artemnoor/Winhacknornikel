"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchSlices, fetchEntitiesByDocument, EntityItem, SlicerSlice } from "@/lib/api";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Loader2, X, FileText, ArrowUp, Search } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";

const TYPE_COLORS: Record<string, { bg: string; text: string; border: string; label: string }> = {
  Material:     { bg: "#fef3c7", text: "#92400e", border: "#fbbf24", label: "Материал" },
  Process:      { bg: "#dbeafe", text: "#1e40af", border: "#3b82f6", label: "Процесс" },
  Equipment:    { bg: "#ffedd5", text: "#9a3412", border: "#f97316", label: "Оборудование" },
  Property:     { bg: "#cffafe", text: "#155e75", border: "#06b6d4", label: "Свойство" },
  Parameter:    { bg: "#ede9fe", text: "#5b21b6", border: "#8b5cf6", label: "Параметр" },
  Result:       { bg: "#dcfce7", text: "#166534", border: "#22c55e", label: "Результат" },
  Publication:  { bg: "#f1f5f9", text: "#334155", border: "#64748b", label: "Публикация" },
  Facility:     { bg: "#e0e7ff", text: "#3730a3", border: "#6366f1", label: "Предприятие" },
  Geography:    { bg: "#d1fae5", text: "#065f46", border: "#10b981", label: "География" },
  Experiment:   { bg: "#f3e8ff", text: "#6b21a8", border: "#a855f7", label: "Эксперимент" },
  Claim:        { bg: "#ffe4e6", text: "#9f1239", border: "#f43f5e", label: "Утверждение" },
  Expert:       { bg: "#ccfbf1", text: "#115e59", border: "#14b8a6", label: "Эксперт" },
  Unit:         { bg: "#f4f4f5", text: "#3f3f46", border: "#a1a1aa", label: "Единица" },
  Unknown:      { bg: "#f9fafb", text: "#4b5563", border: "#9ca3af", label: "Неизвестно" },
};

function getColor(type: string) { return TYPE_COLORS[type] ?? TYPE_COLORS.Unknown; }

interface Props {
  documentId: string;
  sliceId: string;
  page: number;
  highlightText?: string;
  onClose: () => void;
}

/**
 * Source Viewer Modal — shows the FULL document text (all slices concatenated)
 * with entity highlights. When `sliceId` is provided, scrolls to that slice
 * and highlights it with a yellow background. If `highlightText` is given,
 * that exact text is highlighted with a stronger yellow inside the slice.
 */
export function SourceViewerModal({ documentId, sliceId, page, highlightText, onClose }: Props) {
  const [loading, setLoading] = useState(true);
  const [slices, setSlices] = useState<SlicerSlice[]>([]);
  const [entities, setEntities] = useState<EntityItem[]>([]);
  const [search, setSearch] = useState("");
  const sliceRefs = useRef<Map<string, HTMLDivElement>>(new Map());

  const load = useCallback(async () => {
    if (!documentId) return;
    setLoading(true);
    try {
      const [slR, enR] = await Promise.all([
        fetchSlices(documentId),
        fetchEntitiesByDocument(documentId),
      ]);
      const slData = slR.data as any;
      const slItems: SlicerSlice[] = slData?.items ?? slData?.slices ?? [];
      setSlices(slItems);
      const entItems = (enR.data as any)?.items ?? [];
      setEntities(entItems);

      // === Fallback: if sliceId is actually an entity_id, find the slice_id ===
      // LLM sometimes confuses entity_id with slice_id. We look up the entity
      // by id and use its slice_id instead.
      if (sliceId && sliceId.startsWith("entity-")) {
        const ent = entItems.find((e: EntityItem) => e.entity_id === sliceId);
        if (ent?.slice_id) {
          // Update the target slice id
          // (we can't change the prop, but we can use a state override)
          setEffectiveSliceId(ent.slice_id);
          if (!highlightText && ent.raw_text) {
            setEffectiveHighlight(ent.raw_text);
          }
        }
      } else if (sliceId) {
        setEffectiveSliceId(sliceId);
      }
      if (highlightText) {
        setEffectiveHighlight(highlightText);
      }
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  }, [documentId, sliceId, highlightText]);

  const [effectiveSliceId, setEffectiveSliceId] = useState<string>("");
  const [effectiveHighlight, setEffectiveHighlight] = useState<string | undefined>(undefined);

  useEffect(() => { load(); }, [load]);

  // Scroll to target slice after data loads
  useEffect(() => {
    if (!loading && effectiveSliceId) {
      const t = setTimeout(() => {
        const el = sliceRefs.current.get(effectiveSliceId);
        if (el) {
          el.scrollIntoView({ behavior: "smooth", block: "center" });
          el.classList.add("target-highlight");
          setTimeout(() => {
            el.classList.remove("target-highlight");
          }, 4000);
        }
      }, 200);
      return () => clearTimeout(t);
    }
  }, [loading, effectiveSliceId]);

  // Group entities by slice
  const entitiesBySlice = useMemo(() => {
    const map = new Map<string, EntityItem[]>();
    for (const e of entities) {
      const arr = map.get(e.slice_id) ?? [];
      arr.push(e);
      map.set(e.slice_id, arr);
    }
    return map;
  }, [entities]);

  const filteredSlices = useMemo(() => {
    if (!search.trim()) return slices;
    const q = search.toLowerCase();
    return slices.filter(s =>
      (s.text || "").toLowerCase().includes(q) ||
      (s.title || "").toLowerCase().includes(q)
    );
  }, [slices, search]);

  // Render a slice's text with entity highlights + optional quoted-fragment highlight
  const renderSliceText = (slice: SlicerSlice) => {
    const text = slice.text || "";
    const sliceEntities = entitiesBySlice.get(slice.slice_id) ?? [];

    // Build spans for entities
    const spans: Array<{ start: number; end: number; entity: EntityItem }> = [];
    for (const e of sliceEntities) {
      const s = Number(e.start_char);
      const en = Number(e.end_char);
      if (Number.isFinite(s) && Number.isFinite(en) && s >= 0 && en > s && en <= text.length) {
        spans.push({ start: s, end: en, entity: e });
      }
    }

    // Also build highlight spans for the quoted fragment (effectiveHighlight)
    let highlightSpans: Array<{ start: number; end: number }> = [];
    const hlText = effectiveHighlight || highlightText;
    if (hlText && hlText.length >= 3) {
      const lower = text.toLowerCase();
      const hl = hlText.toLowerCase();
      let idx = lower.indexOf(hl);
      while (idx >= 0) {
        highlightSpans.push({ start: idx, end: idx + hl.length });
        idx = lower.indexOf(hl, idx + hl.length);
      }
    }

    // Merge entity spans + highlight spans (highlights take priority)
    spans.sort((a, b) => a.start - b.start || b.entity.confidence - a.entity.confidence);
    const seen: Set<number> = new Set();
    const filteredEntitySpans = spans.filter(s => {
      let overlap = false;
      for (let i = s.start; i < s.end; i++) {
        if (seen.has(i)) { overlap = true; break; }
      }
      if (overlap) return false;
      for (let i = s.start; i < s.end; i++) seen.add(i);
      return true;
    });

    type Seg = { start: number; end: number; type: "plain" | "entity" | "highlight"; entity?: EntityItem };
    const segs: Seg[] = [];

    const charType: Array<"plain" | "entity" | "highlight"> = new Array(text.length).fill("plain");
    const charEntity: Array<EntityItem | null> = new Array(text.length).fill(null);

    for (const hs of highlightSpans) {
      for (let i = hs.start; i < hs.end; i++) charType[i] = "highlight";
    }
    for (const es of filteredEntitySpans) {
      for (let i = es.start; i < es.end; i++) {
        if (charType[i] !== "highlight") {
          charType[i] = "entity";
          charEntity[i] = es.entity;
        }
      }
    }

    let i = 0;
    while (i < text.length) {
      const t = charType[i];
      const e = charEntity[i];
      let j = i + 1;
      while (j < text.length && charType[j] === t && charEntity[j] === e) j++;
      segs.push({ start: i, end: j, type: t, entity: e ?? undefined });
      i = j;
    }

    return segs.map((seg, idx) => {
      const slice = text.slice(seg.start, seg.end);
      if (seg.type === "highlight") {
        return (
          <mark
            key={`hl-${idx}`}
            className="bg-amber-300 text-foreground px-0.5 rounded-sm font-medium"
            title={hlText ? `Цитата: "${hlText.slice(0, 80)}${hlText.length > 80 ? "…" : ""}"` : undefined}
          >
            {slice}
          </mark>
        );
      }
      if (seg.type === "entity" && seg.entity) {
        const c = getColor(seg.entity.entity_type);
        return (
          <span
            key={`en-${idx}`}
            style={{
              backgroundColor: c.bg,
              color: c.text,
              borderBottom: `2px solid ${c.border}`,
              borderRadius: "2px",
              padding: "0 2px",
            }}
            title={`${c.label}: ${seg.entity.raw_text} (${Math.round(seg.entity.confidence * 100)}%)`}
          >
            {slice}
          </span>
        );
      }
      return <span key={`pl-${idx}`}>{slice}</span>;
    });
  };

  const renderTableSlice = (slice: SlicerSlice) => {
    const td = (slice as any).table_data;
    if (!td || !Array.isArray(td.all_rows) || td.all_rows.length === 0) return null;
    const header = td.header && Array.isArray(td.header) && td.header.length > 0 ? td.header : null;
    const body = header ? td.rows : td.all_rows;
    return (
      <div className="overflow-x-auto my-2 border border-border rounded">
        <table className="w-full text-xs border-collapse">
          {header && (
            <thead>
              <tr>
                {header.map((h: string, i: number) => (
                  <th key={i} className="border border-border bg-secondary/40 px-2 py-1 text-left font-semibold whitespace-nowrap">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
          )}
          <tbody>
            {body.map((row: string[], ri: number) => (
              <tr key={ri} className="even:bg-secondary/10">
                {Array.isArray(row) && row.map((cell: string, ci: number) => (
                  <td key={ci} className="border border-border px-2 py-1 whitespace-nowrap">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  };

  const isTargetSlice = (s: SlicerSlice) => s.slice_id === effectiveSliceId;

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-5xl h-[90vh] p-0 flex flex-col gap-0">
        {/* Header */}
        <DialogHeader className="px-6 py-3 border-b border-border shrink-0 space-y-0">
          <div className="flex items-center justify-between">
            <DialogTitle className="text-sm flex items-center gap-2">
              <FileText className="h-4 w-4 text-muted-foreground" />
              Источник: документ
              {page > 0 && <span className="text-muted-foreground">· стр. {page}</span>}
            </DialogTitle>
            <Button variant="ghost" size="sm" className="h-7 w-7 p-0" onClick={onClose}>
              <X className="h-4 w-4" />
            </Button>
          </div>
          {(effectiveHighlight || highlightText) && (
            <p className="text-[11px] text-muted-foreground mt-1">
              Цитата: <span className="italic">«{(effectiveHighlight || highlightText)!.slice(0, 120)}{(effectiveHighlight || highlightText)!.length > 120 ? "…" : ""}»</span>
            </p>
          )}
        </DialogHeader>

        {/* Search */}
        <div className="px-6 py-2 border-b border-border shrink-0">
          <div className="relative max-w-md">
            <Search className="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
            <Input
              placeholder="Поиск по тексту источника…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="h-8 pl-7 text-xs"
            />
          </div>
        </div>

        {/* Body — scrollable document text */}
        <div className="flex-1 overflow-y-auto px-6 py-4 min-h-0">
          {loading ? (
            <div className="flex items-center gap-2 text-sm text-muted-foreground py-12 justify-center">
              <Loader2 className="h-4 w-4 animate-spin" /> Загрузка документа…
            </div>
          ) : slices.length === 0 ? (
            <div className="text-sm text-muted-foreground py-12 text-center">
              Нет слайсов для этого документа.
            </div>
          ) : (
            <div className="space-y-0 max-w-3xl mx-auto">
              {filteredSlices.map((slice, idx) => {
                const td = (slice as any).table_data;
                const isTable = td && Array.isArray(td.all_rows) && td.all_rows.length > 0;
                const isTarget = isTargetSlice(slice);
                return (
                  <div
                    key={slice.slice_id}
                    ref={(el) => {
                      if (el) sliceRefs.current.set(slice.slice_id, el);
                    }}
                    className={`transition-all duration-500 ${
                      isTarget ? "target-highlight rounded-lg p-3 my-2" : ""
                    }`}
                  >
                    {idx > 0 && !isTarget && (
                      <div className="flex items-center gap-2 my-3">
                        <div className="flex-1 h-px bg-border" />
                        <span className="text-[9px] text-muted-foreground font-mono">
                          слайс {slice.slice_index ?? idx + 1} · стр. {slice.page_start}
                          {slice.page_end !== slice.page_start ? `-${slice.page_end}` : ""}
                          {isTable ? " · таблица" : ""}
                        </span>
                        <div className="flex-1 h-px bg-border" />
                      </div>
                    )}
                    {isTarget && (
                      <div className="flex items-center gap-2 mb-2 text-[10px] text-amber-700 dark:text-amber-400 font-medium">
                        <span className="px-2 py-0.5 rounded-full bg-amber-200 dark:bg-amber-900">
                          ⭐ Источник ответа · стр. {slice.page_start}
                        </span>
                      </div>
                    )}
                    {isTable ? (
                      <div className="text-sm">
                        <p className="text-xs text-muted-foreground mb-1 italic">{slice.title}</p>
                        {renderTableSlice(slice)}
                      </div>
                    ) : (
                      <div className="text-sm leading-relaxed whitespace-pre-wrap break-words">
                        {renderSliceText(slice)}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-2 border-t border-border shrink-0 flex items-center justify-between">
          <span className="text-[10px] text-muted-foreground">
            {slices.length} слайсов · {entities.length} сущностей
          </span>
          <Button
            variant="ghost"
            size="sm"
            className="h-7 text-xs"
            onClick={() => {
              const dialog = document.querySelector("[role='dialog']");
              const scrollArea = dialog?.querySelector(".overflow-y-auto");
              if (scrollArea) scrollArea.scrollTop = 0;
            }}
          >
            <ArrowUp className="h-3 w-3 mr-1" /> Наверх
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
