"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { pingHealth } from "@/lib/api";
import { fetchDocuments, DocumentListItem } from "@/lib/documents";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Home as HomeIcon,
  Upload,
  MessageSquare,
  AlertTriangle,
  BookOpen,
  FolderOpen,
  RefreshCw,
  Power,
  FileText,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import { HomePage } from "@/components/app/home-page";
import { UploadPage } from "@/components/app/upload-page";
import { ChatPage } from "@/components/app/chat-page";
import { FactsPage } from "@/components/app/facts-page";
import { DictionaryPanel } from "@/components/pipeline/dictionary-panel";
import { SourcesManager } from "@/components/pipeline/sources-manager";
import { SourceViewerModal } from "@/components/app/source-viewer-modal";
import { SlicerSlice } from "@/lib/api";

type Section = "home" | "upload" | "chat" | "facts" | "dictionary" | "sources";

interface SourceTarget {
  documentId: string;
  sliceId: string;
  page: number;
  highlightText?: string;
}

const NAV: Array<{ id: Section; label: string; icon: React.ReactNode }> = [
  { id: "home", label: "Главная", icon: <HomeIcon className="h-4 w-4" /> },
  { id: "upload", label: "Загрузка", icon: <Upload className="h-4 w-4" /> },
  { id: "chat", label: "Чат с ИИ", icon: <MessageSquare className="h-4 w-4" /> },
  { id: "facts", label: "Факты и противоречия", icon: <AlertTriangle className="h-4 w-4" /> },
  { id: "dictionary", label: "Словарь", icon: <BookOpen className="h-4 w-4" /> },
  { id: "sources", label: "Источники", icon: <FolderOpen className="h-4 w-4" /> },
];

