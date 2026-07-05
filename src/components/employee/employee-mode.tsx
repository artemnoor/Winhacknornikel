"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Loader2, FileText, Network, MessageSquare, AlertTriangle, FolderOpen, Database, GitBranch, ShieldCheck, Upload, Search, FileSearch, Layers, Play, ChevronDown, X, BookOpen } from "lucide-react";
import { fetchDocuments, deleteDocument, DocumentListItem, fetchUnifiedGraph } from "@/lib/documents";
import { KnowledgeMap } from "./knowledge-map";
import { ChatPanel } from "@/components/pipeline/chat-panel";
import { SourcesManager } from "@/components/pipeline/sources-manager";
import { DictionaryPanel } from "@/components/pipeline/dictionary-panel";
import { SimpleSliceView } from "./simple-slice-view";
import { EntityGraphDrawer } from "@/components/pipeline/entity-graph-drawer";
import { fetchEntitiesByDocument, fetchRelationsByDocument, fetchContradictionsByDocument, EntityItem, RelationItem, ContradictionItem, uploadDocument, parseDocument, sliceDocument, runOcr } from "@/lib/api";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";

export function EmployeeMode({ onSwitchToAdmin }: { onSwitchToAdmin: () => void }) {
  const [documents, setDocuments] = useState<DocumentListItem[]>([]);
  const [activeDocId, setActiveDocId] = useState<string>("");
  const [activeTab, setActiveTab] = useState("home");
  const [stats, setStats] = useState({ docs: 0, entities: 0, relations: 0, contradictions: 0, anomalies: 0, pending: 0 });
  const [loading, setLoading] = useState(true);
  const [affectedNodes, setAffectedNodes] = useState<Set<string>>(new Set());
  const [drawerEntityId, setDrawerEntityId] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [graphOverlay, setGraphOverlay] = useState(false);

  // Upload state
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<string>("");
  const [pipelineRunning, setPipelineRunning] = useState(false);
  const [pipelineStage, setPipelineStage] = useState<string>("");
  const [pipelineDocId, setPipelineDocId] = useState<string>("");
  const [previewSlices, setPreviewSlices] = useState<any[]>([]);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    const docs = await fetchDocuments();
    setDocuments(docs);
    if (docs.length > 0 && !activeDocId) setActiveDocId(docs[0].document_id);
    const ug = await fetchUnifiedGraph();
    if (ug) {
      setStats({ docs: ug.documents_merged || docs.length, entities: ug.total_nodes || 0, relations: ug.total_edges || 0, contradictions: 0, anomalies: 0, pending: 0 });
    } else {
      setStats({ docs: docs.length, entities: 0, relations: 0, contradictions: 0, anomalies: 0, pending: 0 });
    }
    setLoading(false);
  }, [activeDocId]);

  useEffect(() => { load(); }, [load]);

  // Upload + pipeline
  const handleUploadAndProcess = useCallback(async () => {
    if (!file) return;
    setUploading(true);
    setPipelineRunning(true);
    try {
      setUploadProgress("Загрузка файла…");
      const docResp = await uploadDocument(file);
      const docId = (docResp.data as any)?.document_id;
      if (!docId) throw new Error("Не удалось получить document_id");
      setActiveDocId(docId);

      // === Fast pipeline: parse + slice on client, then async job for the rest ===
      // We skip client-side OCR — the backend's fast_mode auto-skips OCR when
      // the parser already extracted text, and runs OCR only when needed.
      setUploadProgress("Парсинг документа…");
      await parseDocument(docId);

      setUploadProgress("Нарезка на слайсы…");
      await sliceDocument(docId);

      // === Switch to slices tab IMMEDIATELY — user can start editing while pipeline runs ===
      setPipelineDocId(docId);
      setActiveTab("slices");

      setUploadProgress("Запуск пайплайна (быстрый режим)…");
      // Start async pipeline job in fast_mode (skips OCR/image_analysis,
      // reduces verifier limits, parallelizes Group 4)
      const jobResp = await fetch("/api/proxy/api/v1/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ document_id: docId, async: true, fast_mode: true }),
      }).then(r => r.json()).catch(() => null);

      const jobId = jobResp?.data?.job_id;
      if (jobId) {
        // Poll job status
        for (let i = 0; i < 60; i++) {
          await new Promise(r => setTimeout(r, 3000));
          const status = await fetch(`/api/proxy/api/v1/jobs/${jobId}`).then(r => r.json()).catch(() => null);
          const jobStatus = status?.data?.status;
          const stages = status?.data?.stages || {};
          // Find current running stage
          for (const [name, s] of Object.entries(stages)) {
            if ((s as any)?.status === "running") {
              setPipelineStage(name);
              break;
            }
          }
          if (jobStatus === "ok") {
            setUploadProgress("Готово!");
            setPipelineStage("");
            await load();
            setActiveTab("slices");
            break;
          }
          if (jobStatus === "failed") {
            setUploadProgress("Ошибка обработки");
            break;
          }
        }
      }
      setUploadProgress("");
    } catch (e) {
      setUploadProgress(`Ошибка: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setUploading(false);
      setPipelineRunning(false);
      setFile(null);
    }
  }, [file, load]);

  const openEntityDrawer = useCallback((entityId: string) => {
    setDrawerEntityId(entityId);
    setDrawerOpen(true);
    setAffectedNodes(prev => new Set([...prev, entityId]));
  }, []);

  const tabs = [
    { v: "home", l: "Главная", i: <Database className="h-3.5 w-3.5 mr-1.5" /> },
    { v: "upload", l: "Загрузить документ", i: <Upload className="h-3.5 w-3.5 mr-1.5" /> },
    { v: "slices", l: "Слайсы", i: <Layers className="h-3.5 w-3.5 mr-1.5" /> },
    { v: "map", l: "Карта знаний", i: <Network className="h-3.5 w-3.5 mr-1.5" /> },
    { v: "chat", l: "Чат с ИИ", i: <MessageSquare className="h-3.5 w-3.5 mr-1.5" /> },
    { v: "facts", l: "Факты и противоречия", i: <AlertTriangle className="h-3.5 w-3.5 mr-1.5" /> },
    { v: "dictionary", l: "Словарь", i: <BookOpen className="h-3.5 w-3.5 mr-1.5" /> },
    { v: "sources", l: "Источники", i: <FolderOpen className="h-3.5 w-3.5 mr-1.5" /> },
  ];

  return (
    <div className="min-h-screen bg-background">
      <header className="sticky top-0 z-50 border-b border-border bg-background/80 backdrop-blur-md">
        <div className="mx-auto max-w-7xl px-6 h-14 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <h1 className="text-sm font-semibold tracking-tight">Научный клубок</h1>
            <Badge variant="outline" className="text-[10px]">Режим сотрудника</Badge>
            {/* Document selector */}
            {documents.length > 0 && (
              <Select value={activeDocId} onValueChange={setActiveDocId}>
                <SelectTrigger className="h-8 w-[200px] text-xs">
                  <FileText className="h-3 w-3 mr-1.5 shrink-0 text-muted-foreground" />
                  <SelectValue placeholder="Выбрать документ" />
                </SelectTrigger>
                <SelectContent>
                  {documents.map((doc) => (
                    <SelectItem key={doc.document_id} value={doc.document_id} className="text-xs">
                      <span className="truncate">{doc.filename}</span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </div>
          <Button variant="ghost" size="sm" className="h-8 text-xs" onClick={onSwitchToAdmin}>
            Технический режим →
          </Button>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-6">
        <Tabs value={activeTab} onValueChange={setActiveTab}>
          <TabsList className="bg-transparent border-b border-border rounded-none w-full justify-start h-auto p-0 gap-6 overflow-x-auto">
            {tabs.map(t => (
              <TabsTrigger key={t.v} value={t.v}
                className="rounded-none border-b-2 border-transparent data-[state=active]:border-foreground data-[state=active]:bg-transparent data-[state=active]:shadow-none text-sm py-2 px-0 flex items-center whitespace-nowrap">
                {t.i}{t.l}
              </TabsTrigger>
            ))}
          </TabsList>

          {/* HOME */}
          <TabsContent value="home" className="mt-6 space-y-6">
            {loading ? (
              <div className="flex items-center gap-2 text-sm text-muted-foreground py-12 justify-center">
                <Loader2 className="h-4 w-4 animate-spin" /> Загрузка…
              </div>
            ) : (
              <>
                <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
                  <StatCard icon={<FileText className="h-4 w-4" />} label="Документов" value={stats.docs} color="text-blue-600" />
                  <StatCard icon={<Database className="h-4 w-4" />} label="Сущностей" value={stats.entities} color="text-amber-600" />
                  <StatCard icon={<GitBranch className="h-4 w-4" />} label="Связей" value={stats.relations} color="text-emerald-600" />
                  <StatCard icon={<AlertTriangle className="h-4 w-4" />} label="Противоречий" value={stats.contradictions} color="text-red-600" />
                  <StatCard icon={<Network className="h-4 w-4" />} label="Аномалий графа" value={stats.anomalies} color="text-orange-600" />
                  <StatCard icon={<ShieldCheck className="h-4 w-4" />} label="На проверке" value={stats.pending} color="text-violet-600" />
                </div>

                <Card className="p-5">
                  <h3 className="text-sm font-semibold mb-3">Что можно сделать</h3>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                    {[
                      { icon: <Upload className="h-4 w-4" />, label: "Загрузить новый документ", tab: "upload" },
                      { icon: <Layers className="h-4 w-4" />, label: "Посмотреть слайсы документа", tab: "slices" },
                      { icon: <Network className="h-4 w-4" />, label: "Посмотреть граф связей", tab: "map" },
                      { icon: <AlertTriangle className="h-4 w-4" />, label: "Проверить противоречия", tab: "facts" },
                      { icon: <MessageSquare className="h-4 w-4" />, label: "Задать вопрос ИИ", tab: "chat" },
                      { icon: <FileSearch className="h-4 w-4" />, label: "Узнать, откуда взят факт", tab: "slices" },
                    ].map((a, i) => (
                      <button key={i} onClick={() => setActiveTab(a.tab)}
                        className="flex items-center gap-3 p-3 border border-border rounded-lg hover:bg-secondary/30 transition-colors text-left">
                        <span className="text-muted-foreground">{a.icon}</span>
                        <span className="text-sm">{a.label}</span>
                      </button>
                    ))}
                  </div>
                </Card>

                <Card className="p-5">
                  <h3 className="text-sm font-semibold mb-3">Последние документы</h3>
                  <div className="space-y-2">
                    {documents.slice(0, 5).map(doc => (
                      <button key={doc.document_id} onClick={() => { setActiveDocId(doc.document_id); setActiveTab("slices"); }}
                        className="w-full flex items-center gap-3 p-2 border border-border rounded-lg hover:bg-secondary/30 transition-colors text-left">
                        <FileText className="h-4 w-4 text-muted-foreground shrink-0" />
                        <div className="flex-1 min-w-0">
                          <p className="text-sm font-medium truncate">{doc.filename}</p>
                          <p className="text-[10px] text-muted-foreground">{(doc.size_bytes / 1024).toFixed(0)} KB · {doc.status || "обработан"}</p>
                        </div>
                        <Badge variant="outline" className="text-[9px]">{doc.document_id.slice(0, 8)}…</Badge>
                      </button>
                    ))}
                    {documents.length === 0 && <p className="text-xs text-muted-foreground italic">Нет загруженных документов.</p>}
                  </div>
                </Card>
              </>
            )}
          </TabsContent>

          {/* UPLOAD */}
          <TabsContent value="upload" className="mt-6">
            <Card className="p-6 max-w-2xl mx-auto space-y-4">
              <h3 className="text-sm font-semibold">Загрузка документа</h3>
              <div
                className="border-2 border-dashed border-border rounded-xl p-8 text-center cursor-pointer hover:bg-secondary/30 transition-colors"
                onClick={() => fileInputRef.current?.click()}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) setFile(f); }}
              >
                {file ? (
                  <div>
                    <FileText className="h-8 w-8 mx-auto mb-2 text-muted-foreground" />
                    <p className="text-sm font-medium">{file.name}</p>
                    <p className="text-xs text-muted-foreground">{(file.size / 1024).toFixed(0)} KB</p>
                  </div>
                ) : (
                  <div className="text-muted-foreground">
                    <Upload className="h-8 w-8 mx-auto mb-2 opacity-40" />
                    <p className="text-sm">Перетащите файл или нажмите для выбора</p>
                    <p className="text-xs mt-1 opacity-60">PDF · DOCX · TXT · XLSX</p>
                  </div>
                )}
                <input ref={fileInputRef} type="file" className="hidden" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
              </div>

              {uploading && (
                <div className="space-y-2">
                  <div className="flex items-center gap-2 text-sm">
                    <Loader2 className="h-4 w-4 animate-spin" />
                    <span>{uploadProgress}</span>
                    {pipelineStage && <Badge variant="outline" className="text-[10px]">{pipelineStage}</Badge>}
                  </div>
                  <div className="h-1 bg-secondary rounded-full overflow-hidden">
                    <div className="h-full bg-foreground animate-pulse" style={{ width: "60%" }} />
                  </div>
                </div>
              )}

              <Button onClick={handleUploadAndProcess} disabled={!file || pipelineRunning} className="w-full">
                {pipelineRunning ? "Обработка…" : "Загрузить и обработать"}
              </Button>

              {/* Live slice preview during processing */}
              {pipelineRunning && previewSlices.length > 0 && (
                <div className="mt-4 border border-border rounded-lg p-3 bg-secondary/20">
                  <div className="flex items-center gap-2 mb-2">
                    <Layers className="h-3.5 w-3.5 text-muted-foreground" />
                    <span className="text-xs font-medium">Предпросмотр слайсов ({previewSlices.length})</span>
                    <span className="text-[10px] text-muted-foreground ml-auto">документ обрабатывается…</span>
                  </div>
                  <div className="max-h-60 overflow-y-auto space-y-1.5">
                    {previewSlices.slice(0, 8).map((s, i) => (
                      <div key={i} className="border-l-2 border-blue-400 pl-2 py-1">
                        <div className="flex items-center gap-2 text-[10px] text-muted-foreground">
                          <span className="font-mono">#{s.slice_index || i + 1}</span>
                          <Badge variant="outline" className="text-[9px] h-3.5 px-1 py-0">{s.slice_type || "paragraph"}</Badge>
                          <span>стр. {s.page_start}-{s.page_end}</span>
                          <span>·</span>
                          <span>{(s.text || "").length} символов</span>
                        </div>
                        <p className="text-[10px] mt-0.5 font-mono text-muted-foreground truncate">
                          {(s.text || "").slice(0, 120)}…
                        </p>
                      </div>
                    ))}
                    {previewSlices.length > 8 && (
                      <p className="text-[10px] text-muted-foreground text-center">
                        +{previewSlices.length - 8} ещё слайсов…
                      </p>
                    )}
                  </div>
                </div>
              )}

              {!uploading && !file && (
                <p className="text-[10px] text-muted-foreground text-center">
                  Документ автоматически пройдёт все этапы: парсинг → слайсы → сущности → связи → граф
                </p>
              )}
            </Card>
          </TabsContent>

          {/* SLICES */}
          <TabsContent value="slices" className="mt-6">
            {activeDocId ? (
              <SimpleSliceView documentId={activeDocId} />
            ) : (
              <div className="text-sm text-muted-foreground py-12 text-center border border-dashed border-border rounded-lg">
                Сначала загрузите документ.
              </div>
            )}
          </TabsContent>

          {/* KNOWLEDGE MAP */}
          <TabsContent value="map" className="mt-6">
            <div className="space-y-3">
              <div className="flex items-center gap-2">
                <button onClick={() => setActiveDocId(documents[0]?.document_id || "")}
                  className={`text-xs px-3 py-1.5 rounded-md ${activeDocId ? "bg-foreground text-background" : "text-muted-foreground"}`}>
                  📄 Граф документа
                </button>
                <button onClick={() => setActiveDocId("")}
                  className={`text-xs px-3 py-1.5 rounded-md ${!activeDocId ? "bg-foreground text-background" : "text-muted-foreground"}`}>
                  🌐 Единый граф
                </button>
              </div>
              <KnowledgeMap documentId={activeDocId || undefined} unifiedMode={!activeDocId} affectedNodeIds={affectedNodes} />
            </div>
          </TabsContent>

          {/* CHAT — full screen, graph in overlay */}
          <TabsContent value="chat" className="mt-4">
            <div className="relative h-[calc(100vh-160px)]">
              <ChatPanel documentId={activeDocId} onAffectedNodes={setAffectedNodes} />
              {/* Graph toggle button */}
              <button
                onClick={() => setGraphOverlay(true)}
                className="absolute bottom-4 right-4 z-10 flex items-center gap-2 px-3 py-2 rounded-lg bg-foreground text-background text-xs font-medium shadow-lg hover:opacity-90 transition-opacity"
              >
                <Network className="h-4 w-4" />
                Граф
                {affectedNodes.size > 0 && (
                  <span className="px-1.5 py-0.5 rounded-full bg-amber-500 text-white text-[10px]">{affectedNodes.size}</span>
                )}
              </button>
            </div>
          </TabsContent>

          {/* FACTS & CONTRADICTIONS */}
          <TabsContent value="facts" className="mt-6">
            <FactsView documentId={activeDocId} onEntityClick={openEntityDrawer} />
          </TabsContent>

          {/* DICTIONARY */}
          <TabsContent value="dictionary" className="mt-6">
            <DictionaryPanel />
          </TabsContent>

          {/* SOURCES */}
          <TabsContent value="sources" className="mt-6">
            <SourcesManager onDocumentsChanged={() => { load(); }} />
          </TabsContent>
        </Tabs>
      </main>

      {/* Entity Graph Drawer */}
      <EntityDrawerWrapper documentId={activeDocId} entityId={drawerEntityId} open={drawerOpen} onOpenChange={setDrawerOpen} onEntityClick={openEntityDrawer} />

      {/* Full-screen graph overlay */}
      {graphOverlay && (
        <div className="fixed inset-0 z-50 bg-background flex flex-col">
          <div className="flex items-center justify-between px-4 py-2 border-b border-border shrink-0">
            <div className="flex items-center gap-2">
              <Network className="h-4 w-4 text-muted-foreground" />
              <span className="text-sm font-semibold">Граф знаний</span>
              {affectedNodes.size > 0 && (
                <Badge variant="outline" className="text-[10px] border-amber-400 text-amber-600">⚡ {affectedNodes.size} затронуто</Badge>
              )}
            </div>
            <button onClick={() => setGraphOverlay(false)} className="flex items-center gap-1 px-3 py-1 text-xs rounded-lg border border-border hover:bg-secondary">
              <X className="h-3.5 w-3.5" /> Закрыть
            </button>
          </div>
          <div className="flex-1 p-3 min-h-0">
            <KnowledgeMap documentId={activeDocId || undefined} affectedNodeIds={affectedNodes} fullScreen />
          </div>
        </div>
      )}
    </div>
  );
}

// === Entity Drawer Wrapper ===
// Loads entities + relations + contradictions and passes to EntityGraphDrawer
function EntityDrawerWrapper({ documentId, entityId, open, onOpenChange, onEntityClick }: {
  documentId: string; entityId: string | null; open: boolean; onOpenChange: (v: boolean) => void; onEntityClick: (id: string) => void;
}) {
  const [entities, setEntities] = useState<EntityItem[]>([]);
  const [relations, setRelations] = useState<RelationItem[]>([]);
  const [contradictions, setContradictions] = useState<ContradictionItem[]>([]);

  useEffect(() => {
    if (!documentId || !open) return;
    Promise.all([
      fetchEntitiesByDocument(documentId),
      fetchRelationsByDocument(documentId),
      fetchContradictionsByDocument(documentId),
    ]).then(([enR, reR, coR]) => {
      setEntities((enR.data as any)?.items ?? []);
      setRelations((reR.data as any)?.items ?? []);
      setContradictions(((coR.data as any)?.items ?? []).slice(0, 200));
    }).catch(() => {});
  }, [documentId, open]);

  const entity = entityId ? entities.find(e => e.entity_id === entityId) ?? null : null;

  return (
    <EntityGraphDrawer
      entity={entity}
      allEntities={entities}
      allRelations={relations}
      allContradictions={contradictions}
      open={open}
      onOpenChange={onOpenChange}
      onEntityClick={(e) => onEntityClick(e.entity_id)}
    />
  );
}

function StatCard({ icon, label, value, color }: { icon: React.ReactNode; label: string; value: number; color: string }) {
  return (
    <Card className="p-3 text-center">
      <div className={`flex justify-center mb-1 ${color}`}>{icon}</div>
      <p className="text-xl font-bold tabular-nums">{value}</p>
      <p className="text-[10px] text-muted-foreground">{label}</p>
    </Card>
  );
}

// === Facts & Contradictions view ===
function FactsView({ documentId, onEntityClick }: { documentId: string; onEntityClick: (id: string) => void }) {
  const [loading, setLoading] = useState(true);
  const [contradictions, setContradictions] = useState<any[]>([]);
  const [entities, setEntities] = useState<any[]>([]);

  useEffect(() => {
    if (!documentId) { setLoading(false); return; }
    setLoading(true);
    Promise.all([
      fetchContradictionsByDocument(documentId),
      fetchEntitiesByDocument(documentId),
    ]).then(([coR, enR]) => {
      setContradictions(((coR.data as any)?.items ?? []).slice(0, 50));
      setEntities(((enR.data as any)?.items ?? []).filter((e: any) => e.confidence < 0.7).slice(0, 30));
    }).finally(() => setLoading(false));
  }, [documentId]);

  if (loading) return <div className="flex items-center gap-2 text-sm text-muted-foreground py-12 justify-center"><Loader2 className="h-4 w-4 animate-spin" /> Загрузка…</div>;
  if (!documentId) return <div className="text-sm text-muted-foreground py-12 text-center">Сначала загрузите документ.</div>;

  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-sm font-semibold mb-2 flex items-center gap-2"><AlertTriangle className="h-4 w-4 text-red-500" />Противоречия ({contradictions.length})</h3>
        <div className="space-y-2">
          {contradictions.length === 0 && <p className="text-xs text-muted-foreground italic">Противоречий не найдено.</p>}
          {contradictions.slice(0, 20).map((c, i) => (
            <div key={i} className={`border-l-2 pl-3 py-2 ${c.severity === "high" ? "border-l-red-500" : c.severity === "medium" ? "border-l-amber-500" : "border-l-yellow-500"}`}>
              <div className="flex items-center gap-2 text-xs">
                <Badge variant="outline" className="text-[9px]">{c.contradiction_type}</Badge>
                <span className="text-muted-foreground">severity: {c.severity}</span>
                <span className="text-muted-foreground">·</span>
                <span className="text-muted-foreground">conf: {c.confidence?.toFixed(0)}%</span>
                <span className="text-muted-foreground">·</span>
                <span className="text-muted-foreground">стр. {c.page}</span>
              </div>
              <p className="text-xs mt-1">{c.conflict_reason}</p>
              {c.evidence_texts?.length > 0 && <p className="text-[10px] text-muted-foreground mt-1 italic">"{c.evidence_texts[0].slice(0, 100)}…"</p>}
            </div>
          ))}
        </div>
      </div>

      <div>
        <h3 className="text-sm font-semibold mb-2 flex items-center gap-2"><ShieldCheck className="h-4 w-4 text-amber-500" />Факты на проверке ({entities.length})</h3>
        <div className="space-y-2">
          {entities.length === 0 && <p className="text-xs text-muted-foreground italic">Все факты имеют высокую уверенность.</p>}
          {entities.map((e, i) => (
            <button key={i} onClick={() => onEntityClick(e.entity_id)}
              className="w-full flex items-center gap-2 p-2 border border-border rounded-lg text-xs hover:bg-secondary/30 transition-colors text-left">
              <span className="font-medium">{e.raw_text}</span>
              <Badge variant="outline" className="text-[9px]">{e.entity_type}</Badge>
              <span className="text-muted-foreground ml-auto">conf: {(e.confidence * 100).toFixed(0)}%</span>
              <span className="text-muted-foreground">стр. {e.page}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
