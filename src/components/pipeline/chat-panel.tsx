"use client";

import { useState, useRef, useEffect, useCallback, useMemo } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Send, Loader2, Bot, User, AlertCircle, BarChart3, Sigma, Network, LineChart as LineChartIcon, PieChart as PieChartIcon, MousePointerClick } from "lucide-react";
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
  affectedNodes?: string[];
  charts?: ChartData[];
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

// === Node reference renderer ===

function NodeReference({ nodeId, label, onClick }: { nodeId: string; label: string; onClick?: (id: string) => void }) {
  return (
    <button
      onClick={(e) => {
        e.preventDefault();
        onClick?.(nodeId);
      }}
      className="inline-flex items-center gap-0.5 px-1.5 py-0.5 mx-0.5 rounded-sm bg-blue-100 dark:bg-blue-950/60 text-blue-700 dark:text-blue-300 border border-blue-300 dark:border-blue-800 text-xs font-mono hover:bg-blue-200 dark:hover:bg-blue-900 cursor-pointer transition-colors"
    >
      <Network className="h-2.5 w-2.5" />
      {label}
    </button>
  );
}

// === Pre-process content: extract [[chart:...]] and [[node:...]] tokens ===

interface ContentSegment {
  type: "markdown" | "chart" | "node_ref";
  content: string;
  chartData?: ChartData;
  nodeId?: string;
  nodeLabel?: string;
}

function preprocessContent(text: string): ContentSegment[] {
  // Clean up LLM output: replace literal <br> tags with newlines
  const cleaned = text
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/&lt;br\s*\/?&gt;/gi, "\n")
    .replace(/\| \||\|\s*\|/g, "\n"); // Fix broken table separators

  const segments: ContentSegment[] = [];
  const pattern = /(\[\[chart:[\s\S]*?\]\]|\[\[node:[^\]]+\]\])/g;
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
    } else if (token.startsWith("[[node:")) {
      const inner = token.slice(7, -2).trim();
      const [id, label] = inner.split("|");
      segments.push({
        type: "node_ref",
        content: token,
        nodeId: id?.trim(),
        nodeLabel: (label || id)?.trim(),
      });
    }

    lastIndex = pattern.lastIndex;
  }

  if (lastIndex < cleaned.length) {
    segments.push({ type: "markdown", content: cleaned.slice(lastIndex) });
  }

  return segments;
}

// === Rich Message Renderer ===

