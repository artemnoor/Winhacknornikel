"use client";

import { useMemo, useState } from "react";
import { EntityItem, RelationItem, ContradictionItem } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription,
} from "@/components/ui/sheet";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ExternalLink, X, GitBranch, AlertTriangle, FileText } from "lucide-react";

// === Color palette (matches slice-visualizer) ===

const ENTITY_TYPE_COLORS: Record<string, { bg: string; text: string; border: string; dot: string; label: string }> = {
  metal:        { bg: "bg-amber-100 dark:bg-amber-950/60",   text: "text-amber-800 dark:text-amber-300",   border: "border-amber-300 dark:border-amber-800",   dot: "bg-amber-500",   label: "Metal" },
  compound:     { bg: "bg-emerald-100 dark:bg-emerald-950/60", text: "text-emerald-800 dark:text-emerald-300", border: "border-emerald-300 dark:border-emerald-800", dot: "bg-emerald-500", label: "Compound" },
  process:      { bg: "bg-blue-100 dark:bg-blue-950/60",     text: "text-blue-800 dark:text-blue-300",     border: "border-blue-300 dark:border-blue-800",     dot: "bg-blue-500",    label: "Process" },
  Parameter:    { bg: "bg-violet-100 dark:bg-violet-950/60", text: "text-violet-800 dark:text-violet-300", border: "border-violet-300 dark:border-violet-800", dot: "bg-violet-500",  label: "Parameter" },
  Property:     { bg: "bg-cyan-100 dark:bg-cyan-950/60",     text: "text-cyan-800 dark:text-cyan-300",     border: "border-cyan-300 dark:border-cyan-800",     dot: "bg-cyan-500",    label: "Property" },
  Publication:  { bg: "bg-slate-100 dark:bg-slate-800/60",   text: "text-slate-800 dark:text-slate-300",   border: "border-slate-300 dark:border-slate-700",   dot: "bg-slate-500",   label: "Publication" },
  Result:       { bg: "bg-green-100 dark:bg-green-950/60",   text: "text-green-800 dark:text-green-300",   border: "border-green-300 dark:border-green-800",   dot: "bg-green-500",   label: "Result" },
  Claim:        { bg: "bg-rose-100 dark:bg-rose-950/60",     text: "text-rose-800 dark:text-rose-300",     border: "border-rose-300 dark:border-rose-800",     dot: "bg-rose-500",    label: "Claim" },
  solution:     { bg: "bg-teal-100 dark:bg-teal-950/60",     text: "text-teal-800 dark:text-teal-300",     border: "border-teal-300 dark:border-teal-800",     dot: "bg-teal-500",    label: "Solution" },
  Material:     { bg: "bg-indigo-100 dark:bg-indigo-950/60", text: "text-indigo-800 dark:text-indigo-300", border: "border-indigo-300 dark:border-indigo-800", dot: "bg-indigo-500",  label: "Material" },
  unit:         { bg: "bg-zinc-100 dark:bg-zinc-800/60",     text: "text-zinc-700 dark:text-zinc-300",     border: "border-zinc-300 dark:border-zinc-700",     dot: "bg-zinc-500",    label: "Unit" },
  unknown:      { bg: "bg-gray-100 dark:bg-gray-800/60",     text: "text-gray-700 dark:text-gray-300",     border: "border-gray-300 dark:border-gray-700",     dot: "bg-gray-400",    label: "Unknown" },
};

const RELATION_TYPE_COLORS: Record<string, { bg: string; text: string; dot: string; stroke: string }> = {
  operates_at_condition: { bg: "bg-blue-50 dark:bg-blue-950/40",     text: "text-blue-700 dark:text-blue-300",     dot: "bg-blue-400",    stroke: "#3b82f6" },
  has_parameter:         { bg: "bg-violet-50 dark:bg-violet-950/40", text: "text-violet-700 dark:text-violet-300", dot: "bg-violet-400",  stroke: "#8b5cf6" },
  has_property:          { bg: "bg-cyan-50 dark:bg-cyan-950/40",     text: "text-cyan-700 dark:text-cyan-300",     dot: "bg-cyan-400",    stroke: "#06b6d4" },
  described_in:          { bg: "bg-slate-50 dark:bg-slate-800/40",   text: "text-slate-700 dark:text-slate-300",   dot: "bg-slate-400",   stroke: "#64748b" },
  contradicts:           { bg: "bg-red-50 dark:bg-red-950/40",       text: "text-red-700 dark:text-red-300",       dot: "bg-red-500",     stroke: "#ef4444" },
  uses_material:         { bg: "bg-amber-50 dark:bg-amber-950/40",   text: "text-amber-700 dark:text-amber-300",   dot: "bg-amber-400",   stroke: "#f59e0b" },
  validated_by:          { bg: "bg-emerald-50 dark:bg-emerald-950/40", text: "text-emerald-700 dark:text-emerald-300", dot: "bg-emerald-400", stroke: "#10b981" },
};

