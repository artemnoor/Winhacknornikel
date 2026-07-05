"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  fetchSlices,
  fetchEntitiesByDocument,
  fetchRelationsByDocument,
  fetchContradictionsByDocument,
  fetchConfidenceByDocument,
  ModuleResponse,
  EntityItem,
  RelationItem,
  ContradictionItem,
  ConfidenceItem,
  SlicerSlice,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Loader2,
  RefreshCw,
  ChevronDown,
  ChevronRight,
  Search,
  Eye,
  EyeOff,
  Filter,
  MousePointerClick,
  Plus,
  Tag,
} from "lucide-react";
import { EntityGraphDrawer } from "./entity-graph-drawer";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";

// === Color palettes (Vercel-style, low-saturation, accessible) ===

const ENTITY_TYPE_COLORS: Record<string, { bg: string; text: string; border: string; dot: string; label: string }> = {
  // Unified canonical types (CamelCase)
  Material:     { bg: "bg-amber-100 dark:bg-amber-950/60",   text: "text-amber-800 dark:text-amber-300",   border: "border-amber-300 dark:border-amber-800",   dot: "bg-amber-500",   label: "Material" },
  Process:      { bg: "bg-blue-100 dark:bg-blue-950/60",     text: "text-blue-800 dark:text-blue-300",     border: "border-blue-300 dark:border-blue-800",     dot: "bg-blue-500",    label: "Process" },
  Equipment:    { bg: "bg-orange-100 dark:bg-orange-950/60", text: "text-orange-800 dark:text-orange-300", border: "border-orange-300 dark:border-orange-800", dot: "bg-orange-500",  label: "Equipment" },
  Property:     { bg: "bg-cyan-100 dark:bg-cyan-950/60",     text: "text-cyan-800 dark:text-cyan-300",     border: "border-cyan-300 dark:border-cyan-800",     dot: "bg-cyan-500",    label: "Property" },
  Parameter:    { bg: "bg-violet-100 dark:bg-violet-950/60", text: "text-violet-800 dark:text-violet-300", border: "border-violet-300 dark:border-violet-800", dot: "bg-violet-500",  label: "Parameter" },
  Condition:    { bg: "bg-pink-100 dark:bg-pink-950/60",     text: "text-pink-800 dark:text-pink-300",     border: "border-pink-300 dark:border-pink-800",     dot: "bg-pink-500",    label: "Condition" },
  Experiment:   { bg: "bg-purple-100 dark:bg-purple-950/60", text: "text-purple-800 dark:text-purple-300", border: "border-purple-300 dark:border-purple-800", dot: "bg-purple-500",  label: "Experiment" },
  Publication:  { bg: "bg-slate-100 dark:bg-slate-800/60",   text: "text-slate-800 dark:text-slate-300",   border: "border-slate-300 dark:border-slate-700",   dot: "bg-slate-500",   label: "Publication" },
  Facility:     { bg: "bg-indigo-100 dark:bg-indigo-950/60", text: "text-indigo-800 dark:text-indigo-300", border: "border-indigo-300 dark:border-indigo-800", dot: "bg-indigo-500",  label: "Facility" },
  Geography:    { bg: "bg-emerald-100 dark:bg-emerald-950/60", text: "text-emerald-800 dark:text-emerald-300", border: "border-emerald-300 dark:border-emerald-800", dot: "bg-emerald-500", label: "Geography" },
  Result:       { bg: "bg-green-100 dark:bg-green-950/60",   text: "text-green-800 dark:text-green-300",   border: "border-green-300 dark:border-green-800",   dot: "bg-green-500",   label: "Result" },
  Claim:        { bg: "bg-rose-100 dark:bg-rose-950/60",     text: "text-rose-800 dark:text-rose-300",     border: "border-rose-300 dark:border-rose-800",     dot: "bg-rose-500",    label: "Claim" },
  Expert:       { bg: "bg-teal-100 dark:bg-teal-950/60",     text: "text-teal-800 dark:text-teal-300",     border: "border-teal-300 dark:border-teal-800",     dot: "bg-teal-500",    label: "Expert" },
  Unit:         { bg: "bg-zinc-100 dark:bg-zinc-800/60",     text: "text-zinc-700 dark:text-zinc-300",     border: "border-zinc-300 dark:border-zinc-700",     dot: "bg-zinc-500",    label: "Unit" },
  Unknown:      { bg: "bg-gray-100 dark:bg-gray-800/60",     text: "text-gray-700 dark:text-gray-300",     border: "border-gray-300 dark:border-gray-700",     dot: "bg-gray-400",    label: "Unknown" },
  // Legacy lowercase types (mapped to canonical for display, kept for backward compat)
  metal:        { bg: "bg-amber-100 dark:bg-amber-950/60",   text: "text-amber-800 dark:text-amber-300",   border: "border-amber-300 dark:border-amber-800",   dot: "bg-amber-500",   label: "Material" },
  compound:     { bg: "bg-amber-100 dark:bg-amber-950/60",   text: "text-amber-800 dark:text-amber-300",   border: "border-amber-300 dark:border-amber-800",   dot: "bg-amber-500",   label: "Material" },
  solution:     { bg: "bg-amber-100 dark:bg-amber-950/60",   text: "text-amber-800 dark:text-amber-300",   border: "border-amber-300 dark:border-amber-800",   dot: "bg-amber-500",   label: "Material" },
  material:     { bg: "bg-amber-100 dark:bg-amber-950/60",   text: "text-amber-800 dark:text-amber-300",   border: "border-amber-300 dark:border-amber-800",   dot: "bg-amber-500",   label: "Material" },
  process:      { bg: "bg-blue-100 dark:bg-blue-950/60",     text: "text-blue-800 dark:text-blue-300",     border: "border-blue-300 dark:border-blue-800",     dot: "bg-blue-500",    label: "Process" },
  unit:         { bg: "bg-zinc-100 dark:bg-zinc-800/60",     text: "text-zinc-700 dark:text-zinc-300",     border: "border-zinc-300 dark:border-zinc-700",     dot: "bg-zinc-500",    label: "Unit" },
  unknown:      { bg: "bg-gray-100 dark:bg-gray-800/60",     text: "text-gray-700 dark:text-gray-300",     border: "border-gray-300 dark:border-gray-700",     dot: "bg-gray-400",    label: "Unknown" },
};