function RichMessageContent({ content, onNodeClick }: { content: string; onNodeClick?: (nodeId: string) => void }) {
  const segments = useMemo(() => preprocessContent(content), [content]);

  return (
    <div className="text-sm leading-relaxed">
      {segments.map((seg, i) => {
        if (seg.type === "chart" && seg.chartData) {
          return <ChartRenderer key={i} chart={seg.chartData} />;
        }
        if (seg.type === "node_ref" && seg.nodeId) {
          return (
            <NodeReference
              key={i}
              nodeId={seg.nodeId}
              label={seg.nodeLabel || seg.nodeId}
              onClick={onNodeClick}
            />
          );
        }
        // Markdown segment — render with full GFM (tables, strikethrough, etc.)
        return (
          <ReactMarkdown
            key={i}
            remarkPlugins={[remarkGfm, remarkMath]}
            rehypePlugins={[rehypeKatex]}
            components={{
              // Style table
              table: ({ children }) => (
                <div className="my-3 overflow-x-auto">
                  <table className="min-w-full border-collapse border border-border text-xs">
                    {children}
                  </table>
                </div>
              ),
              thead: ({ children }) => (
                <thead className="bg-secondary/50">{children}</thead>
              ),
              th: ({ children }) => (
                <th className="border border-border px-2 py-1 text-left font-semibold">{children}</th>
              ),
              td: ({ children }) => (
                <td className="border border-border px-2 py-1">{children}</td>
              ),
              // Style headings
              h1: ({ children }) => <h1 className="text-lg font-bold mt-3 mb-2">{children}</h1>,
              h2: ({ children }) => <h2 className="text-base font-bold mt-3 mb-2">{children}</h2>,
              h3: ({ children }) => <h3 className="text-sm font-bold mt-2 mb-1">{children}</h3>,
              // Style lists
              ul: ({ children }) => <ul className="list-disc pl-5 my-2 space-y-0.5">{children}</ul>,
              ol: ({ children }) => <ol className="list-decimal pl-5 my-2 space-y-0.5">{children}</ol>,
              li: ({ children }) => <li className="text-sm">{children}</li>,
              // Style code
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
              // Style blockquote
              blockquote: ({ children }) => (
                <blockquote className="my-2 pl-3 border-l-2 border-border italic text-muted-foreground">{children}</blockquote>
              ),
              // Style paragraphs
              p: ({ children }) => <p className="my-1.5">{children}</p>,
              // Style strong/em
              strong: ({ children }) => <strong className="font-bold">{children}</strong>,
              em: ({ children }) => <em className="italic">{children}</em>,
              // Style links
              a: ({ href, children }) => (
                <a href={href} target="_blank" rel="noopener noreferrer" className="text-blue-600 dark:text-blue-400 underline">{children}</a>
              ),
              // Style horizontal rule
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

// === Chart Suggestion Component ===

function ChartSuggestion({ response, onChartSelect }: { response: string; onChartSelect: (chartData: ChartData) => void }) {
  const [expanded, setExpanded] = useState(false);

  // Detect if the response contains numeric data that could be charted
  const hasNumericData = useMemo(() => {
    // Look for patterns like "Mn: 27.96%", "1,30-1,39%", numbers in tables
    const hasPercentages = /\d+[.,]?\d*\s*%/.test(response);
    const hasRanges = /\d+[.,]?\d*\s*[-–—]\s*\d+[.,]?\d*/.test(response);
    const hasTable = /\|.*\d.*\|/.test(response);
    return hasPercentages || hasRanges || hasTable;
  }, [response]);

  if (!hasNumericData) return null;

  // Extract data points from the response
  const extractChartData = (chartType: "bar" | "line" | "pie"): ChartData | null => {
    // Find number+label pairs in the response
    const patterns = [
      /(\w[\w\s-]{1,20})\s*[=:]\s*(\d+[.,]?\d*)\s*[-–—]\s*(\d+[.,]?\d*)\s*(%|г\/т|млн|млрд|м)?/g,
      /(\w[\w\s-]{1,20})\s*[=:]\s*(\d+[.,]?\d*)\s*(%|г\/т|млн|млрд|м)?/g,
      /\|\s*(\w[\w\s-]{1,20})\s*\|\s*(\d+[.,]?\d*)\s*(?:[-–—]\s*(\d+[.,]?\d*))?\s*(%|г\/т)?\s*\|/g,
    ];

    const dataPoints: { label: string; value: number; valueMax?: number }[] = [];
    for (const pattern of patterns) {
      let match;
      while ((match = pattern.exec(response)) !== null) {
        const label = match[1].trim();
        const val = parseFloat(match[2].replace(",", "."));
        const valMax = match[3] ? parseFloat(match[3].replace(",", ".")) : undefined;
        if (label && !isNaN(val) && val > 0) {
          dataPoints.push({ label, value: val, valueMax: valMax });
        }
      }
      if (dataPoints.length >= 2) break;
    }

    if (dataPoints.length < 2) return null;

    // Use average of range if available
    const data = dataPoints.map(d => ({
      name: d.label,
      value: d.valueMax ? (d.value + d.valueMax) / 2 : d.value,
    }));

    return {
      type: chartType,
      title: `График: ${dataPoints.length} показателей`,
      data,
      xKey: "name",
      yKey: "value",
      color: chartType === "bar" ? "#3b82f6" : chartType === "line" ? "#10b981" : "#f59e0b",
    };
  };

  return (
    <div className="mt-2">
      {!expanded ? (
        <button
          onClick={() => setExpanded(true)}
          className="text-xs flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-border hover:bg-secondary transition-colors text-muted-foreground hover:text-foreground"
        >
          <BarChart3 className="h-3 w-3" />
          Построить график?
        </button>
      ) : (
        <div className="flex items-center gap-2 p-2 border border-border rounded-lg bg-secondary/30">
          <span className="text-xs text-muted-foreground mr-1">Тип графика:</span>
          <button
            onClick={() => {
              const cd = extractChartData("bar");
              if (cd) { onChartSelect(cd); setExpanded(false); }
            }}
            className="text-xs flex items-center gap-1 px-2 py-1 rounded border border-border hover:bg-primary hover:text-primary-foreground transition-colors"
          >
            <BarChart3 className="h-3 w-3" /> Столбцы
          </button>
          <button
            onClick={() => {
              const cd = extractChartData("line");
              if (cd) { onChartSelect(cd); setExpanded(false); }
            }}
            className="text-xs flex items-center gap-1 px-2 py-1 rounded border border-border hover:bg-primary hover:text-primary-foreground transition-colors"
          >
            <LineChartIcon className="h-3 w-3" /> Линии
          </button>
          <button
            onClick={() => {
              const cd = extractChartData("pie");
              if (cd) { onChartSelect(cd); setExpanded(false); }
            }}
            className="text-xs flex items-center gap-1 px-2 py-1 rounded border border-border hover:bg-primary hover:text-primary-foreground transition-colors"
          >
            <PieChartIcon className="h-3 w-3" /> Круг
          </button>
          <button
            onClick={() => setExpanded(false)}
            className="text-xs px-2 py-1 text-muted-foreground hover:text-foreground"
          >
            ✕
          </button>
        </div>
      )}
    </div>
  );
}

// === Main ChatPanel ===

export function ChatPanel({ documentId, onAffectedNodes }: { documentId: string; onAffectedNodes?: (nodes: Set<string>) => void }) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [affectedNodes, setAffectedNodes] = useState<Set<string>>(new Set());
  const [extraCharts, setExtraCharts] = useState<Record<string, ChartData>>({});
  const scrollRef = useRef<HTMLDivElement>(null);

  // Persist chat history to localStorage
  const STORAGE_KEY = `chat-history-${documentId || "global"}`;

  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed)) setMessages(parsed);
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
      const nodeRefs = segments.filter(s => s.type === "node_ref").map(s => s.nodeId!).filter(Boolean);
      const charts = segments.filter(s => s.type === "chart" && s.chartData).map(s => s.chartData!);

      if (nodeRefs.length > 0) {
        setAffectedNodes(prev => new Set([...prev, ...nodeRefs]));
      }

      setMessages((prev) => [
        ...prev,
        {
          id: `msg-${Date.now() + 1}`,
          role: "assistant",
          content: responseText,
          contextUsed: data.context_used,
          affectedNodes: nodeRefs,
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

  const handleNodeClick = useCallback((nodeId: string) => {
    setAffectedNodes(prev => {
      const next = new Set([...prev, nodeId]);
      onAffectedNodes?.(next);
      return next;
    });
  }, [onAffectedNodes]);

  const suggestions = [
    "Какие сущности извлечены?",
    "Какие противоречия найдены? Покажи таблицу",
    "Сколько узлов в графе? Покажи график по типам",
    "Какие факты требуют проверки? Сошлись на узлы [[node:entity-id|name]]",
  ];

  return (
    <div className="flex flex-col h-[calc(100vh-120px)]">
      {/* Affected nodes indicator */}
      {affectedNodes.size > 0 && (
        <div className="border-b border-amber-200 dark:border-amber-900 bg-amber-50 dark:bg-amber-950/30 px-4 py-2">
          <div className="mx-auto max-w-3xl flex items-center gap-2 text-xs">
            <Network className="h-3 w-3 text-amber-600" />
            <span className="text-amber-700 dark:text-amber-400">
              Затронуто узлов графа: {affectedNodes.size}
            </span>
            <button
              onClick={() => setAffectedNodes(new Set())}
              className="ml-auto text-amber-600 hover:text-amber-800 text-[10px]"
            >
              очистить
            </button>
          </div>
        </div>
      )}

      {/* Messages */}
      <div ref={scrollRef} className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-3xl px-4 py-6 space-y-6">
          {messages.length === 0 && (
            <div className="flex flex-col items-center justify-center py-20 text-center">
              <div className="h-12 w-12 rounded-full bg-foreground/5 flex items-center justify-center mb-4">
                <Bot className="h-6 w-6 text-muted-foreground" />
              </div>
              <p className="text-sm font-medium mb-1">Спросите что-нибудь</p>
              <p className="text-xs text-muted-foreground mb-6 max-w-sm">
                {documentId
                  ? "ИИ отвечает с формулами ($E=mc^2$), таблицами, графиками и ссылками на узлы графа."
                  : "Выберите документ в шапке для RAG-режима."}
              </p>
              {documentId && (
                <div className="flex flex-wrap gap-2 justify-center">
                  {suggestions.map((s) => (
                    <button
                      key={s}
                      onClick={() => setInput(s)}
                      className="text-xs px-3 py-1.5 rounded-lg border border-border hover:bg-secondary transition-colors text-muted-foreground hover:text-foreground"
                    >
                      {s.length > 50 ? s.slice(0, 48) + "…" : s}
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}

          {messages.map((msg) => (
            <div key={msg.id} className="flex gap-4">
              <div className={`shrink-0 h-7 w-7 rounded-full flex items-center justify-center ${
                msg.role === "assistant"
                  ? "bg-foreground text-background"
                  : "bg-secondary text-muted-foreground"
              }`}>
                {msg.role === "assistant" ? (
                  <Bot className="h-3.5 w-3.5" />
                ) : (
                  <User className="h-3.5 w-3.5" />
                )}
              </div>
              <div className="flex-1 min-w-0 pt-0.5">
                {msg.role === "assistant" ? (
                  <>
                    <RichMessageContent content={msg.content} onNodeClick={handleNodeClick} />
                    {/* Extra charts added by user via ChartSuggestion */}
                    {extraCharts[msg.id] && (
                      <div className="mt-2">
                        <ChartRenderer chart={extraCharts[msg.id]} />
                      </div>
                    )}
                    {/* Chart suggestion button */}
                    <ChartSuggestion
                      response={msg.content}
                      onChartSelect={(cd) => setExtraCharts(prev => ({ ...prev, [msg.id]: cd }))}
                    />
                  </>
                ) : (
                  <p className="text-sm leading-relaxed whitespace-pre-wrap">{msg.content}</p>
                )}
                {msg.role === "assistant" && msg.contextUsed && (
                  <div className="flex items-center gap-2 mt-2">
                    <Badge variant="outline" className="text-[9px] h-3.5">RAG</Badge>
                    {msg.affectedNodes && msg.affectedNodes.length > 0 && (
                      <Badge variant="outline" className="text-[9px] h-3.5 border-amber-300 text-amber-700">
                        <Network className="h-2 w-2 mr-0.5" />
                        {msg.affectedNodes.length} nodes
                      </Badge>
                    )}
                    {msg.charts && msg.charts.length > 0 && (
                      <Badge variant="outline" className="text-[9px] h-3.5">
                        <BarChart3 className="h-2 w-2 mr-0.5" />
                        {msg.charts.length} charts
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
      <div className="border-t border-border bg-background">
        <div className="mx-auto max-w-3xl px-4 py-4">
          <div className="relative">
            <Input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={documentId ? "Спросите о документе... (markdown + $формулы$ + [[node:id|ссылки]])" : "Напишите сообщение..."}
              disabled={loading}
              className="h-11 pr-10 rounded-xl border-border bg-secondary/50 text-sm"
            />
            <button
              onClick={sendMessage}
              disabled={loading || !input.trim()}
              className="absolute right-2 top-1/2 -translate-y-1/2 h-7 w-7 flex items-center justify-center rounded-lg bg-foreground text-background disabled:opacity-30 transition-opacity"
            >
              {loading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Send className="h-3.5 w-3.5" />
              )}
            </button>
          </div>
          <p className="text-[10px] text-muted-foreground text-center mt-2 flex items-center justify-center gap-2">
            <Sigma className="h-2.5 w-2.5" />
            Pollinations LLM · Markdown · KaTeX · Charts · Node refs
          </p>
        </div>
      </div>
    </div>
  );
}
