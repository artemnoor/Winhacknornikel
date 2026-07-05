"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchEntitiesByDocument, fetchRelationsByDocument, EntityItem, RelationItem } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Loader2, Search, ZoomIn, ZoomOut, RefreshCw, X, Network, Move } from "lucide-react";

const TYPE_CONFIG: Record<string, { hex: string; bg: string; label: string }> = {
  Material:     { hex: "#f59e0b", bg: "#fef3c7", label: "Материал" },
  Process:      { hex: "#3b82f6", bg: "#dbeafe", label: "Процесс" },
  Equipment:    { hex: "#f97316", bg: "#ffedd5", label: "Оборудование" },
  Property:     { hex: "#06b6d4", bg: "#cffafe", label: "Свойство" },
  Parameter:    { hex: "#8b5cf6", bg: "#ede9fe", label: "Параметр" },
  Result:       { hex: "#22c55e", bg: "#dcfce7", label: "Результат" },
  Publication:  { hex: "#64748b", bg: "#f1f5f9", label: "Публикация" },
  Facility:     { hex: "#6366f1", bg: "#e0e7ff", label: "Предприятие" },
  Geography:    { hex: "#10b981", bg: "#d1fae5", label: "География" },
  Experiment:   { hex: "#a855f7", bg: "#f3e8ff", label: "Эксперимент" },
  Claim:        { hex: "#f43f5e", bg: "#ffe4e6", label: "Утверждение" },
  Expert:       { hex: "#14b8a6", bg: "#ccfbf1", label: "Эксперт" },
  Unit:         { hex: "#a1a1aa", bg: "#f4f4f5", label: "Единица" },
  Unknown:      { hex: "#9ca3af", bg: "#f9fafb", label: "Неизвестно" },
};

const EDGE_COLORS: Record<string, string> = {
  uses_material: "#f59e0b", has_parameter: "#8b5cf6", operates_at_condition: "#3b82f6",
  has_property: "#06b6d4", has_result: "#22c55e", uses_equipment: "#f97316",
  described_in: "#64748b", validated_by: "#10b981", produces_output: "#f59e0b",
  reduces_emission: "#10b981", has_stage: "#6366f1", uses_method: "#a855f7",
  measured_by: "#a1a1aa", performed_at: "#10b981", performed_by: "#14b8a6",
};

const RELATION_LABELS: Record<string, string> = {
  uses_material: "использует", has_parameter: "параметр", operates_at_condition: "при условии",
  has_property: "свойство", has_result: "результат", uses_equipment: "оборудование",
  described_in: "описан в", validated_by: "подтверждён", produces_output: "производит",
  reduces_emission: "снижает", has_stage: "стадия", uses_method: "метод",
};

function getTypeColor(type: string) { return TYPE_CONFIG[type] ?? TYPE_CONFIG.Unknown; }

// === Simple force-directed layout ===
interface FNode { id: string; label: string; type: string; x: number; y: number; vx: number; vy: number; isAffected?: boolean; confidence: number; }
interface FEdge { source: string; target: string; type: string; color: string; confidence: number; evidence: string; }