const RELATION_TYPE_COLORS: Record<string, { bg: string; text: string; dot: string }> = {
  operates_at_condition: { bg: "bg-blue-50 dark:bg-blue-950/40",     text: "text-blue-700 dark:text-blue-300",     dot: "bg-blue-400" },
  has_parameter:         { bg: "bg-violet-50 dark:bg-violet-950/40", text: "text-violet-700 dark:text-violet-300", dot: "bg-violet-400" },
  has_property:          { bg: "bg-cyan-50 dark:bg-cyan-950/40",     text: "text-cyan-700 dark:text-cyan-300",     dot: "bg-cyan-400" },
  described_in:          { bg: "bg-slate-50 dark:bg-slate-800/40",   text: "text-slate-700 dark:text-slate-300",   dot: "bg-slate-400" },
  contradicts:           { bg: "bg-red-50 dark:bg-red-950/40",       text: "text-red-700 dark:text-red-300",       dot: "bg-red-500" },
  uses_material:         { bg: "bg-amber-50 dark:bg-amber-950/40",   text: "text-amber-700 dark:text-amber-300",   dot: "bg-amber-400" },
  validated_by:          { bg: "bg-emerald-50 dark:bg-emerald-950/40", text: "text-emerald-700 dark:text-emerald-300", dot: "bg-emerald-400" },
};

const CONFLICT_SEVERITY_COLORS: Record<string, string> = {
  high:    "border-l-red-500 dark:border-l-red-400",
  medium:  "border-l-amber-500 dark:border-l-amber-400",
  low:     "border-l-yellow-500 dark:border-l-yellow-400",
  info:    "border-l-slate-400 dark:border-l-slate-500",
};

function getEntityColor(type: string) {
  return ENTITY_TYPE_COLORS[type] ?? ENTITY_TYPE_COLORS.unknown;
}

function getRelationColor(type: string) {
  return RELATION_TYPE_COLORS[type] ?? { bg: "bg-gray-50 dark:bg-gray-800/40", text: "text-gray-700 dark:text-gray-300", dot: "bg-gray-400" };
}

function getConfidenceColor(level: string): string {
  switch (level.toLowerCase()) {
    case "high":         return "text-emerald-600 dark:text-emerald-400";
    case "medium":       return "text-amber-600 dark:text-amber-400";
    case "low":          return "text-red-600 dark:text-red-400";
    case "very_low":     return "text-red-700 dark:text-red-500";
    case "weak_evidence":return "text-orange-600 dark:text-orange-400";
    default:             return "text-muted-foreground";
  }
}

// === Span rendering ===

interface Span {
  start: number;
  end: number;
  kind: "entity" | "evidence" | "source" | "target";
  ref: EntityItem | RelationItem;
  refId: string;
}

function buildSpansForSlice(sliceText: string, entities: EntityItem[], relations: RelationItem[]): Span[] {
  const spans: Span[] = [];
  const textLen = sliceText.length;

  // Entities
  for (const e of entities) {
    const s = Number(e.start_char);
    const en = Number(e.end_char);
    if (!Number.isFinite(s) || !Number.isFinite(en) || s < 0 || en <= s || en > textLen) continue;
    spans.push({ start: s, end: en, kind: "entity", ref: e, refId: e.entity_id });
  }

  // Relations — source/target spans (preferred) + evidence range
  for (const r of relations) {
    const es = r.evidence_start;
    const ee = r.evidence_end;
    if (es != null && ee != null && Number.isFinite(es) && Number.isFinite(ee) && es >= 0 && ee > es && ee <= textLen) {
      spans.push({ start: es, end: ee, kind: "evidence", ref: r, refId: r.relation_id });
    }
    const ss = r.source_span_start;
    const se = r.source_span_end;
    if (ss != null && se != null && Number.isFinite(ss) && Number.isFinite(se) && ss >= 0 && se > ss && se <= textLen) {
      spans.push({ start: ss, end: se, kind: "source", ref: r, refId: r.relation_id });
    }
    const ts = r.target_span_start;
    const te = r.target_span_end;
    if (ts != null && te != null && Number.isFinite(ts) && Number.isFinite(te) && ts >= 0 && te > ts && te <= textLen) {
      spans.push({ start: ts, end: te, kind: "target", ref: r, refId: r.relation_id });
    }
  }

  // Sort: earliest start first, longest first (so longer spans wrap shorter ones)
  spans.sort((a, b) => a.start - b.start || b.end - a.end);
  return spans;
}