export default function Home() {
  const [backendOk, setBackendOk] = useState<boolean | null>(null);
  const [restarting, setRestarting] = useState(false);
  const [documents, setDocuments] = useState<DocumentListItem[]>([]);
  const [activeDocId, setActiveDocId] = useState<string>("");
  const [section, setSection] = useState<Section>("home");
  const [collapsed, setCollapsed] = useState(false);
  const [sourceTarget, setSourceTarget] = useState<SourceTarget | null>(null);
  const mountedRef = useRef(true);

  const refresh = useCallback(async () => {
    const r = await pingHealth();
    if (!mountedRef.current) return;
    setBackendOk(r.ok);
    if (r.ok) {
      const docs = await fetchDocuments();
      if (mountedRef.current) {
        setDocuments(docs);
        // Auto-select first document if none selected
        if (!activeDocId && docs.length > 0) {
          setActiveDocId(docs[0].document_id);
        }
      }
    }
  }, [activeDocId]);

  const restartBackend = useCallback(async () => {
    setRestarting(true);
    try {
      await fetch("/api/restart-backend", { method: "POST" });
      setTimeout(refresh, 500);
    } catch {
    } finally {
      setRestarting(false);
    }
  }, [refresh]);

  useEffect(() => {
    mountedRef.current = true;
    const t = setTimeout(refresh, 0);
    const id = setInterval(refresh, 15000);
    return () => {
      mountedRef.current = false;
      clearTimeout(t);
      clearInterval(id);
    };
  }, [refresh]);

  const autoRestarted = useRef(false);
  useEffect(() => {
    if (backendOk === false && !autoRestarted.current && !restarting) {
      autoRestarted.current = true;
      restartBackend();
    }
  }, [backendOk, restarting, restartBackend]);

  // Open source viewer from anywhere (chat / facts)
  const openSource = useCallback((target: SourceTarget) => {
    setSourceTarget(target);
  }, []);

  const activeDoc = documents.find(d => d.document_id === activeDocId);

  return (
    <div className="h-screen flex bg-background overflow-hidden">
      {/* === Left Sidebar === */}
      <aside
        className={`${
          collapsed ? "w-16" : "w-64"
        } shrink-0 border-r border-border bg-secondary/20 flex flex-col transition-all duration-200`}
      >
        {/* Logo / Title */}
        <div className="h-14 flex items-center gap-2 px-4 border-b border-border shrink-0">
          <div className="h-7 w-7 rounded-lg bg-foreground text-background flex items-center justify-center text-xs font-bold shrink-0">
            НК
          </div>
          {!collapsed && (
            <div className="flex-1 min-w-0">
              <p className="text-sm font-semibold truncate">Научный клубок</p>
              <p className="text-[10px] text-muted-foreground">аналитик документов</p>
            </div>
          )}
        </div>

        {/* Document selector */}
        {!collapsed && (
          <div className="p-3 border-b border-border">
            <label className="text-[10px] text-muted-foreground uppercase tracking-wider mb-1 block">
              Активный документ
            </label>
            <select
              value={activeDocId}
              onChange={(e) => setActiveDocId(e.target.value)}
              className="w-full h-8 text-xs px-2 rounded-md border border-border bg-background truncate"
            >
              <option value="">📚 Все документы</option>
              {documents.map(d => (
                <option key={d.document_id} value={d.document_id}>
                  {d.filename}
                </option>
              ))}
            </select>
            {activeDoc ? (
              <p className="text-[9px] text-muted-foreground mt-1">
                {(activeDoc.size_bytes / 1024).toFixed(0)} KB · {activeDoc.status || "обработан"}
              </p>
            ) : (
              <p className="text-[9px] text-muted-foreground mt-1">
                📚 Поиск по всем {documents.length} документам
              </p>
            )}
          </div>
        )}

        {/* Navigation */}
        <nav className="flex-1 overflow-y-auto p-2 space-y-0.5">
          {NAV.map(item => {
            const active = section === item.id;
            return (
              <button
                key={item.id}
                onClick={() => setSection(item.id)}
                className={`w-full flex items-center gap-3 px-3 py-2 rounded-md text-sm transition-colors ${
                  active
                    ? "bg-foreground text-background font-medium"
                    : "text-muted-foreground hover:bg-secondary hover:text-foreground"
                } ${collapsed ? "justify-center" : ""}`}
                title={collapsed ? item.label : undefined}
              >
                <span className="shrink-0">{item.icon}</span>
                {!collapsed && <span className="truncate">{item.label}</span>}
              </button>
            );
          })}
        </nav>

        {/* Footer: status + actions */}
        <div className="p-2 border-t border-border space-y-1">
          <div className={`flex items-center gap-2 ${collapsed ? "justify-center" : "px-2"}`}>
            <div className={`h-2 w-2 rounded-full shrink-0 ${
              backendOk === true ? "bg-emerald-500" :
              backendOk === false ? "bg-red-500" : "bg-muted-foreground animate-pulse"
            }`} />
            {!collapsed && (
              <span className="text-[10px] text-muted-foreground">
                {backendOk === true ? "backend online" : backendOk === false ? "offline" : "..."}
              </span>
            )}
          </div>
          <div className={`flex items-center gap-1 ${collapsed ? "justify-center" : ""}`}>
            <Button
              variant="ghost"
              size="sm"
              className="h-7 w-7 p-0"
              onClick={restartBackend}
              disabled={restarting}
              title="Перезапустить backend"
            >
              {restarting ? <RefreshCw className="h-3 w-3 animate-spin" /> : <Power className="h-3 w-3" />}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="h-7 w-7 p-0"
              onClick={refresh}
              title="Обновить"
            >
              <RefreshCw className="h-3 w-3" />
            </Button>
            {!collapsed && (
              <Button
                variant="ghost"
                size="sm"
                className="h-7 w-7 p-0 ml-auto"
                onClick={() => setCollapsed(true)}
                title="Свернуть"
              >
                <ChevronLeft className="h-3 w-3" />
              </Button>
            )}
            {collapsed && (
              <Button
                variant="ghost"
                size="sm"
                className="h-7 w-7 p-0"
                onClick={() => setCollapsed(false)}
                title="Развернуть"
              >
                <ChevronRight className="h-3 w-3" />
              </Button>
            )}
          </div>
        </div>
      </aside>

      {/* === Main Content === */}
      <main className="flex-1 overflow-hidden flex flex-col">
        {/* Top bar (minimal) */}
        <header className="h-14 border-b border-border flex items-center justify-between px-6 shrink-0">
          <div className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-muted-foreground" />
            <h1 className="text-sm font-semibold">
              {NAV.find(n => n.id === section)?.label}
            </h1>
          </div>
          {activeDoc ? (
            <Badge variant="outline" className="text-[10px] max-w-md truncate">
              <FileText className="h-2.5 w-2.5 mr-1 shrink-0" />
              <span className="truncate">{activeDoc.filename}</span>
            </Badge>
          ) : (
            <Badge variant="outline" className="text-[10px] border-blue-300 text-blue-700">
              📚 Все документы ({documents.length})
            </Badge>
          )}
        </header>

        {/* Section content */}
        <div className="flex-1 overflow-hidden">
          {section === "home" && (
            <HomePage
              documents={documents}
              activeDocId={activeDocId}
              onSelectDoc={(id) => { setActiveDocId(id); setSection("chat"); }}
              onNavigate={setSection}
            />
          )}
          {section === "upload" && (
            <UploadPage
              onUploaded={(docId) => {
                setActiveDocId(docId);
                refresh();
                setSection("chat");
              }}
            />
          )}
          {section === "chat" && (
            <ChatPage
              documentId={activeDocId}
              onOpenSource={openSource}
            />
          )}
          {section === "facts" && (
            <FactsPage
              documentId={activeDocId}
              onOpenSource={openSource}
            />
          )}
          {section === "dictionary" && <DictionaryPanel />}
          {section === "sources" && (
            <SourcesManager onDocumentsChanged={refresh} />
          )}
        </div>
      </main>

      {/* Source Viewer Modal (global) */}
      {sourceTarget && (
        <SourceViewerModal
          documentId={sourceTarget.documentId}
          sliceId={sourceTarget.sliceId}
          page={sourceTarget.page}
          highlightText={sourceTarget.highlightText}
          onClose={() => setSourceTarget(null)}
        />
      )}
    </div>
  );
}
