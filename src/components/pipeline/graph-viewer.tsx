"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { fetchEntitiesByDocument, fetchRelationsByDocument, fetchContradictionsByDocument, EntityItem, RelationItem, ContradictionItem, ModuleResponse, apiFetch } from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Loader2, Search, ZoomIn, ZoomOut, Maximize, RefreshCw, AlertTriangle } from "lucide-react";

// Color mapping for entity types
const TYPE_COLORS: Record<string, string> = {
  Material: "#f59e0b",
  Process: "#3b82f6",
  Equipment: "#f97316",
  Property: "#06b6d4",
  Parameter: "#8b5cf6",
  Condition: "#ec4899",
  Experiment: "#a855f7",
  Publication: "#64748b",
  Facility: "#6366f1",
  Geography: "#10b981",
  Result: "#22c55e",
  Claim: "#f43f5e",
  Expert: "#14b8a6",
  Unit: "#a1a1aa",
  Unknown: "#9ca3af",
};

interface GraphNode {
  id: string;
  label: string;
  type: string;
  x: number;
  y: number;
  isHighlighted?: boolean;
  isAffected?: boolean;
}

interface GraphEdge {
  source: string;
  target: string;
  type: string;
  color: string;
}

const EDGE_COLORS: Record<string, string> = {
  operates_at_condition: "#3b82f6",
  has_parameter: "#8b5cf6",
  has_property: "#06b6d4",
  described_in: "#64748b",
  contradicts: "#ef4444",
  uses_material: "#f59e0b",
  validated_by: "#10b981",
};