// Render slice text with span overlays. Each character gets a set of active span tags.
// We produce a flat list of segments, each with the dominant span (entity > evidence > source > target).
function renderSliceText(
  text: string,
  spans: Span[],
  hoveredRefId: string | null,
  selectedRefId: string | null,
  onHover: (refId: string | null) => void,
  onClick: (refId: string) => void,
  showEntities: boolean,
  showEvidence: boolean,
): React.ReactNode[] {
  if (!text) return [];

  // Filter visible spans
  const visibleSpans = spans.filter((s) => {
    if (s.kind === "entity" && !showEntities) return false;
    if ((s.kind === "evidence" || s.kind === "source" || s.kind === "target") && !showEvidence) return false;
    return true;
  });

  // Build character → active spans map
  const n = text.length;
  // For each character position, store list of span indices that contain it.
  // Then we segment transitions.
  const transitions = new Set<number>([0, n]);
  const charSpans: Map<number, Span[]> = new Map();
  for (let i = 0; i <= n; i++) charSpans.set(i, []);
  for (const sp of visibleSpans) {
    for (let i = sp.start; i < sp.end; i++) {
      charSpans.get(i)!.push(sp);
    }
    transitions.add(sp.start);
    transitions.add(sp.end);
  }

  const sortedTransitions = Array.from(transitions).sort((a, b) => a - b);
  const nodes: React.ReactNode[] = [];
  let keyIdx = 0;
  for (let i = 0; i < sortedTransitions.length - 1; i++) {
    const start = sortedTransitions[i];
    const end = sortedTransitions[i + 1];
    if (start >= end) continue;
    const segText = text.slice(start, end);
    const active = charSpans.get(start) ?? [];

    if (active.length === 0) {
      nodes.push(<span key={`seg-${keyIdx++}`}>{segText}</span>);
      continue;
    }

    // Priority: entity > source > target > evidence
    const priority = (s: Span) =>
      s.kind === "entity" ? 0 :
      s.kind === "source" ? 1 :
      s.kind === "target" ? 2 :
      3;
    active.sort((a, b) => priority(a) - priority(b));
    const primary = active[0];
    const isHovered = hoveredRefId === primary.refId;
    const isSelected = selectedRefId === primary.refId;

    if (primary.kind === "entity") {
      const e = primary.ref as EntityItem;
      const color = getEntityColor(e.entity_type);
      const underline = e.status === "confirmed"
        ? "underline decoration-2 decoration-emerald-500 underline-offset-4"
        : "underline decoration-dotted decoration-zinc-400 dark:decoration-zinc-500 underline-offset-4";
      const hoverBg = isHovered ? "ring-2 ring-offset-1 ring-zinc-400 dark:ring-zinc-500" : "";
      const selectedBg = isSelected ? "ring-2 ring-offset-1 ring-foreground" : "";
      nodes.push(
        <span
          key={`seg-${keyIdx++}`}
          className={`px-1 py-0.5 rounded-sm border ${color.bg} ${color.text} ${color.border} ${underline} ${hoverBg} ${selectedBg} cursor-pointer transition-all`}
          onMouseEnter={() => onHover(primary.refId)}
          onMouseLeave={() => onHover(null)}
          onClick={() => onClick(primary.refId)}
          title={`${e.entity_type} · ${e.normalized_text} · conf ${(e.confidence * 100).toFixed(0)}% · ${e.status}`}
        >
          {segText}
        </span>
      );
    } else if (primary.kind === "evidence") {
      const r = primary.ref as RelationItem;
      const c = getRelationColor(r.relation_type);
      const isHovered2 = hoveredRefId === r.relation_id;
      const isSelected2 = selectedRefId === r.relation_id;
      nodes.push(
        <span
          key={`seg-${keyIdx++}`}
          className={`px-0.5 py-0.5 rounded-sm border border-dashed ${c.bg} ${c.text} border-current/30 ${isHovered2 ? "ring-2 ring-offset-1 ring-foreground/30" : ""} ${isSelected2 ? "ring-2 ring-foreground" : ""} cursor-pointer transition-all`}
          onMouseEnter={() => onHover(r.relation_id)}
          onMouseLeave={() => onHover(null)}
          onClick={() => onClick(r.relation_id)}
          title={`evidence · ${r.relation_type} · conf ${(r.confidence * 100).toFixed(0)}%`}
        >
          {segText}
        </span>
      );
    } else if (primary.kind === "source" || primary.kind === "target") {
      const r = primary.ref as RelationItem;
      const c = getRelationColor(r.relation_type);
      const ringColor = primary.kind === "source" ? "ring-blue-400" : "ring-violet-400";
      nodes.push(
        <span
          key={`seg-${keyIdx++}`}
          className={`px-1 py-0.5 rounded-sm border-2 ${c.bg} ${c.text} ${ringColor} ${hoveredRefId === r.relation_id || selectedRefId === r.relation_id ? "ring-2" : ""} cursor-pointer transition-all`}
          onMouseEnter={() => onHover(r.relation_id)}
          onMouseLeave={() => onHover(null)}
          onClick={() => onClick(r.relation_id)}
          title={`${primary.kind} endpoint · ${r.relation_type}`}
        >
          {segText}
        </span>
      );
    } else {
      nodes.push(<span key={`seg-${keyIdx++}`}>{segText}</span>);
    }
  }
  return nodes;
}

// === Component ===

