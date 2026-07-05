"use client";

import { PipelineSummary } from "@/lib/use-pipeline";

function fmt(val: unknown): string {
  if (val == null) return "—";
  if (typeof val === "number") return val.toString();
  if (typeof val === "string") return val;
  if (typeof val === "object" && val !== null) {
    return Object.entries(val as Record<string, unknown>)
      .map(([k, v]) => `${k}:${v}`)
      .join(" ");
  }
  return String(val);
}

function Metric({ label, value }: { label: string; value: unknown }) {
  return (
    <div>
      <p className="text-[10px] text-muted-foreground uppercase tracking-wide">{label}</p>
      <p className="text-sm font-medium mt-0.5">{fmt(value)}</p>
    </div>
  );
}

function GroupRow({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="border-t border-border py-4 first:border-t-0">
      <p className="text-xs text-muted-foreground mb-3">{title}</p>
      <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-6 gap-4">
        {children}
      </div>
    </div>
  );
}

export function SummaryCards({ summary }: { summary: PipelineSummary }) {
  const s = summary as any;
  return (
    <div>
      <GroupRow title="Group 1 — Документы">
        <Metric label="Pages" value={s.page_count} />
        <Metric label="Blocks" value={s.block_count} />
        <Metric label="Slices" value={s.slice_count} />
        <Metric label="OCR" value={s.ocr_status} />
        <Metric label="Entities" value={s.entity_count} />
        <Metric label="Relations" value={s.relation_count} />
      </GroupRow>
      <GroupRow title="Group 2 — Смысл">
        <Metric label="Terms" value={s.normalized_terms_count} />
        <Metric label="Conf avg" value={s.confidence_average != null ? s.confidence_average.toFixed(1) : "—"} />
        <Metric label="Conf levels" value={s.confidence_levels} />
      </GroupRow>
      <GroupRow title="Group 3 — Проверка">
        <Metric label="Validation" value={s.validation_item_count} />
        <Metric label="Val statuses" value={s.validation_status_counts} />
        <Metric label="Contradictions" value={s.contradiction_count} />
        <Metric label="Versions" value={s.fact_versions_created} />
        <Metric label="Pending" value={s.reviews_pending} />
        <Metric label="Green" value={s.green_count ?? 0} />
      </GroupRow>
      <GroupRow title="Group 4 — Граф и поиск">
        <Metric label="Nodes" value={s.graph_node_count} />
        <Metric label="Edges" value={s.graph_edge_count} />
        <Metric label="Node types" value={s.graph_node_types} />
        <Metric label="Edge types" value={s.graph_edge_types} />
        <Metric label="Search" value={s.search_results_count} />
        <Metric label="Semantic" value={s.semantic_results_count} />
        <Metric label="Route" value={s.query_router_route} />
      </GroupRow>
    </div>
  );
}
