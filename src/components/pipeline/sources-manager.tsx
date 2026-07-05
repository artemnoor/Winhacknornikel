"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import { fetchDocuments, deleteDocument, DocumentListItem } from "@/lib/documents";
import { Trash2, AlertTriangle, Loader2, RefreshCw, FileText, FolderOpen } from "lucide-react";

export function SourcesManager({ onDocumentsChanged }: { onDocumentsChanged?: () => void }) {
  const [documents, setDocuments] = useState<DocumentListItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [deleteTarget, setDeleteTarget] = useState<DocumentListItem | null>(null);
  const [deleting, setDeleting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    const docs = await fetchDocuments();
    setDocuments(docs);
    setLoading(false);
  }, []);

  useEffect(() => { load(); }, [load]);

  const handleDelete = useCallback(async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    const result = await deleteDocument(deleteTarget.document_id);
    setDeleting(false);
    if (result.ok) {
      setDeleteTarget(null);
      await load();
      onDocumentsChanged?.();
    }
  }, [deleteTarget, load, onDocumentsChanged]);

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <FolderOpen className="h-4 w-4 text-muted-foreground" />
          <h2 className="text-sm font-semibold">Источники ({documents.length})</h2>
        </div>
        <Button variant="ghost" size="sm" className="h-7 text-xs" onClick={load} disabled={loading}>
          {loading ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
        </Button>
      </div>

      {/* Document list */}
      {loading ? (
        <div className="flex items-center gap-2 text-sm text-muted-foreground py-8 justify-center">
          <Loader2 className="h-4 w-4 animate-spin" /> Загрузка…
        </div>
      ) : documents.length === 0 ? (
        <div className="text-sm text-muted-foreground py-8 text-center border border-dashed border-border rounded-lg">
          Нет загруженных документов.
          <br />
          <span className="text-xs">Загрузите файл в табе Pipeline.</span>
        </div>
      ) : (
        <div className="space-y-2">
          {documents.map((doc) => (
            <div
              key={doc.document_id}
              className="flex items-center gap-3 p-3 border border-border rounded-lg bg-background hover:bg-secondary/30 transition-colors group"
            >
              <div className="h-8 w-8 rounded-lg bg-secondary flex items-center justify-center shrink-0">
                <FileText className="h-4 w-4 text-muted-foreground" />
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium truncate">{doc.filename}</p>
                <div className="flex items-center gap-2 mt-0.5">
                  <span className="text-[10px] text-muted-foreground font-mono">
                    {doc.document_id.slice(0, 12)}…
                  </span>
                  <span className="text-[10px] text-muted-foreground">·</span>
                  <span className="text-[10px] text-muted-foreground">
                    {(doc.size_bytes / 1024).toFixed(0)} KB
                  </span>
                  {doc.status && (
                    <>
                      <span className="text-[10px] text-muted-foreground">·</span>
                      <Badge variant="outline" className="text-[9px] h-3.5 px-1 py-0">
                        {doc.status}
                      </Badge>
                    </>
                  )}
                </div>
              </div>
              <Button
                variant="ghost"
                size="sm"
                className="h-8 w-8 p-0 text-muted-foreground hover:text-red-600 hover:bg-red-50 dark:hover:bg-red-950/30 opacity-0 group-hover:opacity-100 transition-opacity"
                onClick={() => setDeleteTarget(doc)}
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </div>
          ))}
        </div>
      )}

      {/* Delete confirmation dialog */}
      <Dialog open={!!deleteTarget} onOpenChange={(open) => !open && setDeleteTarget(null)}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base">
              <AlertTriangle className="h-4 w-4 text-red-500" />
              Удалить источник?
            </DialogTitle>
            <DialogDescription className="text-sm">
              Документ <strong>{deleteTarget?.filename}</strong> и все связанные данные
              (entities, relations, graph, contradictions, slices) будут безвозвратно удалены.
            </DialogDescription>
          </DialogHeader>
          <div className="bg-red-50 dark:bg-red-950/30 border border-red-200 dark:border-red-900 rounded-lg p-3 text-xs text-red-700 dark:text-red-400">
            Будут удалены:
            <ul className="mt-1 space-y-0.5 list-disc list-inside">
              <li>Документ и метаданные</li>
              <li>Parsed pages, blocks, tables</li>
              <li>Slices, entities, relations</li>
              <li>Confidence, validation, contradictions</li>
              <li>Graph data, expert reviews</li>
            </ul>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setDeleteTarget(null)} disabled={deleting}>
              Отмена
            </Button>
            <Button variant="destructive" size="sm" onClick={handleDelete} disabled={deleting}>
              {deleting ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin mr-1" />
                  Удаление…
                </>
              ) : (
                <>
                  <Trash2 className="h-3.5 w-3.5 mr-1" />
                  Удалить
                </>
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