export function GraphViewer({ documentId, affectedNodeIds, queryHighlight }: {
  documentId: string;
  affectedNodeIds?: Set<string>;
  queryHighlight?: string;
}) {
  const [loading, setLoading] = useState(true);
  const [entities, setEntities] = useState<EntityItem[]>([]);
  const [relations, setRelations] = useState<RelationItem[]>([]);
  const [contradictions, setContradictions] = useState<ContradictionItem[]>([]);
  const [search, setSearch] = useState("");
  const [zoom, setZoom] = useState(1);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [hoveredNode, setHoveredNode] = useState<string | null>(null);
  const [typeFilter, setTypeFilter] = useState<Set<string>>(new Set());
  const [showAnomalies, setShowAnomalies] = useState(false);
  const [anomalies, setAnomalies] = useState<any[]>([]);
  const [anomalyStats, setAnomalyStats] = useState<any>(null);
  const [loadingAnomalies, setLoadingAnomalies] = useState(false);
  const [selectedAnomaly, setSelectedAnomaly] = useState<any | null>(null);
  const [graphMode, setGraphMode] = useState<"single" | "unified">("single");
  const [unifiedData, setUnifiedData] = useState<any>(null);

  const load = useCallback(async () => {
    if (!documentId && graphMode === "single") return;
    setLoading(true);
    try {
      if (graphMode === "unified") {
        // Load unified graph from all documents
        const r = await fetch("/api/proxy/api/v1/documents/unified/graph", {
          signal: AbortSignal.timeout(15000),
        });
        if (r.ok) {
          const data = await r.json();
          const d = data?.data || {};
          setUnifiedData(d);
          // Convert unified nodes to EntityItem-like format
          setEntities((d.nodes || []).map((n: any) => ({
            entity_id: n.node_id,
            entity_type: n.type,
            raw_text: n.label,
            normalized_text: n.normalized_text || n.label?.toLowerCase() || "",
            confidence: n.confidence || 0,
            status: n.status || "candidate",
            canonical_id: n.canonical_id,
            slice_id: "",
            page: 0,
            text_span: n.label,
            start_char: 0,
            end_char: 0,
          })));
          // Convert unified edges to RelationItem-like format
          setRelations((d.edges || []).map((e: any, i: number) => ({
            relation_id: `unified-${i}`,
            relation_type: e.relation_type,
            status: "candidate",
            source_entity_id: e.source_label,
            target_entity_id: e.target_label,
            source_entity: { entity_id: e.source_label, entity_type: e.source_type, raw_text: e.source_label, normalized_text: e.source_label?.toLowerCase() || "" },
            target_entity: { entity_id: e.target_label, entity_type: e.target_type, raw_text: e.target_label, normalized_text: e.target_label?.toLowerCase() || "" },
            confidence: e.confidence || 0,
            evidence_text: "",
            text_span: "",
            extraction_method: "unified",
            slice_id: "",
            page: 0,
          })));
          setContradictions([]);
        }
      } else {
        // Load single document graph
        const [enR, reR, coR] = await Promise.all([
          fetchEntitiesByDocument(documentId),
          fetchRelationsByDocument(documentId),
          fetchContradictionsByDocument(documentId),
        ]);
        setEntities((enR.data as any)?.items ?? []);
        setRelations((reR.data as any)?.items ?? []);
        setContradictions(((coR.data as any)?.items ?? []).slice(0, 200));
      }
    } catch (e) {
      console.error("Graph load error:", e);
    } finally {
      setLoading(false);
    }
  }, [documentId, graphMode]);

  useEffect(() => { load(); }, [load]);

  // Load anomalies
  const loadAnomalies = useCallback(async () => {
    if (!documentId) return;
    setLoadingAnomalies(true);
    try {
      const resp = await fetch(`/api/proxy/api/v1/graph_anomaly_resolver/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          document_id: documentId,
          entities: entities.map((e: any) => ({
            entity_id: e.entity_id,
            entity_type: e.entity_type,
            raw_text: e.raw_text,
            normalized_text: e.normalized_text,
            slice_id: e.slice_id,
            start_char: e.start_char,
            end_char: e.end_char,
            confidence: e.confidence,
            status: e.status,
            page: e.page,
            source_text: e.source_text,
          })),
          relations: relations.map((r: any) => ({
            source_entity_id: r.source_entity_id,
            target_entity_id: r.target_entity_id,
            relation_type: r.relation_type,
          })),
          slices: [],
        }),
      });
      const data = await resp.json();
      const result = data?.data || {};
      setAnomalies(result.anomalies || []);
      setAnomalyStats(result.stats || null);
    } catch (e) {
      console.error("Anomaly load error:", e);
    } finally {
      setLoadingAnomalies(false);
    }
  }, [documentId, entities, relations]);

  useEffect(() => {
    if (showAnomalies && entities.length > 0) {
      loadAnomalies();
    }
  }, [showAnomalies, entities.length]);

  // Build graph nodes + edges
  const { nodes, edges, nodeMap } = useMemo(() => {
    // Deduplicate entities by normalized_text + type (merge duplicates)
    const entityGroups = new Map<string, { items: EntityItem[]; label: string; type: string }>();
    for (const e of entities) {
      const key = `${e.normalized_text || e.raw_text}|${e.entity_type}`;
      if (!entityGroups.has(key)) {
        entityGroups.set(key, { items: [], label: e.raw_text, type: e.entity_type });
      }
      entityGroups.get(key)!.items.push(e);
    }

    // Circular layout for groups
    const nodeList: GraphNode[] = [];
    const groupArray = Array.from(entityGroups.entries());
    const centerX = 500;
    const centerY = 400;
    const radius = Math.min(300, 40 + groupArray.length * 8);

    groupArray.forEach(([key, group], i) => {
      const angle = (i / groupArray.length) * 2 * Math.PI;
      const allIds = new Set(group.items.map(e => e.entity_id));
      const isAffected = affectedNodeIds ? group.items.some(e => affectedNodeIds.has(e.entity_id)) : false;
      nodeList.push({
        id: key,
        label: group.label.length > 18 ? group.label.slice(0, 16) + "…" : group.label,
        type: group.type,
        x: centerX + radius * Math.cos(angle),
        y: centerY + radius * Math.sin(angle),
        isAffected,
      });
      // Store mapping from entity_id to group key
      for (const item of group.items) {
        (allIds as any)._groupKey = key;
      }
    });

    // Build entity_id → group_key mapping
    const idToKey = new Map<string, string>();
    for (const [key, group] of entityGroups) {
      for (const item of group.items) {
        idToKey.set(item.entity_id, key);
      }
    }

    // Build edges
    const edgeList: GraphEdge[] = [];
    const seenEdges = new Set<string>();
    for (const r of relations) {
      const sourceKey = idToKey.get(r.source_entity_id);
      const targetKey = idToKey.get(r.target_entity_id);
      if (!sourceKey || !targetKey || sourceKey === targetKey) continue;
      const edgeKey = `${sourceKey}|${r.relation_type}|${targetKey}`;
      if (seenEdges.has(edgeKey)) continue;
      seenEdges.add(edgeKey);
      edgeList.push({
        source: sourceKey,
        target: targetKey,
        type: r.relation_type,
        color: EDGE_COLORS[r.relation_type] || "#9ca3af",
      });
    }

    return { nodes: nodeList, edges: edgeList, nodeMap: idToKey };
  }, [entities, relations, affectedNodeIds]);

  // Filter by search + type
  const visibleNodes = useMemo(() => {
    return nodes.filter(n => {
      if (typeFilter.size > 0 && !typeFilter.has(n.type)) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        if (!n.label.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [nodes, search, typeFilter]);

  const visibleNodeIds = useMemo(() => new Set(visibleNodes.map(n => n.id)), [visibleNodes]);
  const visibleEdges = useMemo(() => {
    return edges.filter(e => visibleNodeIds.has(e.source) && visibleNodeIds.has(e.target));
  }, [edges, visibleNodeIds]);

  // Entity types present
  const typesPresent = useMemo(() => {
    const set = new Set(nodes.map(n => n.type));
    return Array.from(set).sort();
  }, [nodes]);

  if (loading) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground py-12 justify-center">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading graph…
      </div>
    );
  }

  if (nodes.length === 0) {
    return (
      <div className="text-sm text-muted-foreground py-12 text-center">
        No graph data. Run pipeline first.
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {/* Graph mode switcher */}
      <div className="flex items-center gap-2 p-2 border border-border rounded-lg bg-secondary/20">
        <button
          className={`text-xs px-3 py-1.5 rounded-md transition-colors ${
            graphMode === "single"
              ? "bg-foreground text-background"
              : "text-muted-foreground hover:bg-secondary"
          }`}
          onClick={() => { setGraphMode("single"); setShowAnomalies(false); }}
          disabled={!documentId}
        >
          📄 Граф документа
        </button>
        <button
          className={`text-xs px-3 py-1.5 rounded-md transition-colors ${
            graphMode === "unified"
              ? "bg-foreground text-background"
              : "text-muted-foreground hover:bg-secondary"
          }`}
          onClick={() => { setGraphMode("unified"); setShowAnomalies(false); }}
        >
          🌐 Единый граф (все источники)
        </button>
        {graphMode === "unified" && unifiedData && (
          <div className="ml-auto flex items-center gap-3 text-[10px] text-muted-foreground">
            <span>📄 {unifiedData.documents_merged} docs</span>
            <span>● {unifiedData.total_nodes} nodes</span>
            <span>→ {unifiedData.total_edges} edges</span>
            {unifiedData.cross_document_entities > 0 && (
              <span className="text-amber-600 dark:text-amber-400">
                ⚡ {unifiedData.cross_document_entities} cross-doc
              </span>
            )}
          </div>
        )}
      </div>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
          <Input
            placeholder="Search nodes…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="h-8 pl-7 text-xs"
          />
        </div>
        <Button variant="ghost" size="sm" className="h-8 text-xs" onClick={() => setZoom(z => Math.min(2, z + 0.2))}>
          <ZoomIn className="h-3.5 w-3.5" />
        </Button>
        <Button variant="ghost" size="sm" className="h-8 text-xs" onClick={() => setZoom(z => Math.max(0.5, z - 0.2))}>
          <ZoomOut className="h-3.5 w-3.5" />
        </Button>
        <Button variant="ghost" size="sm" className="h-8 text-xs" onClick={() => setZoom(1)}>
          <Maximize className="h-3.5 w-3.5" />
        </Button>
        <Button variant="ghost" size="sm" className="h-8 text-xs" onClick={load}>
          <RefreshCw className="h-3.5 w-3.5" />
        </Button>
        <Button
          variant={showAnomalies ? "default" : "outline"}
          size="sm"
          className="h-8 text-xs"
          onClick={() => setShowAnomalies((v) => !v)}
          disabled={loadingAnomalies}
        >
          {loadingAnomalies ? <Loader2 className="h-3.5 w-3.5 animate-spin mr-1" /> : <AlertTriangle className="h-3.5 w-3.5 mr-1" />}
          Anomalies
          {anomalyStats && ` (${anomalyStats.anomalies_found || 0})`}
        </Button>
      </div>

      {/* Anomaly stats + list */}
      {showAnomalies && anomalyStats && (
        <div className="border border-amber-200 dark:border-amber-900 bg-amber-50 dark:bg-amber-950/30 rounded-lg p-3 space-y-2">
          <div className="flex items-center gap-2 text-xs font-medium">
            <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
            Graph Anomaly Report
          </div>
          <div className="grid grid-cols-3 md:grid-cols-6 gap-2 text-[10px]">
            <div className="text-center"><div className="text-muted-foreground">Isolated</div><div className="font-bold text-amber-700">{anomalyStats.isolated_nodes || 0}</div></div>
            <div className="text-center"><div className="text-muted-foreground">Dangling params</div><div className="font-bold text-amber-700">{anomalyStats.dangling_parameters || 0}</div></div>
            <div className="text-center"><div className="text-muted-foreground">Material w/o process</div><div className="font-bold text-amber-700">{anomalyStats.materials_without_process || 0}</div></div>
            <div className="text-center"><div className="text-muted-foreground">Result w/o cond</div><div className="font-bold text-amber-700">{anomalyStats.results_without_conditions || 0}</div></div>
            <div className="text-center"><div className="text-muted-foreground">Candidate edges</div><div className="font-bold text-amber-700">{anomalyStats.candidate_edges_proposed || 0}</div></div>
            <div className="text-center"><div className="text-muted-foreground">Sent to review</div><div className="font-bold text-amber-700">{anomalyStats.sent_to_review || 0}</div></div>
          </div>
          {/* Anomaly list */}
          <div className="max-h-48 overflow-y-auto space-y-1 mt-2">
            {anomalies.slice(0, 20).map((a, i) => (
              <div
                key={i}
                className={`text-xs border-l-2 pl-2 py-1 cursor-pointer hover:bg-amber-100 dark:hover:bg-amber-900/40 ${
                  a.severity === "high" ? "border-l-red-500" : a.severity === "medium" ? "border-l-amber-500" : "border-l-yellow-500"
                }`}
                onClick={() => setSelectedAnomaly(a === selectedAnomaly ? null : a)}
              >
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[9px] px-1 rounded bg-amber-200 dark:bg-amber-900 text-amber-800 dark:text-amber-300">{a.anomaly_type}</span>
                  <span className="font-medium">{a.node_label}</span>
                  <span className="text-muted-foreground">({a.node_type})</span>
                  <span className="text-[9px] text-muted-foreground">severity: {a.severity}</span>
                </div>
                {selectedAnomaly === a && (
                  <div className="mt-1 space-y-1">
                    <p className="text-[10px] text-muted-foreground">{a.reason}</p>
                    {a.candidate_edges && a.candidate_edges.length > 0 ? (
                      <div className="space-y-0.5">
                        <p className="text-[9px] font-medium">Candidate edges:</p>
                        {a.candidate_edges.map((ce: any, j: number) => (
                          <div key={j} className="text-[9px] font-mono pl-2">
                            {ce.source_label} ──{ce.relation_type}──→ {ce.target_label} (conf={ce.confidence}, needs_review={ce.requires_expert_review ? "✓" : "✗"})
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="text-[9px] text-muted-foreground italic">No candidate edges found</p>
                    )}
                  </div>
                )}
              </div>
            ))}
            {anomalies.length > 20 && <p className="text-[9px] text-muted-foreground text-center">+{anomalies.length - 20} more</p>}
          </div>
        </div>
      )}

      {/* Type filter chips */}
      <div className="flex flex-wrap gap-1">
        {typesPresent.map(t => (
          <button
            key={t}
            className={`text-[10px] px-2 py-0.5 rounded-sm border transition-all ${
              typeFilter.size === 0 || typeFilter.has(t)
                ? "border-foreground/30 bg-secondary/50"
                : "border-transparent opacity-40"
            }`}
            style={{ borderLeft: `3px solid ${TYPE_COLORS[t] || "#9ca3af"}` }}
            onClick={() => {
              setTypeFilter(prev => {
                const next = new Set(prev);
                if (next.has(t)) next.delete(t);
                else next.add(t);
                return next;
              });
            }}
          >
            {t} ({nodes.filter(n => n.type === t).length})
          </button>
        ))}
      </div>

      {/* Stats */}
      <div className="flex gap-4 text-xs text-muted-foreground">
        <span>Nodes: {visibleNodes.length}/{nodes.length}</span>
        <span>Edges: {visibleEdges.length}/{edges.length}</span>
        {affectedNodeIds && affectedNodeIds.size > 0 && (
          <span className="text-amber-600 dark:text-amber-400">
            ⚡ Affected by query: {affectedNodeIds.size}
          </span>
        )}
      </div>

      {/* SVG Graph */}
      <div className="border border-border rounded-lg bg-background overflow-hidden">
        <svg
          viewBox="0 0 1000 800"
          className="w-full h-[600px]"
          style={{ transform: `scale(${zoom})`, transformOrigin: "center" }}
        >
          <defs>
            {Object.entries(EDGE_COLORS).map(([type, color]) => (
              <marker key={type} id={`arrow-${type}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                <path d="M 0 0 L 10 5 L 0 10 z" fill={color} />
              </marker>
            ))}
          </defs>

          {/* Edges */}
          {visibleEdges.map((e, i) => {
            const source = nodes.find(n => n.id === e.source);
            const target = nodes.find(n => n.id === e.target);
            if (!source || !target) return null;
            const isHighlighted = (hoveredNode === e.source || hoveredNode === e.target || selectedNode === e.source || selectedNode === e.target);
            return (
              <line
                key={i}
                x1={source.x}
                y1={source.y}
                x2={target.x}
                y2={target.y}
                stroke={e.color}
                strokeWidth={isHighlighted ? 2.5 : 1}
                strokeOpacity={isHighlighted ? 1 : 0.4}
                markerEnd={`url(#arrow-${e.type})`}
                className="transition-all"
              />
            );
          })}

          {/* Nodes */}
          {visibleNodes.map(n => {
            const color = TYPE_COLORS[n.type] || "#9ca3af";
            const isSelected = selectedNode === n.id;
            const isHovered = hoveredNode === n.id;
            const r = n.isAffected ? 16 : 12;
            return (
              <g
                key={n.id}
                transform={`translate(${n.x}, ${n.y})`}
                className="cursor-pointer transition-all"
                onMouseEnter={() => setHoveredNode(n.id)}
                onMouseLeave={() => setHoveredNode(null)}
                onClick={() => setSelectedNode(cur => cur === n.id ? null : n.id)}
              >
                {n.isAffected && (
                  <circle r={r + 6} fill="none" stroke="#f59e0b" strokeWidth={2} strokeDasharray="4 2" className="animate-pulse" />
                )}
                {isSelected && (
                  <circle r={r + 4} fill="none" stroke="#0f172a" strokeWidth={2} />
                )}
                <circle
                  r={r}
                  fill={color + "30"}
                  stroke={color}
                  strokeWidth={isSelected || isHovered ? 2.5 : 1.5}
                />
                <text
                  y={r + 12}
                  textAnchor="middle"
                  fontSize={10}
                  fill="#0f172a"
                  className="pointer-events-none select-none font-medium"
                >
                  {n.label}
                </text>
                {isHovered && (
                  <text y={-r - 5} textAnchor="middle" fontSize={8} fill="#64748b" className="pointer-events-none">
                    {n.type}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      </div>

      {/* Selected node details */}
      {selectedNode && (
        <div className="border border-border rounded-lg p-3 bg-secondary/20">
          {(() => {
            const node = nodes.find(n => n.id === selectedNode);
            if (!node) return null;
            const connectedEdges = edges.filter(e => e.source === selectedNode || e.target === selectedNode);
            const color = TYPE_COLORS[node.type] || "#9ca3af";
            return (
              <div className="space-y-2">
                <div className="flex items-center gap-2">
                  <span className="h-3 w-3 rounded-full" style={{ background: color }} />
                  <span className="font-mono font-semibold text-sm">{node.label}</span>
                  <Badge variant="outline" className="text-[10px]" style={{ borderColor: color, color }}>{node.type}</Badge>
                  {node.isAffected && <Badge variant="outline" className="text-[10px] border-amber-400 text-amber-600">⚡ affected</Badge>}
                </div>
                <div className="text-xs text-muted-foreground">
                  Connections: {connectedEdges.length}
                </div>
                <div className="space-y-1 max-h-40 overflow-y-auto">
                  {connectedEdges.slice(0, 15).map((e, i) => {
                    const other = e.source === selectedNode ? nodes.find(n => n.id === e.target) : nodes.find(n => n.id === e.source);
                    const direction = e.source === selectedNode ? "→" : "←";
                    return (
                      <div key={i} className="flex items-center gap-2 text-xs">
                        <span className="text-muted-foreground">{direction}</span>
                        <span className="px-1 rounded-sm text-[9px]" style={{ background: e.color + "20", color: e.color }}>{e.type}</span>
                        <span className="font-mono">{other?.label}</span>
                      </div>
                    );
                  })}
                  {connectedEdges.length > 15 && <p className="text-[10px] text-muted-foreground">+{connectedEdges.length - 15} more</p>}
                </div>
              </div>
            );
          })()}
        </div>
      )}

      {/* Legend */}
      <div className="flex flex-wrap gap-2 text-[10px]">
        <span className="text-muted-foreground">Edge types:</span>
        {Object.entries(EDGE_COLORS).map(([type, color]) => (
          <span key={type} className="inline-flex items-center gap-1">
            <span className="h-0.5 w-4 rounded-full" style={{ background: color }} />
            {type}
          </span>
        ))}
      </div>
    </div>
  );
}