export function SliceVisualizer({ documentId }: { documentId: string }) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [slices, setSlices] = useState<SlicerSlice[]>([]);
  const [entities, setEntities] = useState<EntityItem[]>([]);
  const [relations, setRelations] = useState<RelationItem[]>([]);
  const [contradictions, setContradictions] = useState<ContradictionItem[]>([]);
  const [confidences, setConfidences] = useState<ConfidenceItem[]>([]);

  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [showEntities, setShowEntities] = useState(true);
  const [showEvidence, setShowEvidence] = useState(true);
  const [expanded, setExpanded] = useState<Set<number>>(new Set([0]));
  const [hoveredRef, setHoveredRef] = useState<string | null>(null);
  const [selectedRef, setSelectedRef] = useState<string | null>(null);
  const [drawerEntityId, setDrawerEntityId] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  // Entity type filter: which types are visible (empty set = all visible)
  const [enabledTypes, setEnabledTypes] = useState<Set<string>>(new Set());
  const [filterSidebarOpen, setFilterSidebarOpen] = useState(true);

  const drawerEntity = useMemo(
    () => entities.find((e) => e.entity_id === drawerEntityId) ?? null,
    [entities, drawerEntityId],
  );

  const openDrawer = useCallback((entityId: string) => {
    setDrawerEntityId(entityId);
    setDrawerOpen(true);
  }, []);

  const handleDrawerEntityClick = useCallback((entity: EntityItem) => {
    setDrawerEntityId(entity.entity_id);
  }, []);

  const load = useCallback(async () => {
    if (!documentId) return;
    setLoading(true);
    setError(null);
    try {
      const [slR, enR, reR, coR, cfR] = await Promise.all([
        fetchSlices(documentId),
        fetchEntitiesByDocument(documentId),
        fetchRelationsByDocument(documentId),
        fetchContradictionsByDocument(documentId),
        fetchConfidenceByDocument(documentId),
      ]);

      const slData = (slR.data as Record<string, unknown> | undefined) ?? {};
      const slItems = (slData.items as SlicerSlice[]) ?? (slData.slices as SlicerSlice[]) ?? [];
      setSlices(slItems);

      const enData = (enR.data as Record<string, unknown> | undefined) ?? {};
      setEntities((enData.items as EntityItem[]) ?? []);

      const reData = (reR.data as Record<string, unknown> | undefined) ?? {};
      setRelations((reData.items as RelationItem[]) ?? []);

      const coData = (coR.data as Record<string, unknown> | undefined) ?? {};
      setContradictions((coData.items as ContradictionItem[]) ?? []);

      const cfData = (cfR.data as Record<string, unknown> | undefined) ?? {};
      setConfidences((cfData.items as ConfidenceItem[]) ?? []);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [documentId]);

  useEffect(() => {
    const t = setTimeout(load, 0);
    return () => clearTimeout(t);
  }, [load]);

  // Group by slice_id
  const bySlice = useMemo(() => {
    const entityMap = new Map<string, EntityItem[]>();
    for (const e of entities) {
      const arr = entityMap.get(e.slice_id) ?? [];
      arr.push(e);
      entityMap.set(e.slice_id, arr);
    }
    const relationMap = new Map<string, RelationItem[]>();
    for (const r of relations) {
      const arr = relationMap.get(r.slice_id) ?? [];
      arr.push(r);
      relationMap.set(r.slice_id, arr);
    }
    const conflictMap = new Map<string, ContradictionItem[]>();
    for (const c of contradictions) {
      const arr = conflictMap.get(c.slice_id) ?? [];
      arr.push(c);
      conflictMap.set(c.slice_id, arr);
    }
    const confMap = new Map<string, ConfidenceItem[]>();
    for (const cf of confidences) {
      const arr = confMap.get(cf.slice_id) ?? [];
      arr.push(cf);
      confMap.set(cf.slice_id, arr);
    }
    return { entityMap, relationMap, conflictMap, confMap };
  }, [entities, relations, contradictions, confidences]);

  // Entity types in this document (for legend + filter)
  const entityTypes = useMemo(() => {
    const set = new Set<string>();
    for (const e of entities) set.add(e.entity_type);
    return Array.from(set).sort();
  }, [entities]);

  // Entity type counts (for filter sidebar)
  const entityTypeCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const e of entities) {
      counts[e.entity_type] = (counts[e.entity_type] || 0) + 1;
    }
    return counts;
  }, [entities]);

  // Filtered entities (based on enabledTypes)
  const filteredEntities = useMemo(() => {
    if (enabledTypes.size === 0) return entities; // all visible
    return entities.filter((e) => enabledTypes.has(e.entity_type));
  }, [entities, enabledTypes]);

  // Filtered entity IDs (for quick lookup)
  const filteredEntityIds = useMemo(() => {
    const ids = new Set(filteredEntities.map((e) => e.entity_id));
    return ids;
  }, [filteredEntities]);

  // Filtered relations (only those involving visible entities)
  const filteredRelations = useMemo(() => {
    if (enabledTypes.size === 0) return relations;
    return relations.filter(
      (r) => filteredEntityIds.has(r.source_entity_id) || filteredEntityIds.has(r.target_entity_id),
    );
  }, [relations, filteredEntityIds, enabledTypes]);

  const toggleType = (type: string) => {
    setEnabledTypes((prev) => {
      const next = new Set(prev);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return next;
    });
  };

  const selectAllTypes = () => setEnabledTypes(new Set());
  const selectNoTypes = () => setEnabledTypes(new Set(entityTypes));
  const selectOnlyType = (type: string) => setEnabledTypes(new Set([type]));

  // Filter slices by search query and type filter
  const filteredSlices = useMemo(() => {
    return slices.filter((s) => {
      if (typeFilter !== "all" && s.slice_type !== typeFilter) return false;
      if (search.trim()) {
        const q = search.trim().toLowerCase();
        const inText = (s.text ?? "").toLowerCase().includes(q);
        const inTitle = (s.title ?? "").toLowerCase().includes(q);
        if (!inText && !inTitle) return false;
      }
      return true;
    });
  }, [slices, search, typeFilter]);

  const toggleExpand = (idx: number) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  };

  const expandAll = () => setExpanded(new Set(filteredSlices.map((_, i) => i)));
  const collapseAll = () => setExpanded(new Set());

  if (loading) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground py-12 justify-center">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading slices…
      </div>
    );
  }

  if (error) {
    return (
      <div className="text-sm text-red-600 dark:text-red-400 bg-red-50 dark:bg-red-950 p-4 rounded border border-red-200 dark:border-red-900">
        {error}
      </div>
    );
  }

  if (slices.length === 0) {
    return (
      <div className="text-sm text-muted-foreground py-12 text-center">
        No slices available for document <code className="font-mono">{documentId}</code>.
        <br />
        Run the pipeline first to generate slices.
      </div>
    );
  }

  // Total stats
  const totalEntities = entities.length;
  const totalRelations = relations.length;
  const totalConflicts = contradictions.length;
  const avgConfidence =
    confidences.length > 0
      ? confidences.reduce((s, c) => s + c.confidence, 0) / confidences.length
      : 0;

  return (
    <div className="space-y-4">
      {/* Header stats */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <StatCard label="Slices" value={slices.length.toString()} />
        <StatCard label="Entities" value={`${filteredEntities.length}/${totalEntities}`} />
        <StatCard label="Relations" value={`${filteredRelations.length}/${totalRelations}`} />
        <StatCard
          label="Contradictions"
          value={totalConflicts.toString()}
          tone={totalConflicts > 100 ? "warn" : "default"}
        />
        <StatCard
          label="Avg Confidence"
          value={`${avgConfidence.toFixed(1)}%`}
          tone={avgConfidence >= 80 ? "good" : avgConfidence >= 50 ? "warn" : "bad"}
        />
      </div>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2 border-b border-border pb-3">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
          <Input
            placeholder="Search slices by text or title…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="h-8 pl-7 text-xs"
          />
        </div>
        <Select value={typeFilter} onValueChange={setTypeFilter}>
          <SelectTrigger className="h-8 w-[140px] text-xs">
            <SelectValue placeholder="All types" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" className="text-xs">All types</SelectItem>
            {Array.from(new Set(slices.map((s) => s.slice_type))).sort().map((t) => (
              <SelectItem key={t} value={t} className="text-xs">{t}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Button
          variant={showEntities ? "default" : "outline"}
          size="sm"
          className="h-8 text-xs"
          onClick={() => setShowEntities((v) => !v)}
        >
          {showEntities ? <Eye className="h-3 w-3 mr-1" /> : <EyeOff className="h-3 w-3 mr-1" />}
          Entities
        </Button>
        <Button
          variant={showEvidence ? "default" : "outline"}
          size="sm"
          className="h-8 text-xs"
          onClick={() => setShowEvidence((v) => !v)}
        >
          {showEvidence ? <Eye className="h-3 w-3 mr-1" /> : <EyeOff className="h-3 w-3 mr-1" />}
          Relations
        </Button>
        <Button
          variant={filterSidebarOpen ? "default" : "outline"}
          size="sm"
          className="h-8 text-xs"
          onClick={() => setFilterSidebarOpen((v) => !v)}
        >
          <Filter className="h-3 w-3 mr-1" />
          Filter
        </Button>
        <Button variant="ghost" size="sm" className="h-8 text-xs" onClick={expandAll}>
          Expand all
        </Button>
        <Button variant="ghost" size="sm" className="h-8 text-xs" onClick={collapseAll}>
          Collapse all
        </Button>
        <Button variant="ghost" size="sm" className="h-8 text-xs" onClick={load}>
          <RefreshCw className="h-3 w-3 mr-1" />
          Reload
        </Button>
      </div>

      {/* Confirmed vs candidate legend */}
      <div className="flex flex-wrap gap-2 items-center text-xs">
        <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
          <span className="underline decoration-2 decoration-emerald-500 underline-offset-2">confirmed</span>
          <span>vs</span>
          <span className="underline decoration-dotted decoration-zinc-400 underline-offset-2">candidate</span>
        </span>
        {enabledTypes.size > 0 && (
          <span className="text-xs text-muted-foreground ml-2">
            · Filtered: {enabledTypes.size} type(s) selected ·{" "}
            <button className="underline hover:text-foreground" onClick={selectAllTypes}>
              show all
            </button>
          </span>
        )}
      </div>

      {/* Main layout: slice list + filter sidebar */}
      <div className={`flex gap-4 ${filterSidebarOpen ? "flex-row" : "flex-row-reverse"}`}>
        {/* Slice list */}
        <div className="flex-1 min-w-0 space-y-2">
          {filteredSlices.map((slice, idx) => {
            // Use filtered entities + relations for this slice
            const allSliceEntities = bySlice.entityMap.get(slice.slice_id) ?? [];
            const allSliceRelations = bySlice.relationMap.get(slice.slice_id) ?? [];
            // Apply type filter
            const sliceEntities = enabledTypes.size === 0
              ? allSliceEntities
              : allSliceEntities.filter((e) => enabledTypes.has(e.entity_type));
            const sliceRelations = enabledTypes.size === 0
              ? allSliceRelations
              : allSliceRelations.filter(
                  (r) =>
                    filteredEntityIds.has(r.source_entity_id) ||
                    filteredEntityIds.has(r.target_entity_id),
                );
            const sliceConflicts = bySlice.conflictMap.get(slice.slice_id) ?? [];
            const sliceConfidences = bySlice.confMap.get(slice.slice_id) ?? [];
            const isExpanded = expanded.has(idx);

            return (
              <SliceCard
                key={slice.slice_id}
                slice={slice}
                index={idx}
                isExpanded={isExpanded}
                onToggle={() => toggleExpand(idx)}
                entities={sliceEntities}
                relations={sliceRelations}
                contradictions={sliceConflicts}
                confidences={sliceConfidences}
                hoveredRef={hoveredRef}
                selectedRef={selectedRef}
                onHover={setHoveredRef}
                onSelect={(id) => {
                  setSelectedRef((cur) => (cur === id ? null : id));
                  const ent = entities.find((e) => e.entity_id === id);
                  if (ent) openDrawer(id);
                }}
                showEntities={showEntities}
                showEvidence={showEvidence}
                documentId={documentId}
                onReload={() => load()}
              />
            );
          })}
        </div>

        {/* Entity Type Filter Sidebar */}
        {filterSidebarOpen && (
          <div className="w-56 shrink-0 sticky top-16 self-start max-h-[calc(100vh-5rem)] overflow-y-auto">
            <EntityFilterSidebar
              entityTypes={entityTypes}
              entityTypeCounts={entityTypeCounts}
              enabledTypes={enabledTypes}
              onToggleType={toggleType}
              onSelectAll={selectAllTypes}
              onSelectNone={selectNoTypes}
              onSelectOnly={selectOnlyType}
            />
          </div>
        )}
      </div>

      {/* Entity Graph Drawer */}
      <EntityGraphDrawer
        entity={drawerEntity}
        allEntities={entities}
        allRelations={relations}
        allContradictions={contradictions}
        open={drawerOpen}
        onOpenChange={setDrawerOpen}
        onEntityClick={(e) => {
          setDrawerEntityId(e.entity_id);
          setSelectedRef(e.entity_id);
        }}
      />

      {/* Entity Edit Popover — shows when an entity is selected */}
      {selectedRef && drawerEntity && (
        <EntityEditPopover
          entity={drawerEntity}
          documentId={documentId}
          onReclassify={async (newType) => {
            try {
              await fetch(`/api/proxy/api/v1/entities/documents/${documentId}/entities/${drawerEntity.entity_id}/reclassify`, {
                method: "PATCH",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ entity_type: newType }),
              });
              setEntities(prev => prev.map(e =>
                e.entity_id === drawerEntity.entity_id ? { ...e, entity_type: newType } : e
              ));
              setSelectedRef(null);
            } catch (e) {
              console.error("Reclassify failed:", e);
            }
          }}
          onClose={() => setSelectedRef(null)}
        />
      )}
    </div>
  );
}

// === Sub-components ===

function StatCard({
  label,
  value,
  tone = "default",
}: {
  label: string;
  value: string;
  tone?: "default" | "good" | "warn" | "bad";
}) {
  const toneClass =
    tone === "good" ? "text-emerald-600 dark:text-emerald-400" :
    tone === "warn" ? "text-amber-600 dark:text-amber-400" :
    tone === "bad" ? "text-red-600 dark:text-red-400" :
    "text-foreground";
  return (
    <div className="border border-border rounded-lg p-3 bg-background">
      <p className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className={`text-lg font-semibold tabular-nums ${toneClass}`}>{value}</p>
    </div>
  );
}

function SliceCard({
  slice,
  index,
  isExpanded,
  onToggle,
  entities,
  relations,
  contradictions,
  confidences,
  hoveredRef,
  selectedRef,
  onHover,
  onSelect,
  showEntities,
  showEvidence,
  documentId,
  onReload,
}: {
  slice: SlicerSlice;
  index: number;
  isExpanded: boolean;
  onToggle: () => void;
  entities: EntityItem[];
  relations: RelationItem[];
  contradictions: ContradictionItem[];
  confidences: ConfidenceItem[];
  hoveredRef: string | null;
  selectedRef: string | null;
  onHover: (id: string | null) => void;
  onSelect: (id: string) => void;
  showEntities: boolean;
  showEvidence: boolean;
  documentId: string;
  onReload: () => void;
}) {
  const spans = useMemo(
    () => buildSpansForSlice(slice.text ?? "", entities, relations),
    [slice.text, entities, relations],
  );

  const highlightedText = useMemo(
    () => renderSliceText(slice.text ?? "", spans, hoveredRef, selectedRef, onHover, onSelect, showEntities, showEvidence),
    [slice.text, spans, hoveredRef, selectedRef, onHover, onSelect, showEntities, showEvidence],
  );

  // Per-slice stats
  const avgConf =
    confidences.length > 0
      ? confidences.reduce((s, c) => s + c.confidence, 0) / confidences.length
      : null;
  const entityTypesInSlice = new Set(entities.map((e) => e.entity_type));
  const relationTypesInSlice = new Set(relations.map((r) => r.relation_type));

  return (
    <div className="border border-border rounded-lg bg-background overflow-hidden">
      {/* Header */}
      <div
        className="flex items-start gap-3 px-3 py-2.5 cursor-pointer hover:bg-secondary/30 transition-colors"
        onClick={onToggle}
      >
        <div className="mt-0.5 shrink-0">
          {isExpanded ? (
            <ChevronDown className="h-4 w-4 text-muted-foreground" />
          ) : (
            <ChevronRight className="h-4 w-4 text-muted-foreground" />
          )}
        </div>

        <div className="flex-1 min-w-0">
          <div className="flex flex-wrap items-center gap-2 mb-1">
            <span className="text-xs font-mono font-semibold text-muted-foreground">#{slice.slice_index}</span>
            <Badge variant="outline" className="text-[10px] h-4 px-1 py-0">
              {slice.slice_type}
            </Badge>
            <span className="text-xs text-muted-foreground">
              pp. {slice.page_start}
              {slice.page_end !== slice.page_start ? `–${slice.page_end}` : ""}
            </span>
            <span className="text-xs text-muted-foreground">·</span>
            <span className="text-xs text-muted-foreground">
              {slice.block_ids.length} blocks
            </span>
            {entities.length > 0 && (
              <>
                <span className="text-xs text-muted-foreground">·</span>
                <span className="text-xs text-muted-foreground">{entities.length} entities</span>
              </>
            )}
            {relations.length > 0 && (
              <>
                <span className="text-xs text-muted-foreground">·</span>
                <span className="text-xs text-muted-foreground">{relations.length} relations</span>
              </>
            )}
            {contradictions.length > 0 && (
              <>
                <span className="text-xs text-muted-foreground">·</span>
                <span className="text-xs text-red-600 dark:text-red-400 font-medium">
                  {contradictions.length} conflicts
                </span>
              </>
            )}
            {avgConf != null && (
              <>
                <span className="text-xs text-muted-foreground">·</span>
                <span className={`text-xs font-medium ${getConfidenceColor(avgConf >= 80 ? "high" : avgConf >= 50 ? "medium" : "low")}`}>
                  avg {avgConf.toFixed(0)}%
                </span>
              </>
            )}
          </div>
          <p className="text-sm font-medium truncate">
            {(slice.title || slice.text || "").slice(0, 140).replace(/\n/g, " · ") || "(no title)"}
          </p>
        </div>
      </div>

      {/* Expanded body */}
      {isExpanded && (
        <div className="border-t border-border px-3 py-3 space-y-3 bg-secondary/10">
          {/* Slice text with highlights */}
          <div className="bg-background border border-border rounded-md p-3">
            <div className="text-[10px] uppercase tracking-wide text-muted-foreground mb-2">
              Slice text · {(slice.text ?? "").length} chars
            </div>
            <p className="text-sm leading-relaxed whitespace-pre-wrap break-words font-sans select-text">
              {highlightedText.length > 0 ? highlightedText : <span className="text-muted-foreground">(empty)</span>}
            </p>
            <div className="mt-1 flex items-center gap-1.5 text-[10px] text-muted-foreground">
              <MousePointerClick className="h-2.5 w-2.5" />
              <span>Выделите текст → добавьте как сущность</span>
            </div>
            <SelectionAddEntity documentId={documentId} sliceId={slice.slice_id} page={slice.page_start} onAdded={onReload} />
          </div>

          {/* Two-column: entities + relations */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            {/* Entities panel */}
            <div className="border border-border rounded-md p-3 bg-background">
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-medium">
                  Entities <span className="text-muted-foreground">({entities.length})</span>
                </span>
                {entityTypesInSlice.size > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {Array.from(entityTypesInSlice).map((t) => {
                      const c = getEntityColor(t);
                      return (
                        <span key={t} className={`inline-flex items-center gap-0.5 px-1 py-0 rounded-sm text-[9px] border ${c.bg} ${c.text} ${c.border}`}>
                          <span className={`h-1 w-1 rounded-full ${c.dot}`} />
                          {c.label}
                        </span>
                      );
                    })}
                  </div>
                )}
              </div>
              {entities.length === 0 ? (
                <p className="text-xs text-muted-foreground italic">No entities extracted from this slice.</p>
              ) : (
                <div className="space-y-1 max-h-72 overflow-y-auto pr-1">
                  {entities.map((e) => {
                    const c = getEntityColor(e.entity_type);
                    const isHovered = hoveredRef === e.entity_id;
                    const isSelected = selectedRef === e.entity_id;
                    return (
                      <div
                        key={e.entity_id}
                        className={`flex items-center gap-2 px-2 py-1 rounded-sm border text-xs cursor-pointer transition-all ${
                          isSelected ? "border-foreground bg-secondary" : isHovered ? "border-border bg-secondary/50" : "border-transparent hover:border-border"
                        }`}
                        onMouseEnter={() => onHover(e.entity_id)}
                        onMouseLeave={() => onHover(null)}
                        onClick={() => onSelect(e.entity_id)}
                      >
                        <span className={`h-2 w-2 rounded-full shrink-0 ${c.dot}`} />
                        <span className="font-mono truncate flex-1" title={e.raw_text}>{e.raw_text}</span>
                        <Badge variant="outline" className={`text-[9px] h-3.5 px-1 py-0 ${c.bg} ${c.text} ${c.border} border`}>
                          {c.label}
                        </Badge>
                        <span className={`text-[10px] tabular-nums ${getConfidenceColor(e.confidence >= 0.8 ? "high" : e.confidence >= 0.5 ? "medium" : "low")}`}>
                          {(e.confidence * 100).toFixed(0)}%
                        </span>
                        <span className={`text-[9px] ${e.status === "confirmed" ? "text-emerald-600 dark:text-emerald-400" : "text-muted-foreground"}`}>
                          {e.status === "confirmed" ? "✓" : "○"}
                        </span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Relations panel */}
            <div className="border border-border rounded-md p-3 bg-background">
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-medium">
                  Relations <span className="text-muted-foreground">({relations.length})</span>
                </span>
                {relationTypesInSlice.size > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {Array.from(relationTypesInSlice).map((t) => {
                      const c = getRelationColor(t);
                      return (
                        <span key={t} className={`inline-flex items-center gap-0.5 px-1 py-0 rounded-sm text-[9px] ${c.bg} ${c.text}`}>
                          <span className={`h-1 w-1 rounded-full ${c.dot}`} />
                          {t}
                        </span>
                      );
                    })}
                  </div>
                )}
              </div>
              {relations.length === 0 ? (
                <p className="text-xs text-muted-foreground italic">No relations extracted from this slice.</p>
              ) : (
                <div className="space-y-1 max-h-72 overflow-y-auto pr-1">
                  {relations.map((r) => {
                    const c = getRelationColor(r.relation_type);
                    const isHovered = hoveredRef === r.relation_id;
                    const isSelected = selectedRef === r.relation_id;
                    return (
                      <div
                        key={r.relation_id}
                        className={`px-2 py-1 rounded-sm border text-xs cursor-pointer transition-all ${
                          isSelected ? "border-foreground bg-secondary" : isHovered ? "border-border bg-secondary/50" : "border-transparent hover:border-border"
                        }`}
                        onMouseEnter={() => onHover(r.relation_id)}
                        onMouseLeave={() => onHover(null)}
                        onClick={() => onSelect(r.relation_id)}
                      >
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span className="font-mono truncate" title={r.source_entity.raw_text}>{r.source_entity.raw_text}</span>
                          <span className={`inline-flex items-center gap-0.5 px-1 py-0 rounded-sm text-[9px] ${c.bg} ${c.text}`}>
                            <span className={`h-1 w-1 rounded-full ${c.dot}`} />
                            {r.relation_type}
                          </span>
                          <span className="text-muted-foreground">→</span>
                          <span className="font-mono truncate" title={r.target_entity.raw_text}>{r.target_entity.raw_text}</span>
                          <span className={`ml-auto text-[10px] tabular-nums ${getConfidenceColor(r.confidence >= 0.8 ? "high" : r.confidence >= 0.5 ? "medium" : "low")}`}>
                            {(r.confidence * 100).toFixed(0)}%
                          </span>
                        </div>
                        {r.evidence_text && (
                          <p className="text-[10px] text-muted-foreground mt-0.5 truncate font-mono" title={r.evidence_text}>
                            “{r.evidence_text.slice(0, 120)}{r.evidence_text.length > 120 ? "…" : ""}”
                          </p>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>

          {/* Contradictions (if any) */}
          {contradictions.length > 0 && (
            <div className="border border-red-200 dark:border-red-900 rounded-md p-3 bg-red-50/50 dark:bg-red-950/20">
              <div className="flex items-center justify-between mb-2">
                <span className="text-xs font-medium text-red-700 dark:text-red-400">
                  Contradictions <span className="opacity-70">({contradictions.length})</span>
                </span>
              </div>
              <div className="space-y-1 max-h-48 overflow-y-auto pr-1">
                {contradictions.slice(0, 50).map((c) => (
                  <div
                    key={c.contradiction_id}
                    className={`px-2 py-1 rounded-sm border-l-2 text-xs ${CONFLICT_SEVERITY_COLORS[c.severity] ?? CONFLICT_SEVERITY_COLORS.info} bg-background`}
                  >
                    <div className="flex items-center gap-2 flex-wrap">
                      <Badge variant="outline" className="text-[9px] h-3.5 px-1 py-0">
                        {c.contradiction_type}
                      </Badge>
                      <span className="text-muted-foreground">·</span>
                      <span className="text-[10px]">severity: {c.severity}</span>
                      <span className="text-muted-foreground">·</span>
                      <span className={`text-[10px] font-medium ${getConfidenceColor(c.confidence_level)}`}>
                        conf {c.confidence.toFixed(0)}%
                      </span>
                      {c.required_review && (
                        <Badge variant="outline" className="text-[9px] h-3.5 px-1 py-0 border-red-300 text-red-700 dark:text-red-400 dark:border-red-800">
                          needs review
                        </Badge>
                      )}
                    </div>
                    <p className="text-[10px] mt-0.5 text-muted-foreground">{c.conflict_reason}</p>
                    {c.evidence_texts.length > 0 && (
                      <p className="text-[10px] mt-0.5 font-mono text-muted-foreground">
                        evidence: {c.evidence_texts.slice(0, 3).map((t) => `“${t}”`).join(" vs ")}
                      </p>
                    )}
                  </div>
                ))}
                {contradictions.length > 50 && (
                  <p className="text-[10px] text-muted-foreground italic text-center pt-1">
                    +{contradictions.length - 50} more
                  </p>
                )}
              </div>
            </div>
          )}

          {/* Blocks (raw) */}
          {slice.blocks.length > 0 && (
            <details className="border border-border rounded-md bg-background">
              <summary className="text-xs px-3 py-2 cursor-pointer hover:bg-secondary/30">
                Raw blocks <span className="text-muted-foreground">({slice.blocks.length})</span>
              </summary>
              <div className="px-3 py-2 space-y-1.5 border-t border-border">
                {slice.blocks.map((b, i) => (
                  <div key={b.block_id ?? i} className="text-xs border-l-2 border-slate-300 dark:border-slate-700 pl-2 py-0.5">
                    <div className="flex gap-2 text-muted-foreground text-[10px]">
                      <span className="font-mono">{b.block_id}</span>
                      <span>·</span>
                      <span>p{b.page_number}</span>
                      <span>·</span>
                      <span>{b.kind}</span>
                      <span>·</span>
                      <span>{b.source_backend}</span>
                    </div>
                    <p className="font-mono break-all text-[11px] mt-0.5 text-muted-foreground">
                      {b.text.slice(0, 200)}{b.text.length > 200 ? "…" : ""}
                    </p>
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>
      )}
    </div>
  );
}

// === Entity Filter Sidebar ===

function EntityFilterSidebar({
  entityTypes,
  entityTypeCounts,
  enabledTypes,
  onToggleType,
  onSelectAll,
  onSelectNone,
  onSelectOnly,
}: {
  entityTypes: string[];
  entityTypeCounts: Record<string, number>;
  enabledTypes: Set<string>;
  onToggleType: (type: string) => void;
  onSelectAll: () => void;
  onSelectNone: () => void;
  onSelectOnly: (type: string) => void;
}) {
  const totalCount = Object.values(entityTypeCounts).reduce((a, b) => a + b, 0);
  const visibleCount = enabledTypes.size === 0
    ? totalCount
    : entityTypes
        .filter((t) => enabledTypes.has(t))
        .reduce((sum, t) => sum + (entityTypeCounts[t] || 0), 0);

  return (
    <div className="border border-border rounded-lg bg-background p-3 space-y-3">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-xs font-semibold">Entity Types</h3>
          <p className="text-[10px] text-muted-foreground">
            {visibleCount}/{totalCount} visible
          </p>
        </div>
        <Filter className="h-3.5 w-3.5 text-muted-foreground" />
      </div>

      {/* Select all / none */}
      <div className="flex gap-1">
        <Button
          variant="ghost"
          size="sm"
          className="h-6 text-[10px] flex-1"
          onClick={onSelectAll}
        >
          All
        </Button>
        <Button
          variant="ghost"
          size="sm"
          className="h-6 text-[10px] flex-1"
          onClick={onSelectNone}
        >
          None
        </Button>
      </div>

      {/* Type checkboxes */}
      <div className="space-y-1">
        {entityTypes.map((type) => {
          const c = getEntityColor(type);
          const count = entityTypeCounts[type] || 0;
          const isChecked = enabledTypes.size === 0 || enabledTypes.has(type);
          const isDimmed = enabledTypes.size > 0 && !enabledTypes.has(type);

          return (
            <div
              key={type}
              className={`flex items-center gap-2 px-2 py-1.5 rounded-sm border text-xs cursor-pointer transition-all hover:bg-secondary/50 ${
                isDimmed ? "border-transparent opacity-50" : "border-border"
              } ${isChecked ? "bg-secondary/30" : ""}`}
              onClick={(e) => {
                // Click on the row toggles the checkbox
                e.preventDefault();
                onToggleType(type);
              }}
            >
              <Checkbox
                checked={isChecked}
                onCheckedChange={() => onToggleType(type)}
                className="h-3 w-3"
                onClick={(e) => e.stopPropagation()}
              />
              <span className={`h-2.5 w-2.5 rounded-full shrink-0 ${c.dot}`} />
              <span className={`flex-1 truncate ${c.text}`} title={c.label}>
                {c.label}
              </span>
              <span className="text-[10px] text-muted-foreground tabular-nums">
                {count}
              </span>
              {/* "Only" button — select only this type */}
              <button
                className="text-[9px] text-muted-foreground hover:text-foreground px-1"
                onClick={(e) => {
                  e.stopPropagation();
                  onSelectOnly(type);
                }}
                title="Show only this type"
              >
                only
              </button>
            </div>
          );
        })}
      </div>

      {/* Summary footer */}
      <div className="border-t border-border pt-2 space-y-1">
        <div className="flex justify-between text-[10px] text-muted-foreground">
          <span>Total types:</span>
          <span className="tabular-nums">{entityTypes.length}</span>
        </div>
        <div className="flex justify-between text-[10px] text-muted-foreground">
          <span>Active filter:</span>
          <span className="tabular-nums">
            {enabledTypes.size === 0 ? "all" : `${enabledTypes.size} selected`}
          </span>
        </div>
      </div>
    </div>
  );
}

// === Entity Edit Popover ===

function EntityEditPopover({ entity, documentId, onReclassify, onClose }: {
  entity: EntityItem;
  documentId: string;
  onReclassify: (newType: string) => void;
  onClose: () => void;
}) {
  const ENTITY_TYPES = [
    "Material", "Process", "Equipment", "Parameter", "Property",
    "Geography", "Organization", "Result", "Publication", "Expert",
    "Claim", "Experiment", "Facility", "Unit", "Unknown",
  ];

  return (
    <div className="fixed bottom-4 right-4 z-50 p-4 rounded-xl border border-border bg-background shadow-xl max-w-sm">
      <div className="flex items-start justify-between mb-3">
        <div>
          <div className="text-sm font-semibold">Сущность: "{entity.raw_text}"</div>
          <div className="text-xs text-muted-foreground">
            Текущий тип: <span className="font-medium">{entity.entity_type}</span>
          </div>
        </div>
        <button onClick={onClose} className="text-muted-foreground hover:text-foreground text-xs">✕</button>
      </div>

      <div className="text-xs text-muted-foreground mb-2">Изменить тип:</div>
      <div className="grid grid-cols-3 gap-1.5">
        {ENTITY_TYPES.map(t => (
          <button
            key={t}
            onClick={() => onReclassify(t)}
            className={`text-[11px] px-2 py-1 rounded border transition-colors ${
              t === entity.entity_type
                ? "border-foreground bg-foreground text-background"
                : "border-border hover:bg-secondary"
            }`}
          >
            {t}
          </button>
        ))}
      </div>

      <div className="mt-3 pt-3 border-t border-border text-[10px] text-muted-foreground">
        После изменения типа запустите pipeline для пересчёта связей.
      </div>
    </div>
  );
}

// === Selection Add Entity ===

function SelectionAddEntity({ documentId, sliceId, page, onAdded }: {
  documentId: string;
  sliceId: string;
  page: number;
  onAdded: () => void;
}) {
  const [selectedText, setSelectedText] = useState("");
  const [showTypePicker, setShowTypePicker] = useState(false);
  const [adding, setAdding] = useState(false);

  useEffect(() => {
    const handleSelection = () => {
      const sel = window.getSelection();
      if (sel && sel.toString().trim().length >= 2) {
        setSelectedText(sel.toString().trim());
        setShowTypePicker(true);
      }
    };
    document.addEventListener("selectionchange", handleSelection);
    return () => document.removeEventListener("selectionchange", handleSelection);
  }, []);

  const addEntity = async (type: string) => {
    if (!selectedText) return;
    setAdding(true);
    try {
      await fetch(`/api/proxy/api/v1/entities/documents/${documentId}/entities/add`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          raw_text: selectedText,
          entity_type: type,
          slice_id: sliceId,
          page: page,
          start_char: 0,
          end_char: selectedText.length,
        }),
      });
      setSelectedText("");
      setShowTypePicker(false);
      onAdded();
    } catch (e) {
      console.error("Add entity failed:", e);
    } finally {
      setAdding(false);
    }
  };

  if (!showTypePicker || !selectedText) return null;

  const ENTITY_TYPES = ["Material", "Process", "Equipment", "Parameter", "Geography", "Organization", "Result", "Unknown"];

  return (
    <div className="fixed bottom-4 left-4 z-50 p-3 rounded-xl border border-border bg-background shadow-xl max-w-sm">
      <div className="flex items-center gap-2 mb-2">
        <Plus className="h-3.5 w-3.5 text-emerald-500" />
        <span className="text-sm font-medium">Добавить сущность</span>
        <code className="text-xs px-1.5 py-0.5 rounded bg-secondary">{selectedText.slice(0, 30)}{selectedText.length > 30 ? "…" : ""}</code>
      </div>
      <div className="flex flex-wrap gap-1.5">
        {ENTITY_TYPES.map(t => (
          <button
            key={t}
            disabled={adding}
            onClick={() => addEntity(t)}
            className="text-[11px] px-2 py-1 rounded border border-border hover:bg-primary hover:text-primary-foreground transition-colors disabled:opacity-50"
          >
            <Tag className="h-2.5 w-2.5 inline mr-1" />
            {t}
          </button>
        ))}
      </div>
      <button
        onClick={() => { setShowTypePicker(false); setSelectedText(""); }}
        className="mt-2 text-[10px] text-muted-foreground hover:text-foreground"
      >
        Отмена
      </button>
    </div>
  );
}