function getEntityColor(type: string) {
  return ENTITY_TYPE_COLORS[type] ?? ENTITY_TYPE_COLORS.unknown;
}
function getRelationColor(type: string) {
  return RELATION_TYPE_COLORS[type] ?? { bg: "bg-gray-50 dark:bg-gray-800/40", text: "text-gray-700 dark:text-gray-300", dot: "bg-gray-400", stroke: "#9ca3af" };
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

// === Graph node ===

interface GraphNode {
  id: string;
  label: string;
  type: string;
  color: { bg: string; text: string; border: string; dot: string; label: string };
  isCenter: boolean;
  status?: string;
  confidence?: number;
  page?: number;
  slice_id?: string;
  raw?: EntityItem;
}

interface GraphEdge {
  id: string;
  source: string;
  target: string;
  relation_type: string;
  color: { bg: string; text: string; dot: string; stroke: string };
  confidence?: number;
  evidence_text?: string;
  raw?: RelationItem;
}

interface GraphConflict {
  id: string;
  contradiction_type: string;
  severity: string;
  confidence: number;
  conflict_reason: string;
  evidence_texts: string[];
  raw: ContradictionItem;
}

// === Build graph from entity + relations + contradictions ===

function buildGraph(
  centerEntity: EntityItem,
  allEntities: EntityItem[],
  allRelations: RelationItem[],
  allContradictions: ContradictionItem[],
): { nodes: GraphNode[]; edges: GraphEdge[]; conflicts: GraphConflict[] } {
  const entityId = centerEntity.entity_id;

  // Find relations where this entity is source or target
  const directRelations = allRelations.filter(
    (r) => r.source_entity_id === entityId || r.target_entity_id === entityId,
  );

  // Build neighbor set
  const neighborIds = new Set<string>([entityId]);
  for (const r of directRelations) {
    neighborIds.add(r.source_entity_id);
    neighborIds.add(r.target_entity_id);
  }

  // Find 2nd-degree relations (neighbors of neighbors, limited)
  const secondDegreeRelations = allRelations.filter((r) => {
    if (directRelations.includes(r)) return false;
    return (
      (neighborIds.has(r.source_entity_id) && !neighborIds.has(r.target_entity_id)) ||
      (neighborIds.has(r.target_entity_id) && !neighborIds.has(r.source_entity_id))
    );
  }).slice(0, 20); // cap to keep visualization manageable

  // Add 2nd-degree neighbors
  for (const r of secondDegreeRelations) {
    neighborIds.add(r.source_entity_id);
    neighborIds.add(r.target_entity_id);
  }

  // Build nodes
  const entityMap = new Map<string, EntityItem>();
  for (const e of allEntities) entityMap.set(e.entity_id, e);

  const nodes: GraphNode[] = [];
  for (const id of neighborIds) {
    const e = entityMap.get(id);
    if (!e) continue;
    nodes.push({
      id: e.entity_id,
      label: e.raw_text,
      type: e.entity_type,
      color: getEntityColor(e.entity_type),
      isCenter: e.entity_id === entityId,
      status: e.status,
      confidence: e.confidence,
      page: e.page,
      slice_id: e.slice_id,
      raw: e,
    });
  }

  // Build edges (only between visible nodes)
  const visibleIds = new Set(nodes.map((n) => n.id));
  const allRelevantRelations = [...directRelations, ...secondDegreeRelations];
  const seenEdgeIds = new Set<string>();
  const edges: GraphEdge[] = [];
  for (const r of allRelevantRelations) {
    if (!visibleIds.has(r.source_entity_id) || !visibleIds.has(r.target_entity_id)) continue;
    if (seenEdgeIds.has(r.relation_id)) continue;
    seenEdgeIds.add(r.relation_id);
    edges.push({
      id: r.relation_id,
      source: r.source_entity_id,
      target: r.target_entity_id,
      relation_type: r.relation_type,
      color: getRelationColor(r.relation_type),
      confidence: r.confidence,
      evidence_text: r.evidence_text,
      raw: r,
    });
  }

  // Find contradictions involving this entity (via conflicting_item_ids)
  const conflicts: GraphConflict[] = [];
  for (const c of allContradictions) {
    const involved =
      c.conflicting_item_ids?.includes(entityId) ||
      c.source_item_ids?.includes(entityId) ||
      c.target_item_ids?.includes(entityId);
    if (involved) {
      conflicts.push({
        id: c.contradiction_id,
        contradiction_type: c.contradiction_type,
        severity: c.severity,
        confidence: c.confidence,
        conflict_reason: c.conflict_reason,
        evidence_texts: c.evidence_texts,
        raw: c,
      });
    }
  }

  return { nodes, edges, conflicts };
}

// === Radial layout for graph nodes ===

function layoutNodes(nodes: GraphNode[], centerId: string, width = 600, height = 500): Map<string, { x: number; y: number }> {
  const positions = new Map<string, { x: number; y: number }>();
  const center = nodes.find((n) => n.id === centerId);
  if (center) {
    positions.set(centerId, { x: width / 2, y: height / 2 });
  }

  const others = nodes.filter((n) => n.id !== centerId);
  // Group by entity type for radial placement
  const byType = new Map<string, GraphNode[]>();
  for (const n of others) {
    const arr = byType.get(n.type) ?? [];
    arr.push(n);
    byType.set(n.type, arr);
  }

  const types = Array.from(byType.keys());
  const typeCount = types.length;
  const radius = Math.min(width, height) * 0.35;

  types.forEach((type, typeIdx) => {
    const typeNodes = byType.get(type)!;
    const angleStep = (2 * Math.PI) / typeCount;
    const typeAngle = typeIdx * angleStep;
    const subCount = typeNodes.length;
    const subRadius = subCount > 1 ? 40 : 0;
    typeNodes.forEach((node, nodeIdx) => {
      const subAngle = subCount > 1 ? (nodeIdx / subCount) * 2 * Math.PI : 0;
      const r = radius + Math.cos(subAngle) * subRadius;
      const a = typeAngle + (subCount > 1 ? Math.sin(subAngle) * 0.3 : 0);
      positions.set(node.id, {
        x: width / 2 + r * Math.cos(a),
        y: height / 2 + r * Math.sin(a),
      });
    });
  });

  return positions;
}

// === Component ===

export function EntityGraphDrawer({
  entity,
  allEntities,
  allRelations,
  allContradictions,
  open,
  onOpenChange,
  onEntityClick,
}: {
  entity: EntityItem | null;
  allEntities: EntityItem[];
  allRelations: RelationItem[];
  allContradictions: ContradictionItem[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onEntityClick?: (entity: EntityItem) => void;
}) {
  if (!entity) return null;

  const graph = useMemo(
    () => buildGraph(entity, allEntities, allRelations, allContradictions),
    [entity, allEntities, allRelations, allContradictions],
  );

  const positions = useMemo(
    () => layoutNodes(graph.nodes, entity.entity_id),
    [graph.nodes, entity.entity_id],
  );

  // Stats
  const inDegree = graph.edges.filter((e) => e.target === entity.entity_id).length;
  const outDegree = graph.edges.filter((e) => e.source === entity.entity_id).length;
  const relationTypes = new Set(graph.edges.map((e) => e.relation_type));

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="w-full sm:w-[640px] sm:max-w-[640px] overflow-y-auto">
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2 text-base">
            <span className={`h-2.5 w-2.5 rounded-full ${graph.nodes.find((n) => n.isCenter)?.color.dot}`} />
            <span className="font-mono">{entity.raw_text}</span>
            <Badge variant="outline" className={`text-[10px] ${getEntityColor(entity.entity_type).bg} ${getEntityColor(entity.entity_type).text} ${getEntityColor(entity.entity_type).border}`}>
              {getEntityColor(entity.entity_type).label}
            </Badge>
          </SheetTitle>
          <SheetDescription className="text-xs space-y-1">
            <div>
              ID: <code className="font-mono text-[10px]">{entity.entity_id}</code>
            </div>
            <div className="flex flex-wrap gap-x-3 gap-y-1">
              <span>Normalized: <strong>{entity.normalized_text}</strong></span>
              {entity.canonical_id && (
                <span>· Canonical: <code className="font-mono text-[10px]">{entity.canonical_id}</code></span>
              )}
            </div>
            <div className="flex flex-wrap gap-x-3 gap-y-1">
              <span>Status: <strong className={entity.status === "confirmed" ? "text-emerald-600 dark:text-emerald-400" : ""}>{entity.status}</strong></span>
              <span>· Confidence: <strong className={getConfidenceColor(entity.confidence >= 0.8 ? "high" : entity.confidence >= 0.5 ? "medium" : "low")}>{(entity.confidence * 100).toFixed(0)}%</strong></span>
              <span>· Method: <code className="font-mono text-[10px]">{entity.extraction_method}</code></span>
              <span>· Page: {entity.page}</span>
            </div>
            {entity.matched_alias && (
              <div>Matched alias: <code className="font-mono text-[10px]">{entity.matched_alias}</code> (rule: {entity.extraction_method})</div>
            )}
          </SheetDescription>
        </SheetHeader>

        {/* Quick stats */}
        <div className="grid grid-cols-4 gap-2 my-4">
          <StatPill label="Nodes" value={graph.nodes.length.toString()} />
          <StatPill label="Edges" value={graph.edges.length.toString()} />
          <StatPill label="In-deg" value={inDegree.toString()} />
          <StatPill label="Out-deg" value={outDegree.toString()} />
        </div>

        <Tabs defaultValue="graph" className="w-full">
          <TabsList className="grid w-full grid-cols-3">
            <TabsTrigger value="graph" className="text-xs">
              <GitBranch className="h-3 w-3 mr-1" />
              Graph
            </TabsTrigger>
            <TabsTrigger value="relations" className="text-xs">
              Relations ({graph.edges.length})
            </TabsTrigger>
            <TabsTrigger value="conflicts" className="text-xs">
              <AlertTriangle className="h-3 w-3 mr-1" />
              Conflicts ({graph.conflicts.length})
            </TabsTrigger>
          </TabsList>

          {/* Graph view */}
          <TabsContent value="graph" className="mt-4">
            <div className="border border-border rounded-lg bg-background p-2">
              <GraphView
                nodes={graph.nodes}
                edges={graph.edges}
                positions={positions}
                onNodeClick={(n) => onEntityClick?.(n.raw!)}
              />
            </div>
            {/* Legend */}
            <div className="mt-3 flex flex-wrap gap-1.5 items-center text-[10px]">
              <span className="text-muted-foreground">Edges:</span>
              {Array.from(relationTypes).map((t) => {
                const c = getRelationColor(t);
                return (
                  <span key={t} className={`inline-flex items-center gap-0.5 px-1 py-0 rounded-sm ${c.bg} ${c.text}`}>
                    <span className="h-1 w-3 rounded-full" style={{ background: c.stroke }} />
                    {t}
                  </span>
                );
              })}
            </div>
            <p className="mt-2 text-[10px] text-muted-foreground italic">
              Click a node to navigate. Center node (highlighted) is the selected entity.
            </p>
          </TabsContent>

          {/* Relations list */}
          <TabsContent value="relations" className="mt-4 space-y-2 max-h-[400px] overflow-y-auto">
            {graph.edges.length === 0 ? (
              <p className="text-xs text-muted-foreground italic">No relations found for this entity.</p>
            ) : (
              graph.edges.map((e) => {
                const sourceNode = graph.nodes.find((n) => n.id === e.source);
                const targetNode = graph.nodes.find((n) => n.id === e.target);
                const isSource = e.source === entity.entity_id;
                const otherNode = isSource ? targetNode : sourceNode;
                const direction = isSource ? "→" : "←";
                return (
                  <div
                    key={e.id}
                    className="border border-border rounded-md p-2 bg-background text-xs cursor-pointer hover:bg-secondary/30 transition-colors"
                    onClick={() => otherNode && onEntityClick?.(otherNode.raw!)}
                  >
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className={`inline-flex items-center gap-0.5 px-1 py-0 rounded-sm ${e.color.bg} ${e.color.text}`}>
                        <span className="h-1 w-1 rounded-full" />
                        {e.relation_type}
                      </span>
                      <span className="text-muted-foreground">{direction}</span>
                      <span className={`font-mono px-1 py-0.5 rounded-sm border ${otherNode?.color.bg} ${otherNode?.color.text} ${otherNode?.color.border}`}>
                        {otherNode?.label}
                      </span>
                      <Badge variant="outline" className="text-[9px] h-3.5 px-1 py-0">
                        {otherNode?.color.label}
                      </Badge>
                      {e.confidence != null && (
                        <span className={`ml-auto text-[10px] tabular-nums ${getConfidenceColor(e.confidence >= 0.8 ? "high" : e.confidence >= 0.5 ? "medium" : "low")}`}>
                          {(e.confidence * 100).toFixed(0)}%
                        </span>
                      )}
                    </div>
                    {e.evidence_text && (
                      <p className="text-[10px] mt-1 text-muted-foreground font-mono">
                        “{e.evidence_text.slice(0, 150)}{e.evidence_text.length > 150 ? "…" : ""}”
                      </p>
                    )}
                  </div>
                );
              })
            )}
          </TabsContent>

          {/* Conflicts list */}
          <TabsContent value="conflicts" className="mt-4 space-y-2 max-h-[400px] overflow-y-auto">
            {graph.conflicts.length === 0 ? (
              <p className="text-xs text-muted-foreground italic">No contradictions directly involve this entity.</p>
            ) : (
              graph.conflicts.map((c) => (
                <div
                  key={c.id}
                  className={`border-l-2 pl-2 py-1 pr-2 rounded-r-md bg-background text-xs ${
                    c.severity === "high" ? "border-l-red-500 dark:border-l-red-400" :
                    c.severity === "medium" ? "border-l-amber-500 dark:border-l-amber-400" :
                    "border-l-yellow-500 dark:border-l-yellow-400"
                  }`}
                >
                  <div className="flex items-center gap-2 flex-wrap">
                    <Badge variant="outline" className="text-[9px] h-3.5 px-1 py-0">
                      {c.contradiction_type}
                    </Badge>
                    <span className="text-muted-foreground">·</span>
                    <span className="text-[10px]">severity: {c.severity}</span>
                    <span className="text-muted-foreground">·</span>
                    <span className={`text-[10px] font-medium ${getConfidenceColor(c.confidence >= 80 ? "high" : c.confidence >= 50 ? "medium" : "low")}`}>
                      conf {c.confidence.toFixed(0)}%
                    </span>
                  </div>
                  <p className="text-[10px] mt-1 text-muted-foreground">{c.conflict_reason}</p>
                  {c.evidence_texts.length > 0 && (
                    <div className="mt-1 space-y-0.5">
                      {c.evidence_texts.slice(0, 3).map((t, i) => (
                        <p key={i} className="text-[10px] font-mono text-muted-foreground">
                          “{t.slice(0, 100)}{t.length > 100 ? "…" : ""}”
                        </p>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
          </TabsContent>
        </Tabs>

        {/* Source text */}
        {entity.source_text && (
          <div className="mt-4 border border-border rounded-md p-3 bg-secondary/20">
            <div className="text-[10px] uppercase tracking-wide text-muted-foreground mb-1 flex items-center gap-1">
              <FileText className="h-3 w-3" />
              Source text
            </div>
            <p className="text-xs font-mono whitespace-pre-wrap break-words leading-snug">
              {entity.source_text.slice(0, 500)}
              {entity.source_text.length > 500 ? "…" : ""}
            </p>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}

// === GraphView (SVG-based) ===

function GraphView({
  nodes,
  edges,
  positions,
  onNodeClick,
}: {
  nodes: GraphNode[];
  edges: GraphEdge[];
  positions: Map<string, { x: number; y: number }>;
  onNodeClick?: (n: GraphNode) => void;
}) {
  const [hoveredNode, setHoveredNode] = useState<string | null>(null);
  const [hoveredEdge, setHoveredEdge] = useState<string | null>(null);
  const WIDTH = 600;
  const HEIGHT = 500;

  if (nodes.length === 0) {
    return (
      <div className="h-[500px] flex items-center justify-center text-xs text-muted-foreground">
        No nodes to display.
      </div>
    );
  }

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="w-full h-[500px]"
        style={{ background: "var(--background, white)" }}
      >
        {/* Define arrow marker */}
        <defs>
          <marker
            id="arrow-default"
            viewBox="0 0 10 10"
            refX="9"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 0 0 L 10 5 L 0 10 z" fill="#64748b" />
          </marker>
          {Array.from(new Set(edges.map((e) => e.relation_type))).map((rt) => {
            const c = getRelationColor(rt);
            // Convert tailwind color names to hex for SVG (approximation)
            const colorMap: Record<string, string> = {
              "bg-blue-50 dark:bg-blue-950/40": "#3b82f6",
              "bg-violet-50 dark:bg-violet-950/40": "#8b5cf6",
              "bg-cyan-50 dark:bg-cyan-950/40": "#06b6d4",
              "bg-slate-50 dark:bg-slate-800/40": "#64748b",
              "bg-red-50 dark:bg-red-950/40": "#ef4444",
              "bg-amber-50 dark:bg-amber-950/40": "#f59e0b",
              "bg-emerald-50 dark:bg-emerald-950/40": "#10b981",
              "bg-gray-50 dark:bg-gray-800/40": "#9ca3af",
            };
            const hex = colorMap[c.bg] || "#9ca3af";
            return (
              <marker
                key={rt}
                id={`arrow-${rt}`}
                viewBox="0 0 10 10"
                refX="9"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M 0 0 L 10 5 L 0 10 z" fill={hex} />
              </marker>
            );
          })}
        </defs>

        {/* Edges */}
        {edges.map((e) => {
          const from = positions.get(e.source);
          const to = positions.get(e.target);
          if (!from || !to) return null;
          const isHovered = hoveredEdge === e.id;
          // Curve slightly
          const dx = to.x - from.x;
          const dy = to.y - from.y;
          const mx = (from.x + to.x) / 2;
          const my = (from.y + to.y) / 2;
          // Perpendicular offset for curve
          const len = Math.sqrt(dx * dx + dy * dy);
          const offset = isHovered ? 0 : 10;
          const cx = mx + (-dy / (len || 1)) * offset;
          const cy = my + (dx / (len || 1)) * offset;
          const colorMap: Record<string, string> = {
            "bg-blue-50 dark:bg-blue-950/40": "#3b82f6",
            "bg-violet-50 dark:bg-violet-950/40": "#8b5cf6",
            "bg-cyan-50 dark:bg-cyan-950/40": "#06b6d4",
            "bg-slate-50 dark:bg-slate-800/40": "#64748b",
            "bg-red-50 dark:bg-red-950/40": "#ef4444",
            "bg-amber-50 dark:bg-amber-950/40": "#f59e0b",
            "bg-emerald-50 dark:bg-emerald-950/40": "#10b981",
            "bg-gray-50 dark:bg-gray-800/40": "#9ca3af",
          };
          const hex = colorMap[e.color.bg] || "#9ca3af";
          return (
            <g key={e.id}>
              <path
                d={`M ${from.x} ${from.y} Q ${cx} ${cy} ${to.x} ${to.y}`}
                fill="none"
                stroke={hex}
                strokeWidth={isHovered ? 2.5 : 1.2}
                strokeOpacity={isHovered ? 1 : 0.5}
                markerEnd={`url(#arrow-${e.relation_type})`}
                className="cursor-pointer transition-all"
                onMouseEnter={() => setHoveredEdge(e.id)}
                onMouseLeave={() => setHoveredEdge(null)}
              />
              {/* Edge label (relation type) — only on hover */}
              {isHovered && (
                <g>
                  <rect
                    x={cx - 35}
                    y={cy - 9}
                    width={70}
                    height={16}
                    rx={2}
                    fill="white"
                    stroke={hex}
                    strokeWidth={0.5}
                  />
                  <text
                    x={cx}
                    y={cy + 2}
                    textAnchor="middle"
                    fontSize={9}
                    fill={hex}
                    fontFamily="monospace"
                  >
                    {e.relation_type.length > 14 ? e.relation_type.slice(0, 12) + "…" : e.relation_type}
                  </text>
                </g>
              )}
            </g>
          );
        })}

        {/* Nodes */}
        {nodes.map((n) => {
          const pos = positions.get(n.id);
          if (!pos) return null;
          const isHovered = hoveredNode === n.id;
          const colorMap: Record<string, string> = {
            "bg-amber-100 dark:bg-amber-950/60": "#f59e0b",
            "bg-emerald-100 dark:bg-emerald-950/60": "#10b981",
            "bg-blue-100 dark:bg-blue-950/60": "#3b82f6",
            "bg-violet-100 dark:bg-violet-950/60": "#8b5cf6",
            "bg-cyan-100 dark:bg-cyan-950/60": "#06b6d4",
            "bg-slate-100 dark:bg-slate-800/60": "#64748b",
            "bg-green-100 dark:bg-green-950/60": "#22c55e",
            "bg-rose-100 dark:bg-rose-950/60": "#f43f5e",
            "bg-teal-100 dark:bg-teal-950/60": "#14b8a6",
            "bg-indigo-100 dark:bg-indigo-950/60": "#6366f1",
            "bg-zinc-100 dark:bg-zinc-800/60": "#a1a1aa",
            "bg-gray-100 dark:bg-gray-800/60": "#9ca3af",
          };
          const fillMap: Record<string, string> = {
            "bg-amber-100 dark:bg-amber-950/60": "#fef3c7",
            "bg-emerald-100 dark:bg-emerald-950/60": "#d1fae5",
            "bg-blue-100 dark:bg-blue-950/60": "#dbeafe",
            "bg-violet-100 dark:bg-violet-950/60": "#ede9fe",
            "bg-cyan-100 dark:bg-cyan-950/60": "#cffafe",
            "bg-slate-100 dark:bg-slate-800/60": "#f1f5f9",
            "bg-green-100 dark:bg-green-950/60": "#dcfce7",
            "bg-rose-100 dark:bg-rose-950/60": "#ffe4e6",
            "bg-teal-100 dark:bg-teal-950/60": "#ccfbf1",
            "bg-indigo-100 dark:bg-indigo-950/60": "#e0e7ff",
            "bg-zinc-100 dark:bg-zinc-800/60": "#f4f4f5",
            "bg-gray-100 dark:bg-gray-800/60": "#f9fafb",
          };
          const stroke = colorMap[n.color.bg] || "#9ca3af";
          const fill = fillMap[n.color.bg] || "#f9fafb";
          const r = n.isCenter ? 22 : 14;

          return (
            <g
              key={n.id}
              className="cursor-pointer transition-all"
              transform={`translate(${pos.x}, ${pos.y})`}
              onMouseEnter={() => setHoveredNode(n.id)}
              onMouseLeave={() => setHoveredNode(null)}
              onClick={() => onNodeClick?.(n)}
            >
              {/* Outer ring for center */}
              {n.isCenter && (
                <circle
                  r={r + 5}
                  fill="none"
                  stroke={stroke}
                  strokeWidth={1.5}
                  strokeDasharray="3 2"
                  opacity={0.6}
                />
              )}
              {/* Node circle */}
              <circle
                r={r}
                fill={fill}
                stroke={stroke}
                strokeWidth={n.isCenter ? 3 : isHovered ? 2.5 : 1.5}
              />
              {/* Status indicator */}
              {n.status === "confirmed" && (
                <circle
                  cx={r - 3}
                  cy={-r + 3}
                  r={3}
                  fill="#10b981"
                  stroke="white"
                  strokeWidth={0.5}
                />
              )}
              {/* Label */}
              <text
                y={r + 12}
                textAnchor="middle"
                fontSize={n.isCenter ? 11 : 9}
                fontWeight={n.isCenter ? 600 : 400}
                fill="#0f172a"
                className="pointer-events-none select-none"
              >
                {n.label.length > 18 ? n.label.slice(0, 16) + "…" : n.label}
              </text>
              {/* Type label (small, below) */}
              {n.isCenter && (
                <text
                  y={r + 24}
                  textAnchor="middle"
                  fontSize={8}
                  fill="#64748b"
                  className="pointer-events-none select-none"
                >
                  {n.color.label}
                </text>
              )}
              {/* Tooltip on hover */}
              {isHovered && !n.isCenter && (
                <g transform={`translate(0, ${-r - 10})`}>
                  <rect
                    x={-50}
                    y={-16}
                    width={100}
                    height={14}
                    rx={2}
                    fill="white"
                    stroke={stroke}
                    strokeWidth={0.5}
                  />
                  <text
                    y={-6}
                    textAnchor="middle"
                    fontSize={8}
                    fill="#64748b"
                  >
                    {n.color.label} · p{n.page}
                  </text>
                </g>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function StatPill({ label, value }: { label: string; value: string }) {
  return (
    <div className="border border-border rounded-md p-2 bg-background text-center">
      <p className="text-[9px] uppercase tracking-wide text-muted-foreground">{label}</p>
      <p className="text-sm font-semibold tabular-nums">{value}</p>
    </div>
  );
}
