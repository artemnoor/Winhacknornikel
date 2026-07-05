"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Send, Loader2, Bot, User, AlertCircle, BarChart3, Network, FileText } from "lucide-react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import "katex/dist/katex.min.css";
import {
  BarChart, Bar, LineChart, Line, PieChart, Pie, Cell,
  XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend
} from "recharts";

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  contextUsed?: boolean;
  sources?: SourceRef[];
  charts?: ChartData[];
}

interface SourceRef {
  slice_id: string;
  page: number;
  text_preview?: string;
  title?: string;
  document_id?: string;
  filename?: string;
}

interface ChartData {
  type: "bar" | "line" | "pie";
  title: string;
  data: Array<Record<string, any>>;
  xKey: string;
  yKey: string;
  color?: string;
}

// === Chart Renderer ===
function ChartRenderer({ chart }: { chart: ChartData }) {
  const colors = ["#3b82f6", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6", "#06b6d4", "#ec4899"];
  const color = chart.color || "#3b82f6";
  return (
    <div className="my-3 border border-border rounded-lg p-3 bg-background">
      <p className="text-xs font-medium mb-2 flex items-center gap-1">
        <BarChart3 className="h-3 w-3" />
        {chart.title}
      </p>
      <ResponsiveContainer width="100%" height={200}>
        {chart.type === "bar" ? (
          <BarChart data={chart.data}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
            <XAxis dataKey={chart.xKey} tick={{ fontSize: 10 }} />
            <YAxis tick={{ fontSize: 10 }} />
            <Tooltip contentStyle={{ fontSize: 11 }} />
            <Bar dataKey={chart.yKey} fill={color} radius={[4, 4, 0, 0]} />
          </BarChart>
        ) : chart.type === "line" ? (
          <LineChart data={chart.data}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
            <XAxis dataKey={chart.xKey} tick={{ fontSize: 10 }} />
            <YAxis tick={{ fontSize: 10 }} />
            <Tooltip contentStyle={{ fontSize: 11 }} />
            <Line type="monotone" dataKey={chart.yKey} stroke={color} strokeWidth={2} dot={{ r: 3 }} />
          </LineChart>
        ) : (
          <PieChart>
            <Pie data={chart.data} dataKey={chart.yKey} nameKey={chart.xKey} cx="50%" cy="50%" outerRadius={70} label={{ fontSize: 9 }}>
              {chart.data.map((_, i) => (
                <Cell key={i} fill={colors[i % colors.length]} />
              ))}
            </Pie>
            <Tooltip contentStyle={{ fontSize: 11 }} />
            <Legend wrapperStyle={{ fontSize: 10 }} />
          </PieChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}

// === Source reference chip ===
function SourceChip({ sliceId, page, onClick }: {
  sliceId: string;
  page: number;
  onClick: (sliceId: string, page: number) => void;
}) {
  return (
    <button
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        onClick(sliceId, page);
      }}
      className="source-ref-chip"
      title={`Перейти к источнику · слайс ${sliceId.slice(0, 8)}… · стр. ${page}`}
    >
      <FileText className="h-2.5 w-2.5" />
      стр.{page}
    </button>
  );
}

// === Content segments: markdown / chart / source_ref / node_ref ===
interface ContentSegment {
  type: "markdown" | "chart" | "source_ref" | "node_ref";
  content: string;
  chartData?: ChartData;
  sliceId?: string;
  page?: number;
  nodeId?: string;
  nodeLabel?: string;
}

function preprocessContent(text: string): ContentSegment[] {
  const cleaned = text
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/&lt;br\s*\/?&gt;/gi, "\n")
    .replace(/\| \||\|\s*\|/g, "\n");

  const segments: ContentSegment[] = [];
  // Match patterns in priority order:
  // 1. [[chart:...]]  — explicit chart token
  // 2. [[source:id|label]]  — source reference
  // 3. [[node:id|label]]  — graph node reference
  // 4. ```json ... ``` containing "type":"bar"|"line"|"pie"  — code-block chart
  // 5. {"type":"bar"|...}  — bare JSON chart spec (LLM sometimes forgets [[chart:]] wrapper)
  const pattern = /(\[\[chart:[\s\S]*?\]\]|\[\[source:[^\]]+\]\]|\[\[node:[^\]]+\]\]|```json\s*\{[^`]*?"type"\s*:\s*"(?:bar|line|pie)"[^`]*?\}\s*```|\{"type"\s*:\s*"(?:bar|line|pie)"[^]*?\}(?=\s|$|\n))/g;
  let lastIndex = 0;
  let match;

  while ((match = pattern.exec(cleaned)) !== null) {
    if (match.index > lastIndex) {
      segments.push({ type: "markdown", content: cleaned.slice(lastIndex, match.index) });
    }

    const token = match[0];

    if (token.startsWith("[[chart:")) {
      try {
        const jsonStr = token.slice(8, -2).trim();
        const chartData = JSON.parse(jsonStr) as ChartData;
        segments.push({ type: "chart", content: token, chartData });
      } catch {
        segments.push({ type: "markdown", content: token });
      }
    } else if (token.startsWith("[[source:")) {
      const inner = token.slice(9, -2).trim();
      const [id, label] = inner.split("|");
      const sliceId = (id || "").trim();
      const labelStr = (label || "").trim();
      const pageMatch = labelStr.match(/стр\.?\s*(\d+)/i);
      const page = pageMatch ? parseInt(pageMatch[1], 10) : 0;
      segments.push({
        type: "source_ref",
        content: token,
        sliceId,
        page,
      });
    } else if (token.startsWith("[[node:")) {
      const inner = token.slice(7, -2).trim();
      const [id, label] = inner.split("|");
      segments.push({
        type: "node_ref",
        content: token,
        nodeId: (id || "").trim(),
        nodeLabel: (label || id || "").trim(),
      });
    } else if (token.startsWith("```json")) {
      // Code block containing chart JSON
      try {
        const jsonStr = token.replace(/```json\s*/, "").replace(/\s*```$/, "").trim();
        const chartData = JSON.parse(jsonStr) as ChartData;
        if (chartData.type && chartData.data && Array.isArray(chartData.data)) {
          segments.push({ type: "chart", content: token, chartData });
        } else {
          segments.push({ type: "markdown", content: token });
        }
      } catch {
        segments.push({ type: "markdown", content: token });
      }
    } else if (token.startsWith('{"type"')) {
      // Bare JSON chart spec (LLM forgot [[chart:]] wrapper)
      try {
        const chartData = JSON.parse(token) as ChartData;
        if (chartData.type && chartData.data && Array.isArray(chartData.data)) {
          segments.push({ type: "chart", content: token, chartData });
        } else {
          segments.push({ type: "markdown", content: token });
        }
      } catch {
        segments.push({ type: "markdown", content: token });
      }
    }

    lastIndex = pattern.lastIndex;
  }

  if (lastIndex < cleaned.length) {
    segments.push({ type: "markdown", content: cleaned.slice(lastIndex) });
  }

  return segments;
}

