"use client";

import { useCallback, useRef, useState } from "react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Upload, FileText, Loader2, Layers, CheckCircle2, AlertCircle } from "lucide-react";
import { uploadDocument, parseDocument, sliceDocument } from "@/lib/api";

interface Props {
  onUploaded: (docId: string) => void;
}

export function UploadPage({ onUploaded }: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState("");
  const [stage, setStage] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleUploadAndProcess = useCallback(async () => {
    if (!file) return;
    setUploading(true);
    setError(null);
    setProgress("Загрузка файла…");
    setStage("upload");

    try {
      const docResp = await uploadDocument(file);
      const docId = (docResp.data as any)?.document_id;
      if (!docId) throw new Error("Не удалось получить document_id");

      setProgress("Парсинг документа…");
      setStage("parse");
      await parseDocument(docId);

      setProgress("Нарезка на слайсы…");
      setStage("slice");
      await sliceDocument(docId);

      setProgress("Готово! Переключаемся в чат…");
      setStage("done");
      // Small delay so user sees "done" state
      setTimeout(() => {
        onUploaded(docId);
      }, 800);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setStage("error");
    } finally {
      setUploading(false);
    }
  }, [file, onUploaded]);

  const stages = [
    { id: "upload", label: "Загрузка", icon: <Upload className="h-3 w-3" /> },
    { id: "parse", label: "Парсинг", icon: <FileText className="h-3 w-3" /> },
    { id: "slice", label: "Слайсы", icon: <Layers className="h-3 w-3" /> },
    { id: "done", label: "Готово", icon: <CheckCircle2 className="h-3 w-3" /> },
  ];

  const currentStageIdx = stages.findIndex(s => s.id === stage);

  return (
    <div className="h-full overflow-y-auto">
      <div className="max-w-2xl mx-auto px-6 py-8">
        <Card className="p-6 space-y-4">
          <div>
            <h2 className="text-sm font-semibold mb-1">Загрузка документа</h2>
            <p className="text-xs text-muted-foreground">
              Файл автоматически пройдёт парсинг и нарезку на слайсы. После этого
              можно сразу начать чат с ИИ — извлечение сущностей и связей пойдёт в фоне.
            </p>
          </div>

          {/* Drop zone */}
          <div
            className="border-2 border-dashed border-border rounded-xl p-10 text-center cursor-pointer hover:bg-secondary/30 transition-colors"
            onClick={() => !uploading && fileInputRef.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              if (uploading) return;
              const f = e.dataTransfer.files?.[0];
              if (f) setFile(f);
            }}
          >
            {file ? (
              <div>
                <FileText className="h-10 w-10 mx-auto mb-2 text-muted-foreground" />
                <p className="text-sm font-medium">{file.name}</p>
                <p className="text-xs text-muted-foreground mt-1">{(file.size / 1024).toFixed(0)} KB</p>
              </div>
            ) : (
              <div className="text-muted-foreground">
                <Upload className="h-10 w-10 mx-auto mb-2 opacity-40" />
                <p className="text-sm">Перетащите файл или нажмите для выбора</p>
                <p className="text-xs mt-1 opacity-60">PDF · DOCX · TXT · XLSX</p>
              </div>
            )}
            <input
              ref={fileInputRef}
              type="file"
              className="hidden"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              accept=".pdf,.docx,.doc,.txt,.xlsx,.xls"
            />
          </div>

          {/* Progress */}
          {uploading && (
            <div className="space-y-3">
              <div className="flex items-center gap-2 text-sm">
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>{progress}</span>
              </div>
              {/* Stage tracker */}
              <div className="flex items-center gap-2">
                {stages.map((s, i) => {
                  const done = currentStageIdx > i;
                  const active = currentStageIdx === i;
                  return (
                    <div key={s.id} className="flex items-center gap-2 flex-1">
                      <div
                        className={`h-6 w-6 rounded-full flex items-center justify-center text-[10px] shrink-0 ${
                          done
                            ? "bg-emerald-500 text-white"
                            : active
                            ? "bg-foreground text-background"
                            : "bg-secondary text-muted-foreground"
                        }`}
                      >
                        {done ? <CheckCircle2 className="h-3 w-3" /> : s.icon}
                      </div>
                      <span className={`text-[10px] ${active ? "font-medium" : "text-muted-foreground"}`}>
                        {s.label}
                      </span>
                      {i < stages.length - 1 && (
                        <div className={`flex-1 h-px ${done ? "bg-emerald-400" : "bg-border"}`} />
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Error */}
          {error && (
            <div className="flex items-start gap-2 text-sm text-destructive p-3 border border-destructive/20 rounded-lg bg-destructive/5">
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
              <div className="flex-1">
                <p className="font-medium">Ошибка</p>
                <p className="text-xs mt-1 opacity-80">{error}</p>
              </div>
            </div>
          )}

          {/* Action */}
          <Button
            onClick={handleUploadAndProcess}
            disabled={!file || uploading}
            className="w-full"
            size="lg"
          >
            {uploading ? (
              <>
                <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                Обработка…
              </>
            ) : (
              <>
                <Upload className="h-4 w-4 mr-2" />
                Загрузить и обработать
              </>
            )}
          </Button>

          {/* Hint */}
          {!uploading && !file && (
            <p className="text-[10px] text-muted-foreground text-center">
              После загрузки вы попадёте в чат с ИИ. Текст документа будет виден сразу,
              а сущности подсветятся по мере готовности.
            </p>
          )}
        </Card>
      </div>
    </div>
  );
}