function runForceLayout(nodes: FNode[], edges: FEdge[], iterations: number = 200) {
  const W = 1200, H = 900;
  const k = Math.sqrt((W * H) / Math.max(nodes.length, 1)) * 0.6;
  const center = { x: W / 2, y: H / 2 };

  for (let iter = 0; iter < iterations; iter++) {
    // Repulsion
    for (let i = 0; i < nodes.length; i++) {
      let fx = 0, fy = 0;
      for (let j = 0; j < nodes.length; j++) {
        if (i === j) continue;
        const dx = nodes[i].x - nodes[j].x;
        const dy = nodes[i].y - nodes[j].y;
        const dist = Math.sqrt(dx * dx + dy * dy) + 0.1;
        const force = (k * k) / dist;
        fx += (dx / dist) * force;
        fy += (dy / dist) * force;
      }
      // Attraction to center
      const cdx = center.x - nodes[i].x;
      const cdy = center.y - nodes[i].y;
      const cdist = Math.sqrt(cdx * cdx + cdy * cdy) + 0.1;
      fx += (cdx / cdist) * 0.5;
      fy += (cdy / cdist) * 0.5;

      nodes[i].vx = (nodes[i].vx + fx * 0.01) * 0.85;
      nodes[i].vy = (nodes[i].vy + fy * 0.01) * 0.85;
    }

    // Attraction (edges)
    for (const e of edges) {
      const s = nodes.find(n => n.id === e.source);
      const t = nodes.find(n => n.id === e.target);
      if (!s || !t) continue;
      const dx = t.x - s.x;
      const dy = t.y - s.y;
      const dist = Math.sqrt(dx * dx + dy * dy) + 0.1;
      const force = (dist * dist) / k;
      const fx = (dx / dist) * force * 0.01;
      const fy = (dy / dist) * force * 0.01;
      s.vx += fx; s.vy += fy;
      t.vx -= fx; t.vy -= fy;
    }

    // Apply
    for (const n of nodes) {
      n.x += n.vx;
      n.y += n.vy;
      // Keep in bounds
      n.x = Math.max(60, Math.min(W - 60, n.x));
      n.y = Math.max(60, Math.min(H - 60, n.y));
    }
  }
}