// === Rich Message Renderer ===
function RichMessageContent({
  content,
  onSourceClick,
}: {
  content: string;
  onSourceClick: (sliceId: string, page: number) => void;
}) {
  const segments = useMemo(() => preprocessContent(content), [content]);

  return (
    <div className="text-sm leading-relaxed">
      {segments.map((seg, i) => {
        if (seg.type === "chart" && seg.chartData) {
          return <ChartRenderer key={i} chart={seg.chartData} />;
        }
        if (seg.type === "source_ref" && seg.sliceId) {
          return (
            <SourceChip
              key={i}
              sliceId={seg.sliceId}
              page={seg.page || 1}
              onClick={onSourceClick}
            />
          );
        }
        if (seg.type === "node_ref" && seg.nodeId) {
          return (
            <span
              key={i}
              className="inline-flex items-center gap-0.5 px-1.5 py-0.5 mx-0.5 rounded-sm bg-blue-100 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border border-blue-300 dark:border-blue-800 text-xs font-mono"
            >
              <Network className="h-2.5 w-2.5" />
              {seg.nodeLabel || seg.nodeId}
            </span>
          );
        }
        return (
          <ReactMarkdown
            key={i}
            remarkPlugins={[remarkGfm, remarkMath]}
            rehypePlugins={[rehypeKatex]}
            components={{
              table: ({ children }) => (
                <div className="my-3 overflow-x-auto">
                  <table className="min-w-full border-collapse border border-border text-xs">
                    {children}
                  </table>
                </div>
              ),
              thead: ({ children }) => <thead className="bg-secondary/50">{children}</thead>,
              th: ({ children }) => <th className="border border-border px-2 py-1 text-left font-semibold">{children}</th>,
              td: ({ children }) => <td className="border border-border px-2 py-1">{children}</td>,
              h1: ({ children }) => <h1 className="text-lg font-bold mt-3 mb-2">{children}</h1>,
              h2: ({ children }) => <h2 className="text-base font-bold mt-3 mb-2">{children}</h2>,
              h3: ({ children }) => <h3 className="text-sm font-bold mt-2 mb-1">{children}</h3>,
              ul: ({ children }) => <ul className="list-disc pl-5 my-2 space-y-0.5">{children}</ul>,
              ol: ({ children }) => <ol className="list-decimal pl-5 my-2 space-y-0.5">{children}</ol>,
              li: ({ children }) => <li className="text-sm">{children}</li>,
              code: ({ className, children, ...props }) => {
                const isInline = !className;
                if (isInline) {
                  return <code className="px-1 py-0.5 rounded bg-secondary/50 text-xs font-mono" {...props}>{children}</code>;
                }
                return <code className={className} {...props}>{children}</code>;
              },
              pre: ({ children }) => (
                <pre className="my-2 p-2 bg-secondary/50 rounded text-xs font-mono overflow-x-auto">{children}</pre>
              ),
              blockquote: ({ children }) => (
                <blockquote className="my-2 pl-3 border-l-2 border-border italic text-muted-foreground">{children}</blockquote>
              ),
              p: ({ children }) => <p className="my-1.5">{children}</p>,
              strong: ({ children }) => <strong className="font-bold">{children}</strong>,
              em: ({ children }) => <em className="italic">{children}</em>,
              a: ({ href, children }) => (
                <a href={href} target="_blank" rel="noopener noreferrer" className="text-blue-600 dark:text-blue-400 underline">{children}</a>
              ),
              hr: () => <hr className="my-3 border-border" />,
            }}
          >
            {seg.content}
          </ReactMarkdown>
        );
      })}
    </div>
  );
}

