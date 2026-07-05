"use client";

import { DocumentListItem } from "@/lib/documents";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import {
  Database, GitBranch, AlertTriangle, Network, ShieldCheck,
  FileText, Upload, MessageSquare, Layers, FileSearch, ArrowRight,
} from "lucide-react";
import { fetchUnifiedGraph } from "@/lib/documents";
import { useEffect, useState } from "react";

interface Props {
  documents: DocumentListItem[];
  activeDocId: string;
  onSelectDoc: (id: string) => void;
  onNavigate: (section: "home" | "upload" | "chat" | "facts" | "dictionary" | "sources") => void;
}

export function HomePage({ documents, activeDocId, onSelectDoc, onNavigate }: Props) {
  const [stats, setStats] = useState({ docs: 0, entities: 0, relations: 0 });

  useEffect(() => {
    fetchUnifiedGraph().then(ug => {
      if (ug) {
        setStats({
          docs: ug.documents_merged || documents.length,
          entities: ug.total_nodes || 0,
          relations: ug.total_edges || 0,
        });
      } else {
        setStats({ docs: documents.length, entities: 0, relations: 0 });
      }
    });
  }, [documents]);

  const actions = [
    { icon: <Upload className="h-4 w-4" />, label: "Загрузить новый документ", section: "upload" as const, desc: "PDF, DOCX, TXT — авто-обработка" },
    { icon: <MessageSquare className="h-4 w-4" />, label: "Спросить ИИ о документе", section: "chat" as const, desc: "RAG с цитированием источников" },
    { icon: <AlertTriangle className="h-4 w-4" />, label: "Проверить противоречия", section: "facts" as const, desc: "Конфликты в фактах" },
    { icon: <Layers className="h-4 w-4" />, label: "Источники", section: "sources" as const, desc: "Управление документами" },
  ];

  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-5xl mx-auto px-6 py-8 space-y-6">
        {/* Stats */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <StatCard icon={<FileText className="h-4 w-4" />} label="Документов" value={stats.docs} color="text-blue-600" />
          <StatCard icon={<Database className="h-4 w-4" />} label="Сущностей" value={stats.entities} color="text-amber-600" />
          <StatCard icon={<GitBranch className="h-4 w-4" />} label="Связей" value={stats.relations} color="text-emerald-600" />
          <StatCard icon={<ShieldCheck className="h-4 w-4" />} label="Готово к работе" value={documents.length > 0 ? "✓" : "—"} color="text-violet-600" />
        </div>

        {/* Quick actions */}
        <Card className="p-5">
          <h3 className="text-sm font-semibold mb-3">Быстрые действия</h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
            {actions.map((a, i) => (
              <button
                key={i}
                onClick={() => onNavigate(a.section)}
                className="flex items-center gap-3 p-3 border border-border rounded-lg hover:bg-secondary/30 transition-colors text-left group"
              >
                <span className="text-muted-foreground group-hover:text-foreground">{a.icon}</span>
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-medium">{a.label}</p>
                  <p className="text-[10px] text-muted-foreground">{a.desc}</p>
                </div>
                <ArrowRight className="h-3 w-3 text-muted-foreground opacity-0 group-hover:opacity-100 transition-opacity" />
              </button>
            ))}
          </div>
        </Card>

        {/* Recent documents */}
        <Card className="p-5">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-sm font-semibold">Последние документы</h3>
            <button
              onClick={() => onNavigate("sources")}
              className="text-[10px] text-muted-foreground hover:text-foreground"
            >
              все →
            </button>
          </div>
          <div className="space-y-2">
            {documents.slice(0, 8).map(doc => (
              <button
                key={doc.document_id}
                onClick={() => onSelectDoc(doc.document_id)}
                className={`w-full flex items-center gap-3 p-3 border rounded-lg transition-colors text-left ${
                  activeDocId === doc.document_id
                    ? "border-foreground bg-secondary/40"
                    : "border-border hover:bg-secondary/30"
                }`}
              >
                <FileText className="h-4 w-4 text-muted-foreground shrink-0" />
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-medium truncate">{doc.filename}</p>
                  <div className="flex items-center gap-2 mt-0.5">
                    <span className="text-[10px] text-muted-foreground">{(doc.size_bytes / 1024).toFixed(0)} KB</span>
                    {doc.status && (
                      <>
                        <span className="text-[10px] text-muted-foreground">·</span>
                        <Badge variant="outline" className="text-[9px] h-3.5 px-1 py-0">{doc.status}</Badge>
                      </>
                    )}
                  </div>
                </div>
                {activeDocId === doc.document_id && (
                  <Badge variant="outline" className="text-[9px]">активен</Badge>
                )}
              </button>
            ))}
            {documents.length === 0 && (
              <div className="text-center py-8">
                <p className="text-sm text-muted-foreground italic mb-3">Нет загруженных документов</p>
                <button
                  onClick={() => onNavigate("upload")}
                  className="text-xs px-4 py-2 rounded-lg bg-foreground text-background hover:opacity-90"
                >
                  Загрузить первый документ
                </button>
              </div>
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}

function StatCard({ icon, label, value, color }: { icon: React.ReactNode; label: string; value: number | string; color: string }) {
  return (
    <Card className="p-3 text-center">
      <div className={`flex justify-center mb-1 ${color}`}>{icon}</div>
      <p className="text-xl font-bold tabular-nums">{value}</p>
      <p className="text-[10px] text-muted-foreground">{label}</p>
    </Card>
  );
}