export function KnowledgeMap({ documentId, unifiedMode, affectedNodeIds, fullScreen }: {
  documentId?: string; unifiedMode?: boolean; affectedNodeIds?: Set<string>; fullScreen?: boolean;
}) {
  const [loading, setLoading] = useState(true);
  const [entities, setEntities] = useState<EntityItem[]>([]);
  const [relations, setRelations] = useState<RelationItem[]>([]);
  const [search, setSearch] = useState("");
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [hoveredNode, setHoveredNode] = useState<string | null>(null);
  const [typeFilter, setTypeFilter] = useState<Set<string>>(new Set());
  const [isPanning, setIsPanning] = useState(false);
  const [panStart, setPanStart] = useState({ x: 0, y: 0 });
  const svgRef = useRef<SVGSVGElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      let ents: EntityItem[] = []; let rels: RelationItem[] = [];
      if (unifiedMode) {
        const r = await fetch("/api/proxy/api/v1/documents/unified/graph", { signal: AbortSignal.timeout(15000) });
        if (r.ok) {
          const d = (await r.json())?.data || {};
          ents = (d.nodes || []).map((n: any) => ({ entity_id: n.node_id, entity_type: n.type, raw_text: n.label, normalized_text: n.normalized_text || "", confidence: n.confidence || 0, status: n.status || "candidate", slice_id: "", page: 0, start_char: 0, end_char: 0, source_text: "" }));
          rels = (d.edges || []).map((e: any, i: number) => ({ relation_id: `u-${i}`, relation_type: e.relation_type, status: "candidate", source_entity_id: e.source_label, target_entity_id: e.target_label, source_entity: { entity_id: e.source_label, entity_type: e.source_type, raw_text: e.source_label, normalized_text: "" }, target_entity: { entity_id: e.target_label, entity_type: e.target_type, raw_text: e.target_label, normalized_text: "" }, confidence: e.confidence || 0, evidence_text: "", extraction_method: "unified", slice_id: "", page: 0 }));
        }
      } else if (documentId) {
        const [enR, reR] = await Promise.all([fetchEntitiesByDocument(documentId), fetchRelationsByDocument(documentId)]);
        ents = (enR.data as any)?.items ?? []; rels = (reR.data as any)?.items ?? [];
      }
      ents = ents.filter(e => e.entity_type !== "Unknown");
      setEntities(ents); setRelations(rels);
    } catch (e) { console.error("Load error:", e); }
    finally { setLoading(false); }
  }, [documentId, unifiedMode]);

  useEffect(() => { load(); }, [load]);

  // Build graph with force-directed layout
  const { nodes, edges } = useMemo(() => {
    const groupMap = new Map<string, { items: EntityItem[]; label: string; type: string }>();
    for (const e of entities) {
      const key = `${e.normalized_text || e.raw_text}|${e.entity_type}`;
      if (!groupMap.has(key)) groupMap.set(key, { items: [], label: e.raw_text, type: e.entity_type });
      groupMap.get(key)!.items.push(e);
    }
    const idToKey = new Map<string, string>();
    for (const [key, group] of groupMap) for (const item of group.items) idToKey.set(item.entity_id, key);

    // Init nodes with random positions
    const groups = Array.from(groupMap.entries());
    const fNodes: FNode[] = groups.map(([key, group], i) => {
      const angle = (i / groups.length) * 2 * Math.PI;
      const r = 200 + Math.random() * 100;
      const isAffected = affectedNodeIds ? group.items.some(e => affectedNodeIds.has(e.entity_id)) : false;
      return {
        id: key, label: group.label.length > 18 ? group.label.slice(0, 16) + "…" : group.label,
        type: group.type, x: 600 + r * Math.cos(angle), y: 450 + r * Math.sin(angle),
        vx: 0, vy: 0, isAffected, confidence: group.items[0]?.confidence || 0,
      };
    });

    // Build edges
    const fEdges: FEdge[] = []; const seen = new Set<string>();
    for (const r of relations) {
      const srcKey = idToKey.get(r.source_entity_id); const tgtKey = idToKey.get(r.target_entity_id);
      if (!srcKey || !tgtKey || srcKey === tgtKey) continue;
      const ek = `${srcKey}|${r.relation_type}|${tgtKey}`;
      if (seen.has(ek)) continue; seen.add(ek);
      fEdges.push({ source: srcKey, target: tgtKey, type: r.relation_type, color: EDGE_COLORS[r.relation_type] || "#9ca3af", confidence: r.confidence || 0, evidence: r.evidence_text || "" });
    }

    // Run force-directed layout
    runForceLayout(fNodes, fEdges, 300);
    return { nodes: fNodes, edges: fEdges };
  }, [entities, relations, affectedNodeIds]);

  const visibleNodes = useMemo(() => nodes.filter(n => {
    if (typeFilter.size > 0 && !typeFilter.has(n.type)) return false;
    if (search.trim() && !n.label.toLowerCase().includes(search.toLowerCase())) return false;
    return true;
  }), [nodes, search, typeFilter]);

  const visibleNodeIds = useMemo(() => new Set(visibleNodes.map(n => n.id)), [visibleNodes]);
  const visibleEdges = useMemo(() => edges.filter(e => visibleNodeIds.has(e.source) && visibleNodeIds.has(e.target)), [edges, visibleNodeIds]);
  const typesPresent = useMemo(() => Array.from(new Set(nodes.map(n => n.type))).sort(), [nodes]);

  // Pan handling
  const onMouseDown = (e: React.MouseEvent) => {
    if (e.button === 0 && !(e.target as HTMLElement).closest("circle")) {
      setIsPanning(true);
      setPanStart({ x: e.clientX - pan.x, y: e.clientY - pan.y });
    }
  };
  const onMouseMove = (e: React.MouseEvent) => {
    if (isPanning) {
      setPan({ x: e.clientX - panStart.x, y: e.clientY - panStart.y });
    }
  };
  const onMouseUp = () => setIsPanning(false);

  // Wheel zoom
  const onWheel = (e: React.WheelEvent) => {
    e.preventDefault();
    const delta = e.deltaY > 0 ? 0.9 : 1.1;
    setZoom(z => Math.max(0.2, Math.min(3, z * delta)));
  };

  if (loading) return <div className="flex items-center gap-2 text-sm text-muted-foreground py-12 justify-center"><Loader2 className="h-4 w-4 animate-spin" /> Загрузка…</div>;
  if (nodes.length === 0) return <div className="text-sm text-muted-foreground py-12 text-center">Нет данных.</div>;

  const heightStyle = fullScreen ? "h-full" : "h-[500px]";

  return (
    <div className={`flex flex-col ${fullScreen ? "h-full" : ""} space-y-2`}>
      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2 shrink-0">
        <div className="relative flex-1 min-w-[120px]">
          <Search className="absolute left-2 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
          <Input placeholder="Поиск…" value={search} onChange={(e) => setSearch(e.target.value)} className="h-7 pl-7 text-xs" />
        </div>
        <Button variant="ghost" size="sm" className="h-7 px-1.5" onClick={() => setZoom(z => Math.min(3, z + 0.2))} title="Приблизить"><ZoomIn className="h-3.5 w-3.5" /></Button>
        <Button variant="ghost" size="sm" className="h-7 px-1.5" onClick={() => setZoom(z => Math.max(0.2, z - 0.2))} title="Отдалить"><ZoomOut className="h-3.5 w-3.5" /></Button>
        <Button variant="ghost" size="sm" className="h-7 px-1.5" onClick={() => { setZoom(1); setPan({x:0,y:0}); }} title="Сбросить"><RefreshCw className="h-3.5 w-3.5" /></Button>
        <span className="text-[10px] text-muted-foreground whitespace-nowrap">{visibleNodes.length} узлов · {visibleEdges.length} связей</span>
        {fullScreen && <span className="text-[10px] text-muted-foreground flex items-center gap-1"><Move className="h-3 w-3" />тяни для перемещения · колесо для зума</span>}
      </div>

      {/* Type filters */}
      <div className="flex flex-wrap gap-1 shrink-0">
        {typesPresent.map(t => {
          const c = getTypeColor(t);
          const isActive = typeFilter.size === 0 || typeFilter.has(t);
          return (
            <button key={t} onClick={() => setTypeFilter(prev => { const n = new Set(prev); if (n.has(t)) n.delete(t); else n.add(t); return n; })}
              className={`text-[10px] px-1.5 py-0.5 rounded-sm border transition-all ${isActive ? "" : "opacity-30"}`}
              style={{ borderColor: c.hex, background: c.bg, color: c.hex }}>
              {c.label} ({nodes.filter(n => n.type === t).length})
            </button>
          );
        })}
      </div>

      {/* Graph area */}
      <div className="flex gap-2 flex-1 min-h-0">
        <div
          className={`flex-1 border border-border rounded-lg bg-background overflow-hidden ${heightStyle} ${isPanning ? "cursor-grabbing" : "cursor-grab"}`}
          onMouseDown={onMouseDown} onMouseMove={onMouseMove} onMouseUp={onMouseUp} onMouseLeave={onMouseUp}
          onWheel={onWheel}
        >
          <svg ref={svgRef} viewBox="0 0 1200 900" className="w-full h-full" style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`, transformOrigin: "center", transition: isPanning ? "none" : "transform 0.1s" }}>
            <defs>
              {Object.entries(EDGE_COLORS).map(([type, color]) => (
                <marker key={type} id={`m-${type}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
                  <path d="M 0 0 L 10 5 L 0 10 z" fill={color} />
                </marker>
              ))}
            </defs>
            {/* Edges */}
            {visibleEdges.map((e, i) => {
              const src = nodes.find(n => n.id === e.source); const tgt = nodes.find(n => n.id === e.target);
              if (!src || !tgt) return null;
              const isHL = hoveredNode === e.source || hoveredNode === e.target || selectedNode === e.source || selectedNode === e.target;
              const mx = (src.x + tgt.x) / 2;
              const my = (src.y + tgt.y) / 2;
              const dx = tgt.x - src.x;
              const dy = tgt.y - src.y;
              const dist = Math.sqrt(dx * dx + dy * dy);
              const off = Math.min(25, dist * 0.12);
              const cx2 = mx - dy / dist * off;
              const cy2 = my + dx / dist * off;
              return (
                <g key={i}>
                  <path d={`M ${src.x} ${src.y} Q ${cx2} ${cy2} ${tgt.x} ${tgt.y}`}
                    fill="none" stroke={e.color} strokeWidth={isHL ? 2.5 : 1} strokeOpacity={isHL ? 0.9 : 0.25}
                    markerEnd={`url(#m-${e.type})`} className="transition-all" />
                  {isHL && (
                    <text x={cx2} y={cy2 - 4} textAnchor="middle" fontSize={8} fill={e.color} className="pointer-events-none select-none font-medium">
                      {RELATION_LABELS[e.type] || e.type}
                    </text>
                  )}
                </g>
              );
            })}
            {/* Nodes */}
            {visibleNodes.map(n => {
              const c = getTypeColor(n.type);
              const isSel = selectedNode === n.id;
              const isHov = hoveredNode === n.id;
              const r = n.isAffected ? 16 : 11;
              return (
                <g key={n.id} transform={`translate(${n.x}, ${n.y})`} className="cursor-pointer transition-all"
                  onMouseEnter={() => setHoveredNode(n.id)} onMouseLeave={() => setHoveredNode(null)}
                  onClick={(e) => { e.stopPropagation(); setSelectedNode(cur => cur === n.id ? null : n.id); }}>
                  {n.isAffected && <circle r={r + 6} fill="none" stroke="#f59e0b" strokeWidth={2} strokeDasharray="4 2" className="animate-pulse" />}
                  {isSel && <circle r={r + 4} fill="none" stroke="#0f172a" strokeWidth={2} />}
                  <circle r={r} fill={c.hex + "35"} stroke={c.hex} strokeWidth={isSel || isHov ? 2.5 : 1.5} />
                  <text y={r + 11} textAnchor="middle" fontSize={9} fill="#0f172a" className="pointer-events-none select-none font-medium">{n.label}</text>
                  {isHov && <text y={-r - 4} textAnchor="middle" fontSize={7} fill="#64748b" className="pointer-events-none">{c.label} · {Math.round(n.confidence * 100)}%</text>}
                </g>
              );
            })}
          </svg>
        </div>

        {/* Side panel */}
        {selectedNode && (
          <div className="w-64 shrink-0 border border-border rounded-lg p-3 bg-background overflow-y-auto">
            {(() => {
              const node = nodes.find(n => n.id === selectedNode);
              if (!node) return null;
              const c = getTypeColor(node.type);
              const ce = edges.filter(e => e.source === selectedNode || e.target === selectedNode);
              return (
                <div className="space-y-2">
                  <div className="flex items-center gap-2">
                    <span className="h-3 w-3 rounded-full" style={{ background: c.hex }} />
                    <h3 className="text-sm font-semibold truncate">{node.label}</h3>
                    {node.isAffected && <Badge variant="outline" className="text-[10px] border-amber-400 text-amber-600">⚡</Badge>}
                    <button onClick={() => setSelectedNode(null)} className="ml-auto"><X className="h-3 w-3 text-muted-foreground" /></button>
                  </div>
                  <div className="flex items-center gap-2 text-[10px]">
                    <Badge variant="outline" className="text-[10px]" style={{ borderColor: c.hex, color: c.hex }}>{c.label}</Badge>
                    <span className="text-muted-foreground">{Math.round(node.confidence * 100)}%</span>
                  </div>
                  <div className="text-[10px] text-muted-foreground">Связей: {ce.length}</div>
                  <div className="space-y-0.5 max-h-40 overflow-y-auto">
                    {ce.slice(0, 12).map((e, i) => {
                      const other = e.source === selectedNode ? nodes.find(n => n.id === e.target) : nodes.find(n => n.id === e.source);
                      const dir = e.source === selectedNode ? "→" : "←";
                      return (
                        <div key={i} className="flex items-center gap-1 text-[10px]">
                          <span className="text-muted-foreground">{dir}</span>
                          <span className="px-1 rounded-sm text-[9px]" style={{ background: e.color + "20", color: e.color }}>{RELATION_LABELS[e.type] || e.type}</span>
                          <span className="font-mono truncate flex-1">{other?.label}</span>
                          <span className="text-[9px] text-muted-foreground">{Math.round(e.confidence * 100)}%</span>
                        </div>
                      );
                    })}
                    {ce.length > 12 && <p className="text-[9px] text-muted-foreground">+{ce.length - 12}</p>}
                  </div>
                </div>
              );
            })()}
          </div>
        )}
      </div>
    </div>
  );
}
