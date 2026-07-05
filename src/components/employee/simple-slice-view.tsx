"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  fetchSlices, fetchEntitiesByDocument, fetchRelationsByDocument,
  EntityItem, RelationItem, SlicerSlice, apiFetch,
} from "@/lib/api";
import { EntityGraphDrawer } from "@/components/pipeline/entity-graph-drawer";
import {
  Loader2, Search, Plus, X, Pencil, Trash2, ChevronDown, RefreshCw,
} from "lucide-react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";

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

const TYPE_KEYS = Object.keys(TYPE_COLORS);

function getColor(type: string) { return TYPE_COLORS[type] ?? TYPE_COLORS.Unknown; }

interface HighlightSpan {
  start: number;
  end: number;
  entity: EntityItem;
}

interface AddEntityRequest {
  slice_id: string;
  page: number;
  raw_text: string;
  start_char: number;
  end_char: number;
  entity_type: string;
}

interface EntityEditPopup {
  entity: EntityItem;
  x: number;
  y: number;
}

interface AddEntityPopup {
  sliceId: string;
  page: number;
  text: string;
  startChar: number;
  endChar: number;
  x: number;
  y: number;
}

export function SimpleSliceView({ documentId }: { documentId: string }) {
  const [loading, setLoading] = useState(true);
  const [slices, setSlices] = useState<SlicerSlice[]>([]);
  const [entities, setEntities] = useState<EntityItem[]>([]);
  const [relations, setRelations] = useState<RelationItem[]>([]);
  const [search, setSearch] = useState("");
  const [drawerEntityId, setDrawerEntityId] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editPopup, setEditPopup] = useState<EntityEditPopup | null>(null);
  const [addPopup, setAddPopup] = useState<AddEntityPopup | null>(null);
  const [saving, setSaving] = useState(false);
  const [pipelineRunning, setPipelineRunning] = useState(false);
  const [lastEntitiesCount, setLastEntitiesCount] = useState(0);
  const pollRef = useRef<NodeJS.Timeout | null>(null);

  const load = useCallback(async () => {
    if (!documentId) return;
    setLoading(true);
    try {
      const [slR, enR, reR] = await Promise.all([
        fetchSlices(documentId),
        fetchEntitiesByDocument(documentId),
        fetchRelationsByDocument(documentId),
      ]);
      const slData = slR.data as any;
      const slItems: SlicerSlice[] = slData?.items ?? slData?.slices ?? [];
      setSlices(slItems);
      const newEntities = (enR.data as any)?.items ?? [];
      setEntities(newEntities);
      setRelations((reR.data as any)?.items ?? []);

      // If we have slices but no entities yet, pipeline is still running.
      // Auto-poll every 3s for new entities.
      if (slItems.length > 0 && newEntities.length === 0) {
        setPipelineRunning(true);
      } else if (newEntities.length > 0 && lastEntitiesCount === 0) {
        // First time we got entities — pipeline finished entities stage.
        setPipelineRunning(false);
      } else if (newEntities.length !== lastEntitiesCount) {
        // Entity count changed (e.g. user added/removed)
        setLastEntitiesCount(newEntities.length);
      }
      setLastEntitiesCount(newEntities.length);
    } catch (e) { console.error(e); }
    finally { setLoading(false); }
  }, [documentId, lastEntitiesCount]);

  useEffect(() => { load(); }, [load]);

  // Auto-refresh while pipeline is running
  useEffect(() => {
    if (pipelineRunning) {
      pollRef.current = setInterval(() => { load(); }, 4000);
    } else if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
    return () => {
      if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; }
    };
  }, [pipelineRunning, load]);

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

  // === Render slice text with highlighted entity spans ===
  const renderSliceText = (slice: SlicerSlice) => {
    const text = slice.text || "";
    const sliceEntities = entitiesBySlice.get(slice.slice_id) ?? [];

    // Build spans (only entities with valid start/end)
    const spans: HighlightSpan[] = [];
    for (const e of sliceEntities) {
      const s = Number(e.start_char);
      const en = Number(e.end_char);
      if (Number.isFinite(s) && Number.isFinite(en) && s >= 0 && en > s && en <= text.length) {
        spans.push({ start: s, end: en, entity: e });
      }
    }

    if (spans.length === 0) return <span>{text}</span>;

    // Sort by start, deduplicate overlapping (keep highest confidence)
    spans.sort((a, b) => a.start - b.start || b.entity.confidence - a.entity.confidence);
    const seen: Set<number> = new Set();
    const filtered = spans.filter(s => {
      let overlap = false;
      for (let i = s.start; i < s.end; i++) {
        if (seen.has(i)) { overlap = true; break; }
      }
      if (overlap) return false;
      for (let i = s.start; i < s.end; i++) seen.add(i);
      return true;
    });

    // Render text with highlighted spans
    const parts: React.ReactNode[] = [];
    let lastEnd = 0;
    for (const sp of filtered) {
      if (sp.start > lastEnd) {
        parts.push(<span key={`t-${lastEnd}`}>{text.slice(lastEnd, sp.start)}</span>);
      }
      const c = getColor(sp.entity.entity_type);
      const isUser = sp.entity.extraction_method === "dictionary" && sp.entity.confidence === 1.0;
      parts.push(
        <span
          key={`h-${sp.start}`}
          onClick={(ev) => {
            ev.stopPropagation();
            const rect = (ev.target as HTMLElement).getBoundingClientRect();
            setEditPopup({
              entity: sp.entity,
              x: rect.left,
              y: rect.bottom + 4,
            });
          }}
          style={{
            backgroundColor: c.bg,
            color: c.text,
            borderBottom: `2px solid ${c.border}`,
            cursor: "pointer",
            borderRadius: "2px",
            padding: "0 2px",
            fontWeight: isUser ? 600 : 400,
          }}
          title={`${c.label}: ${sp.entity.raw_text} (${Math.round(sp.entity.confidence * 100)}%) — клик чтобы изменить`}
        >
          {text.slice(sp.start, sp.end)}
        </span>
      );
      lastEnd = sp.end;
    }
    if (lastEnd < text.length) {
      parts.push(<span key={`t-${lastEnd}`}>{text.slice(lastEnd)}</span>);
    }
    return parts;
  };

  // === Render a table slice as an actual <table> ===
  const renderTableSlice = (slice: SlicerSlice) => {
    const td = (slice as any).table_data;
    if (!td || !Array.isArray(td.all_rows) || td.all_rows.length === 0) {
      return null;
    }
    const header = td.header && Array.isArray(td.header) && td.header.length > 0
      ? td.header
      : null;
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
                    {/* Highlight entities inside table cells */}
                    {highlightCellText(cell, slice.slice_id, ri, ci)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  };

  // Highlight entity text inside a table cell.
  // We do a case-insensitive search for each entity's raw_text within the cell.
  const highlightCellText = (cellText: string, sliceId: string, rowIdx: number, colIdx: number) => {
    const cellEntities = (entitiesBySlice.get(sliceId) ?? []).filter(e =>
      cellText.toLowerCase().includes((e.raw_text || "").toLowerCase()) && e.raw_text && e.raw_text.length >= 2
    );
    if (cellEntities.length === 0) return <span>{cellText}</span>;
    // Find all matches
    const matches: { start: number; end: number; entity: EntityItem }[] = [];
    const lowerCell = cellText.toLowerCase();
    for (const e of cellEntities) {
      const lower = (e.raw_text || "").toLowerCase();
      let idx = lowerCell.indexOf(lower);
      while (idx >= 0) {
        matches.push({ start: idx, end: idx + lower.length, entity: e });
        idx = lowerCell.indexOf(lower, idx + lower.length);
      }
    }
    matches.sort((a, b) => a.start - b.start || b.entity.confidence - a.entity.confidence);
    // Dedup overlapping
    const seen: Set<number> = new Set();
    const filtered = matches.filter(m => {
      for (let i = m.start; i < m.end; i++) if (seen.has(i)) return false;
      for (let i = m.start; i < m.end; i++) seen.add(i);
      return true;
    });
    if (filtered.length === 0) return <span>{cellText}</span>;
    const parts: React.ReactNode[] = [];
    let lastEnd = 0;
    for (const m of filtered) {
      if (m.start > lastEnd) parts.push(<span key={`c-${lastEnd}`}>{cellText.slice(lastEnd, m.start)}</span>);
      const c = getColor(m.entity.entity_type);
      parts.push(
        <span
          key={`e-${m.start}-${rowIdx}-${colIdx}`}
          onClick={(ev) => {
            ev.stopPropagation();
            const rect = (ev.target as HTMLElement).getBoundingClientRect();
            setEditPopup({ entity: m.entity, x: rect.left, y: rect.bottom + 4 });
          }}
          style={{
            backgroundColor: c.bg, color: c.text, borderBottom: `2px solid ${c.border}`,
            cursor: "pointer", borderRadius: "2px", padding: "0 2px",
          }}
          title={`${c.label}: ${m.entity.raw_text} — клик чтобы изменить`}
        >
          {cellText.slice(m.start, m.end)}
        </span>
      );
      lastEnd = m.end;
    }
    if (lastEnd < cellText.length) parts.push(<span key={`c-${lastEnd}`}>{cellText.slice(lastEnd)}</span>);
    return parts;
  };

  // === Handle text selection → show "add entity" popup ===
  const handleTextSelection = (slice: SlicerSlice) => {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed || sel.rangeCount === 0) return;
    const text = sel.toString().trim();
    if (!text || text.length < 2) return;
    // Check selection is within this slice's text container — we use the data-slice-id attribute
    const range = sel.getRangeAt(0);
    const container = range.commonAncestorContainer;
    let el: HTMLElement | null = container.nodeType === 1 ? (container as HTMLElement) : container.parentElement;
    let sliceEl: HTMLElement | null = null;
    while (el) {
      if (el.dataset && el.dataset.sliceId === slice.slice_id) { sliceEl = el; break; }
      el = el.parentElement;
    }
    if (!sliceEl) return;
    // Compute start/end char by walking the slice's text content
    const fullText = slice.text || "";
    // Use the selected text's first occurrence after the previous selection anchor
    const selText = text;
    // Find start_char: search for selText in fullText starting from a reasonable offset
    // We use the range's startOffset within its container as a hint.
    let startChar = -1;
    try {
      // The slice element holds the entire slice text — get its text content
      const sliceTextContent = sliceEl.textContent || "";
      // The selection's anchor offset is relative to its start container
      // We can compute start by getting the text up to the selection's start point
      const preRange = document.createRange();
      preRange.selectNodeContents(sliceEl);
      preRange.setEnd(range.startContainer, range.startOffset);
      const preText = preRange.toString();
      startChar = fullText.indexOf(preText + selText) >= 0
        ? fullText.indexOf(preText + selText)
        : fullText.indexOf(selText, Math.max(0, preText.length - 10));
      if (startChar < 0) {
        // Fallback: just find first occurrence of selText
        startChar = fullText.indexOf(selText);
      }
    } catch { startChar = fullText.indexOf(selText); }
    if (startChar < 0) return;
    const endChar = startChar + selText.length;
    // Get popup position from selection bounding rect
    const rect = range.getBoundingClientRect();
    setAddPopup({
      sliceId: slice.slice_id,
      page: slice.page_start,
      text: selText,
      startChar,
      endChar,
      x: rect.left + (rect.width / 2) - 100,
      y: rect.bottom + window.scrollY + 6,
    });
    setEditPopup(null);
  };

  // === Save new entity ===
  const handleAddEntity = async (entityType: string) => {
    if (!addPopup) return;
    setSaving(true);
    try {
      await apiFetch(`/api/v1/entities/documents/${documentId}/entities/add`, {
        method: "POST",
        body: {
          raw_text: addPopup.text,
          entity_type: entityType,
          slice_id: addPopup.sliceId,
          page: addPopup.page,
          start_char: addPopup.startChar,
          end_char: addPopup.endChar,
        },
      });
      setAddPopup(null);
      await load();
    } catch (e) {
      console.error(e);
      alert("Не удалось добавить сущность: " + (e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  // === Reclassify entity ===
  const handleReclassify = async (entityId: string, newType: string) => {
    setSaving(true);
    try {
      await apiFetch(`/api/v1/entities/documents/${documentId}/entities/${entityId}/reclassify`, {
        method: "PATCH",
        body: { entity_type: newType },
      });
      setEditPopup(null);
      await load();
    } catch (e) {
      console.error(e);
      alert("Не удалось изменить тип: " + (e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  // === Delete entity ===
  const handleDeleteEntity = async (entityId: string) => {
    setSaving(true);
    try {
      await apiFetch(`/api/v1/entities/documents/${documentId}/entities/${entityId}`, {
        method: "DELETE",
      });
      setEditPopup(null);
      await load();
    } catch (e) {
      console.error(e);
      alert("Не удалось удалить сущность: " + (e as Error).message);
    } finally {
      setSaving(false);
    }
  };

  const filteredSlices = useMemo(() => {
    if (!search.trim()) return slices;
    const q = search.toLowerCase();
    return slices.filter(s =>
      (s.text || "").toLowerCase().includes(q) ||
      (s.title || "").toLowerCase().includes(q)
    );
  }, [slices, search]);

  const drawerEntity = drawerEntityId ? entities.find(e => e.entity_id === drawerEntityId) ?? null : null;

  if (loading) return <div className="flex items-center gap-2 text-sm text-muted-foreground py-12 justify-center"><Loader2 className="h-4 w-4 animate-spin" /> Загрузка…</div>;
  if (slices.length === 0) return <div className="text-sm text-muted-foreground py-12 text-center">Нет слайсов. Загрузите документ.</div>;

  const usedTypes = Array.from(new Set(entities.map(e => e.entity_type))).filter(t => t !== "Unknown").sort();

  return (
    <div className="space-y-3 relative" onClick={() => { setEditPopup(null); setAddPopup(null); }}>
      {/* Toolbar */}
      <div className="flex items-center gap-3 flex-wrap">
        <div className="relative flex-1 max-w-md">
          <Search className="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
          <Input placeholder="Поиск по тексту…" value={search} onChange={(e) => setSearch(e.target.value)} className="h-8 pl-7 text-xs" />
        </div>
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <span>{slices.length} слайсов</span>
          <span>·</span>
          <span>{entities.length} сущностей</span>
          <span>·</span>
          <span>{relations.length} связей</span>
          {pipelineRunning && (
            <>
              <span>·</span>
              <Badge variant="outline" className="text-[10px] border-amber-400 text-amber-600 animate-pulse">
                <RefreshCw className="h-2.5 w-2.5 mr-1 animate-spin" /> обработка…
              </Badge>
            </>
          )}
        </div>
        <Button variant="outline" size="sm" className="h-8 text-xs" onClick={() => load()}>
          <RefreshCw className="h-3 w-3 mr-1.5" /> Обновить
        </Button>
      </div>

      {/* Helper tip */}
      <div className="text-[11px] text-muted-foreground bg-secondary/30 rounded p-2 border border-border">
        💡 <b>Подсказка:</b> Выделите текст в слайсе, чтобы добавить сущность. Кликните по подсвеченной сущности, чтобы изменить тип или удалить.
      </div>

      {/* Legend */}
      {usedTypes.length > 0 && (
        <div className="flex flex-wrap gap-2 text-[10px]">
          {usedTypes.map(t => {
            const c = getColor(t);
            return (
              <span key={t} className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded" style={{ background: c.bg, color: c.text }}>
                <span className="h-1.5 w-1.5 rounded-full" style={{ background: c.border }} />
                {c.label}
              </span>
            );
          })}
        </div>
      )}

      {/* Slices as continuous text with dividers */}
      <div className="bg-background border border-border rounded-lg p-6 space-y-0">
        {filteredSlices.map((slice, idx) => {
          const td = (slice as any).table_data;
          const isTableSlice = td && Array.isArray(td.all_rows) && td.all_rows.length > 0;
          return (
            <div key={slice.slice_id}>
              {/* Horizontal divider between slices */}
              {idx > 0 && (
                <div className="flex items-center gap-2 my-4">
                  <div className="flex-1 h-px bg-border" />
                  <span className="text-[10px] text-muted-foreground font-mono">
                    слайс {slice.slice_index ?? idx + 1} · стр. {slice.page_start}
                    {slice.page_end !== slice.page_start ? `-${slice.page_end}` : ""}
                    {isTableSlice ? " · таблица" : ""}
                  </span>
                  <div className="flex-1 h-px bg-border" />
                </div>
              )}
              {/* If it's a table slice, render the table; otherwise render text */}
              {isTableSlice ? (
                <div data-slice-id={slice.slice_id} className="text-sm leading-relaxed">
                  <p className="text-xs text-muted-foreground mb-1 italic">{slice.title}</p>
                  {renderTableSlice(slice)}
                </div>
              ) : (
                <div
                  data-slice-id={slice.slice_id}
                  className="text-sm leading-relaxed whitespace-pre-wrap break-words cursor-text"
                  onMouseUp={() => handleTextSelection(slice)}
                >
                  {renderSliceText(slice)}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Entity Graph Drawer */}
      <EntityGraphDrawer
        entity={drawerEntity}
        allEntities={entities}
        allRelations={relations}
        allContradictions={[]}
        open={drawerOpen}
        onOpenChange={setDrawerOpen}
        onEntityClick={(e) => { setDrawerEntityId(e.entity_id); }}
      />

      {/* Edit entity popup */}
      {editPopup && (
        <div
          className="fixed z-50 bg-background border border-border rounded-lg shadow-xl p-2 w-56"
          style={{ left: Math.min(editPopup.x, window.innerWidth - 240), top: Math.min(editPopup.y, window.innerHeight - 200) }}
          onClick={(ev) => ev.stopPropagation()}
        >
          <div className="flex items-center justify-between mb-2 pb-1 border-b border-border">
            <span className="text-[11px] font-semibold truncate">{editPopup.entity.raw_text}</span>
            <button onClick={() => setEditPopup(null)} className="text-muted-foreground hover:text-foreground"><X className="h-3 w-3" /></button>
          </div>
          <div className="text-[10px] text-muted-foreground mb-1">Тип сущности:</div>
          <div className="grid grid-cols-2 gap-1 max-h-40 overflow-y-auto">
            {TYPE_KEYS.map(t => {
              const c = getColor(t);
              const isCurrent = editPopup.entity.entity_type === t;
              return (
                <button
                  key={t}
                  onClick={() => handleReclassify(editPopup.entity.entity_id, t)}
                  disabled={saving || isCurrent}
                  className="text-[10px] px-1.5 py-1 rounded border text-left flex items-center gap-1 hover:opacity-80 disabled:opacity-50"
                  style={{ background: c.bg, color: c.text, borderColor: c.border }}
                >
                  <span className="h-1.5 w-1.5 rounded-full" style={{ background: c.border }} />
                  {c.label}
                  {isCurrent && <span className="ml-auto">✓</span>}
                </button>
              );
            })}
          </div>
          <div className="flex items-center justify-between mt-2 pt-1 border-t border-border">
            <button
              onClick={() => { setDrawerEntityId(editPopup.entity.entity_id); setDrawerOpen(true); setEditPopup(null); }}
              className="text-[10px] text-blue-600 hover:underline flex items-center gap-1"
            >
              <Pencil className="h-2.5 w-2.5" /> Подробнее
            </button>
            <button
              onClick={() => handleDeleteEntity(editPopup.entity.entity_id)}
              disabled={saving}
              className="text-[10px] text-red-600 hover:underline flex items-center gap-1 disabled:opacity-50"
            >
              <Trash2 className="h-2.5 w-2.5" /> Удалить
            </button>
          </div>
        </div>
      )}

      {/* Add entity popup */}
      {addPopup && (
        <div
          className="absolute z-50 bg-background border border-border rounded-lg shadow-xl p-2 w-64"
          style={{ left: Math.max(8, addPopup.x), top: addPopup.y }}
          onClick={(ev) => ev.stopPropagation()}
        >
          <div className="flex items-center justify-between mb-2 pb-1 border-b border-border">
            <span className="text-[11px] font-semibold truncate flex-1">«{addPopup.text.slice(0, 30)}{addPopup.text.length > 30 ? "…" : ""}»</span>
            <button onClick={() => setAddPopup(null)} className="text-muted-foreground hover:text-foreground"><X className="h-3 w-3" /></button>
          </div>
          <div className="text-[10px] text-muted-foreground mb-1">Добавить как сущность:</div>
          <div className="grid grid-cols-2 gap-1 max-h-40 overflow-y-auto">
            {TYPE_KEYS.filter(t => t !== "Unknown").map(t => {
              const c = getColor(t);
              return (
                <button
                  key={t}
                  onClick={() => handleAddEntity(t)}
                  disabled={saving}
                  className="text-[10px] px-1.5 py-1 rounded border text-left flex items-center gap-1 hover:opacity-80 disabled:opacity-50"
                  style={{ background: c.bg, color: c.text, borderColor: c.border }}
                >
                  <span className="h-1.5 w-1.5 rounded-full" style={{ background: c.border }} />
                  {c.label}
                </button>
              );
            })}
          </div>
          <div className="text-[9px] text-muted-foreground mt-1 italic">позиция: {addPopup.startChar}-{addPopup.endChar}</div>
        </div>
      )}
    </div>
  );
}