interface ChatPageProps {
  documentId: string;
  onOpenSource: (target: { documentId: string; sliceId: string; page: number; highlightText?: string }) => void;
}

export function ChatPage({ documentId, onOpenSource }: ChatPageProps) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  // Persist chat history
  const STORAGE_KEY = `chat-history-${documentId || "global"}`;

  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed)) setMessages(parsed);
      } else {
        setMessages([]);
      }
    } catch {}
  }, [STORAGE_KEY]);

  useEffect(() => {
    try {
      if (messages.length > 0) {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(messages.slice(-50)));
      }
    } catch {}
  }, [messages, STORAGE_KEY]);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, loading]);

  const handleSourceClick = useCallback((sliceId: string, page: number) => {
    // Find the message that contains this source ref to get text_preview + document_id
    let highlightText: string | undefined;
    let sourceDocId = documentId;
    for (const msg of messages) {
      if (msg.sources) {
        const src = msg.sources.find(s => s.slice_id === sliceId);
        if (src) {
          if (src.text_preview) highlightText = src.text_preview;
          if (src.document_id) sourceDocId = src.document_id;
          break;
        }
      }
    }
    if (!sourceDocId) {
      alert("Не удалось определить документ-источник. Выберите документ в боковой панели.");
      return;
    }
    onOpenSource({
      documentId: sourceDocId,
      sliceId,
      page,
      highlightText,
    });
  }, [documentId, messages, onOpenSource]);

  const sendMessage = useCallback(async () => {
    if (!input.trim() || loading) return;

    const userMsg: Message = {
      id: `msg-${Date.now()}`,
      role: "user",
      content: input.trim(),
    };
    setMessages((prev) => [...prev, userMsg]);
    setInput("");
    setLoading(true);
    setError(null);

    try {
      const history = messages.slice(-10).map((m) => ({
        role: m.role,
        content: m.content,
      }));

      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: userMsg.content,
          document_id: documentId || undefined,
          history,
        }),
      });

      const data = await resp.json();
      if (!resp.ok) {
        throw new Error(data.message || data.error || "Request failed");
      }

      const responseText = data.response || "Нет ответа";
      const segments = preprocessContent(responseText);
      const charts = segments.filter(s => s.type === "chart" && s.chartData).map(s => s.chartData!);
      const sourceRefs = segments
        .filter(s => s.type === "source_ref" && s.sliceId)
        .map(s => ({ slice_id: s.sliceId!, page: s.page || 1 }));
      // Merge with sources from API response (which has text_preview + document_id)
      const apiSources: SourceRef[] = (data.sources || []).map((s: any) => ({
        slice_id: s.slice_id,
        page: s.page,
        text_preview: s.text_preview,
        title: s.title,
        document_id: s.document_id || documentId,
        filename: s.filename,
      }));
      // Deduplicate: API sources + ref sources
      const seenIds = new Set(apiSources.map((s: SourceRef) => s.slice_id));
      for (const r of sourceRefs) {
        if (!seenIds.has(r.slice_id)) {
          apiSources.push({ ...r, document_id: documentId });
          seenIds.add(r.slice_id);
        }
      }

      setMessages((prev) => [
        ...prev,
        {
          id: `msg-${Date.now() + 1}`,
          role: "assistant",
          content: responseText,
          contextUsed: data.context_used,
          sources: apiSources,
          charts,
        },
      ]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [input, loading, messages, documentId]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  const suggestions = documentId
    ? [
        "Какие сущности извлечены?",
        "Какие противоречия найдены? Покажи таблицу",
        "Сколько узлов в графе? Покажи график по типам",
        "Какие факты требуют проверки?",
      ]
    : [
        "Что хранится в базе знаний?",
        "Какие документы загружены?",
        "Найди информацию о никеле",
        "Какие процессы описаны?",
      ];

  return (
    <div className="flex flex-col h-full">
      {/* Messages */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto">
        <div className="max-w-3xl mx-auto px-6 py-6 space-y-6">
          {messages.length === 0 && (
            <div className="flex flex-col items-center justify-center py-20 text-center">
              <div className="h-12 w-12 rounded-full bg-foreground/5 flex items-center justify-center mb-4">
                <Bot className="h-6 w-6 text-muted-foreground" />
              </div>
              <p className="text-sm font-medium mb-1">Спросите что-нибудь</p>
              <p className="text-xs text-muted-foreground mb-6 max-w-sm">
                {documentId
                  ? "ИИ отвечает с формулами, таблицами, графиками и ссылками на источники. Кликните по ссылке [стр.N], чтобы открыть фрагмент."
                  : "Режим поиска по ВСЕМ документам. Выберите конкретный документ в боковой панели для точечного анализа."}
              </p>
              <div className="flex flex-wrap gap-2 justify-center">
                {suggestions.map((s) => (
                  <button
                    key={s}
                    onClick={() => setInput(s)}
                    className="text-xs px-3 py-1.5 rounded-lg border border-border hover:bg-secondary transition-colors text-muted-foreground hover:text-foreground"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((msg) => (
            <div key={msg.id} className="flex gap-4">
              <div className={`shrink-0 h-7 w-7 rounded-full flex items-center justify-center ${
                msg.role === "assistant"
                  ? "bg-foreground text-background"
                  : "bg-secondary text-muted-foreground"
              }`}>
                {msg.role === "assistant" ? <Bot className="h-3.5 w-3.5" /> : <User className="h-3.5 w-3.5" />}
              </div>
              <div className="flex-1 min-w-0 pt-0.5">
                {msg.role === "assistant" ? (
                  <RichMessageContent content={msg.content} onSourceClick={handleSourceClick} />
                ) : (
                  <p className="text-sm leading-relaxed whitespace-pre-wrap">{msg.content}</p>
                )}
                {msg.role === "assistant" && msg.contextUsed && (
                  <div className="flex items-center gap-2 mt-2 flex-wrap">
                    <Badge variant="outline" className="text-[9px] h-3.5">RAG</Badge>
                    {msg.sources && msg.sources.length > 0 && (
                      <Badge variant="outline" className="text-[9px] h-3.5 border-blue-300 text-blue-700">
                        <FileText className="h-2 w-2 mr-0.5" />
                        {msg.sources.length} источников
                      </Badge>
                    )}
                    {msg.charts && msg.charts.length > 0 && (
                      <Badge variant="outline" className="text-[9px] h-3.5">
                        <BarChart3 className="h-2 w-2 mr-0.5" />
                        {msg.charts.length} графиков
                      </Badge>
                    )}
                  </div>
                )}
              </div>
            </div>
          ))}

          {loading && (
            <div className="flex gap-4">
              <div className="shrink-0 h-7 w-7 rounded-full bg-foreground text-background flex items-center justify-center">
                <Bot className="h-3.5 w-3.5" />
              </div>
              <div className="flex items-center gap-2 pt-0.5">
                <div className="flex gap-1">
                  <div className="h-1.5 w-1.5 rounded-full bg-muted-foreground/40 animate-bounce" style={{ animationDelay: "0ms" }} />
                  <div className="h-1.5 w-1.5 rounded-full bg-muted-foreground/40 animate-bounce" style={{ animationDelay: "150ms" }} />
                  <div className="h-1.5 w-1.5 rounded-full bg-muted-foreground/40 animate-bounce" style={{ animationDelay: "300ms" }} />
                </div>
              </div>
            </div>
          )}

          {error && (
            <div className="flex items-start gap-2 text-sm text-destructive p-3 border border-destructive/20 rounded-lg bg-destructive/5">
              <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}
        </div>
      </div>

      {/* Input */}
      <div className="border-t border-border bg-background shrink-0">
        <div className="max-w-3xl mx-auto px-6 py-4">
          <div className="relative">
            <Input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={documentId ? "Спросите о документе…" : "Спросите по всем документам…"}
              disabled={loading}
              className="h-11 pr-10 rounded-xl border-border bg-secondary/50 text-sm"
            />
            <button
              onClick={sendMessage}
              disabled={loading || !input.trim()}
              className="absolute right-2 top-1/2 -translate-y-1/2 h-7 w-7 flex items-center justify-center rounded-lg bg-foreground text-background disabled:opacity-30 transition-opacity"
            >
              {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
            </button>
          </div>
          <p className="text-[10px] text-muted-foreground text-center mt-2">
            Markdown · KaTeX формулы · графики · ссылки на источники
          </p>
        </div>
      </div>
    </div>
  );
}
