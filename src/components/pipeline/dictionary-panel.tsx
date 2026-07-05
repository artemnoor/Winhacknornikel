"use client";

import { useEffect, useState, useMemo } from "react";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Loader2, Search, BookOpen, ExternalLink, Globe, FileText, X } from "lucide-react";

interface AliasEntry {
  canonical: string;
  canonical_id: string;
  qcode: string | null;
  canonical_type: string;
  source: "wikidata" | "aliases.json";
  description: string;
  aliases: string[];
  aliases_by_lang: Record<string, string[]>;
  properties: Record<string, any>;
}

interface TermDetail extends AliasEntry {
  usage: Array<{
    document_id: string;
    filename: string;
    entity_id: string;
    raw_text: string;
    entity_type: string;
    page: number | null;
    slice_id: string | null;
    confidence: number;
    status: string;
  }>;
}

interface Stats {
  wikidata: { cached_entities: number; cached_aliases: number };
  local_aliases: { aliases_count: number };
  total_terms: number;
  wikidata_terms: number;
  local_terms: number;
}

const TYPE_COLORS: Record<string, string> = {
  Material: "bg-emerald-100 text-emerald-700 border-emerald-200",
  Process: "bg-blue-100 text-blue-700 border-blue-200",
  Equipment: "bg-amber-100 text-amber-700 border-amber-200",
  Parameter: "bg-purple-100 text-purple-700 border-purple-200",
  Property: "bg-pink-100 text-pink-700 border-pink-200",
  Result: "bg-orange-100 text-orange-700 border-orange-200",
  Unknown: "bg-gray-100 text-gray-600 border-gray-200",
};

export function DictionaryPanel() {
  const [terms, setTerms] = useState<AliasEntry[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState<string>("");
  const [sourceFilter, setSourceFilter] = useState<string>("");
  const [selectedTerm, setSelectedTerm] = useState<TermDetail | null>(null);
  const [termLoading, setTermLoading] = useState(false);
  const [lookupTerm, setLookupTerm] = useState("");
  const [lookupLoading, setLookupLoading] = useState(false);

  useEffect(() => {
    Promise.all([
      fetch("/api/proxy/api/v1/dictionary/terms").then(r => r.json()),
      fetch("/api/proxy/api/v1/dictionary/stats").then(r => r.json()),
    ]).then(([termsResp, statsResp]) => {
      setTerms(termsResp?.data?.terms ?? []);
      setStats(statsResp?.data ?? null);
      setLoading(false);
    }).catch(() => setLoading(false));
  }, []);

  const filtered = useMemo(() => {
    if (!search && !typeFilter && !sourceFilter) return terms;
    const s = search.toLowerCase();
    return terms.filter(t => {
      if (typeFilter && t.canonical_type !== typeFilter) return false;
      if (sourceFilter && t.source !== sourceFilter) return false;
      if (!s) return true;
      if (t.canonical.toLowerCase().includes(s)) return true;
      if (t.aliases.some(a => a.toLowerCase().includes(s))) return true;
      if (t.description?.toLowerCase().includes(s)) return true;
      return false;
    });
  }, [terms, search, typeFilter, sourceFilter]);

  const typeCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const t of terms) {
      counts[t.canonical_type] = (counts[t.canonical_type] || 0) + 1;
    }
    return counts;
  }, [terms]);

  const selectTerm = async (termId: string) => {
    setTermLoading(true);
    setSelectedTerm(null);
    try {
      const resp = await fetch(`/api/proxy/api/v1/dictionary/terms/${encodeURIComponent(termId)}`);
      const data = await resp.json();
      if (data.status === "ok") {
        setSelectedTerm(data.data);
      } else {
        console.error("Failed to load term:", data.error);
      }
    } catch (e) {
      console.error(e);
    } finally {
      setTermLoading(false);
    }
  };

  const handleLookup = async () => {
    if (!lookupTerm.trim()) return;
    setLookupLoading(true);
    try {
      const resp = await fetch("/api/proxy/api/v1/dictionary/lookup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ term: lookupTerm, language: "auto" }),
      });
      const data = await resp.json();
      if (data.status === "ok" && data.data) {
        // Refresh terms list
        const termsResp = await fetch("/api/proxy/api/v1/dictionary/terms").then(r => r.json());
        setTerms(termsResp?.data?.terms ?? []);
        const statsResp = await fetch("/api/proxy/api/v1/dictionary/stats").then(r => r.json());
        setStats(statsResp?.data ?? null);
        // Open the term detail
        if (data.data.qcode) {
          selectTerm(data.data.qcode);
        } else if (data.data.canonical) {
          selectTerm(data.data.canonical);
        }
        setLookupTerm("");
      } else {
        alert(`Термин "${lookupTerm}" не найден в Wikidata`);
      }
    } catch (e) {
      console.error(e);
      alert("Ошибка поиска");
    } finally {
      setLookupLoading(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        <span className="ml-2 text-sm text-muted-foreground">Загрузка словаря…</span>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Header + stats */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h2 className="text-2xl font-bold flex items-center gap-2">
            <BookOpen className="h-6 w-6" />
            Словарь терминов
          </h2>
          <p className="text-sm text-muted-foreground mt-1">
            Термины из Wikidata + локальные алиасы. Кликните на термин, чтобы увидеть синонимы, свойства и места использования.
          </p>
        </div>
        {stats && (
          <div className="flex gap-2 flex-wrap">
            <Badge variant="outline" className="bg-blue-50">
              <Globe className="h-3 w-3 mr-1" />
              Wikidata: {stats.wikidata_terms}
            </Badge>
            <Badge variant="outline" className="bg-emerald-50">
              <FileText className="h-3 w-3 mr-1" />
              Локально: {stats.local_terms}
            </Badge>
            <Badge variant="outline">
              Всего: {stats.total_terms}
            </Badge>
          </div>
        )}
      </div>

      {/* Lookup bar */}
      <Card className="p-3">
        <div className="flex gap-2">
          <Input
            placeholder="Найти новый термин в Wikidata (например, 'gold' или 'золото')…"
            value={lookupTerm}
            onChange={(e) => setLookupTerm(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleLookup()}
            className="flex-1"
          />
          <Button onClick={handleLookup} disabled={lookupLoading || !lookupTerm.trim()}>
            {lookupLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
            Найти
          </Button>
        </div>
      </Card>

      {/* Search + filter bar */}
      <div className="flex gap-2 flex-wrap items-center">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="absolute left-2 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <Input
            placeholder="Поиск по словарю…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="pl-8"
          />
        </div>
        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="px-3 py-2 text-sm border rounded-md bg-background"
        >
          <option value="">Все типы ({terms.length})</option>
          {Object.entries(typeCounts).map(([type, count]) => (
            <option key={type} value={type}>{type} ({count})</option>
          ))}
        </select>
        <select
          value={sourceFilter}
          onChange={(e) => setSourceFilter(e.target.value)}
          className="px-3 py-2 text-sm border rounded-md bg-background"
        >
          <option value="">Любой источник</option>
          <option value="wikidata">Wikidata</option>
          <option value="aliases.json">Локальные</option>
        </select>
      </div>

      <div className="space-y-2">
        {/* Terms list — full width */}
        <div className="space-y-1.5 max-h-[calc(100vh-340px)] overflow-y-auto pr-1">
          {filtered.length === 0 ? (
            <div className="text-center py-8 text-sm text-muted-foreground">
              Ничего не найдено
            </div>
          ) : (
            filtered.map((t) => (
              <button
                key={t.canonical_id}
                onClick={() => selectTerm(t.qcode || t.canonical)}
                className={`w-full text-left p-3 rounded-lg border transition-colors hover:bg-accent ${
                  selectedTerm?.canonical_id === t.canonical_id ? "border-foreground bg-accent" : "border-border"
                }`}
              >
                <div className="flex items-center gap-2 mb-1">
                  <span className="font-medium text-sm">{t.canonical}</span>
                  {t.qcode && (
                    <a
                      href={`https://www.wikidata.org/wiki/${t.qcode}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      onClick={(e) => e.stopPropagation()}
                      className="text-[10px] text-blue-600 hover:underline inline-flex items-center"
                    >
                      {t.qcode} <ExternalLink className="h-2.5 w-2.5 ml-0.5" />
                    </a>
                  )}
                  <span className="ml-auto">
                    {t.source === "wikidata" ? (
                      <Globe className="h-3 w-3 text-blue-500" />
                    ) : (
                      <FileText className="h-3 w-3 text-emerald-500" />
                    )}
                  </span>
                </div>
                <div className="flex items-center gap-2 flex-wrap">
                  <Badge variant="outline" className={`text-[10px] ${TYPE_COLORS[t.canonical_type] || TYPE_COLORS.Unknown}`}>
                    {t.canonical_type}
                  </Badge>
                  {t.aliases.length > 0 && (
                    <span className="text-[11px] text-muted-foreground">
                      {t.aliases.length} синонимов
                    </span>
                  )}
                </div>
                {t.description && (
                  <p className="text-xs text-muted-foreground mt-1 line-clamp-2">{t.description}</p>
                )}
              </button>
            ))
          )}
        </div>
      </div>

      {/* === Full-screen term detail modal === */}
      <Dialog open={!!selectedTerm || termLoading} onOpenChange={(open) => !open && setSelectedTerm(null)}>
        <DialogContent className="max-w-4xl h-[90vh] p-0 flex flex-col gap-0">
          {termLoading ? (
            <div className="flex-1 flex items-center justify-center">
              <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
              <span className="ml-2 text-sm text-muted-foreground">Загрузка термина…</span>
            </div>
          ) : selectedTerm ? (
            <>
              {/* Header */}
              <DialogHeader className="px-6 py-4 border-b border-border shrink-0 space-y-0">
                <div className="flex items-start justify-between gap-4">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 mb-1 flex-wrap">
                      <h2 className="text-xl font-bold">{selectedTerm.canonical}</h2>
                      <Badge variant="outline" className={TYPE_COLORS[selectedTerm.canonical_type] || TYPE_COLORS.Unknown}>
                        {selectedTerm.canonical_type}
                      </Badge>
                      {selectedTerm.source === "wikidata" ? (
                        <Badge variant="outline" className="text-[10px] border-blue-300 text-blue-700">
                          <Globe className="h-2.5 w-2.5 mr-0.5" /> Wikidata
                        </Badge>
                      ) : (
                        <Badge variant="outline" className="text-[10px] border-emerald-300 text-emerald-700">
                          <FileText className="h-2.5 w-2.5 mr-0.5" /> Локальный
                        </Badge>
                      )}
                    </div>
                    {selectedTerm.qcode && (
                      <a
                        href={`https://www.wikidata.org/wiki/${selectedTerm.qcode}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-xs text-blue-600 hover:underline inline-flex items-center"
                      >
                        {selectedTerm.qcode} on Wikidata <ExternalLink className="h-3 w-3 ml-1" />
                      </a>
                    )}
                    {selectedTerm.description && (
                      <p className="text-sm text-muted-foreground mt-2">{selectedTerm.description}</p>
                    )}
                  </div>
                  <Button variant="ghost" size="sm" className="h-7 w-7 p-0 shrink-0" onClick={() => setSelectedTerm(null)}>
                    <X className="h-4 w-4" />
                  </Button>
                </div>
              </DialogHeader>

              {/* Scrollable body */}
              <div className="flex-1 overflow-y-auto px-6 py-4 min-h-0">
                <div className="max-w-3xl mx-auto space-y-6">
                  {/* Aliases by language */}
                  {Object.keys(selectedTerm.aliases_by_lang || {}).length > 0 ? (
                    <div>
                      <h4 className="text-xs font-semibold uppercase text-muted-foreground mb-3">
                        Синонимы по языкам
                      </h4>
                      <div className="space-y-3">
                        {Object.entries(selectedTerm.aliases_by_lang).map(([lang, aliases]) => (
                          <div key={lang}>
                            <div className="text-[11px] font-medium text-muted-foreground mb-1">
                              {LANG_NAMES[lang] || lang} ({lang})
                            </div>
                            <div className="flex flex-wrap gap-1">
                              {aliases.map((a, i) => (
                                <Badge key={i} variant="secondary" className="text-[11px]">
                                  {a}
                                </Badge>
                              ))}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : (
                    selectedTerm.aliases.length > 0 && (
                      <div>
                        <h4 className="text-xs font-semibold uppercase text-muted-foreground mb-3">
                          Синонимы
                        </h4>
                        <div className="flex flex-wrap gap-1">
                          {selectedTerm.aliases.map((a, i) => (
                            <Badge key={i} variant="secondary" className="text-[11px]">
                              {a}
                            </Badge>
                          ))}
                        </div>
                      </div>
                    )
                  )}

                  {/* Properties */}
                  {Object.keys(selectedTerm.properties || {}).length > 0 && (
                    <div>
                      <h4 className="text-xs font-semibold uppercase text-muted-foreground mb-3">
                        Свойства ({Object.keys(selectedTerm.properties).length})
                      </h4>
                      <div className="space-y-1.5">
                        {Object.entries(selectedTerm.properties).map(([key, value]) => (
                          <div key={key} className="flex gap-3 text-xs border-b border-border/50 pb-1.5">
                            <span className="font-mono text-muted-foreground min-w-[180px] shrink-0">{key}:</span>
                            <span className="font-mono break-all flex-1">
                              {typeof value === "object" ? JSON.stringify(value) : String(value)}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Usage in documents */}
                  <div>
                    <h4 className="text-xs font-semibold uppercase text-muted-foreground mb-3 flex items-center gap-1">
                      <FileText className="h-3 w-3" />
                      Использование в документах
                      <Badge variant="secondary" className="ml-1 text-[10px]">
                        {selectedTerm.usage?.length || 0}
                      </Badge>
                    </h4>
                    {selectedTerm.usage && selectedTerm.usage.length > 0 ? (
                      <div className="space-y-2">
                        {selectedTerm.usage.map((u, i) => (
                          <div key={i} className="text-xs border-l-2 border-border pl-3 py-1.5">
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="font-medium text-sm">{u.raw_text}</span>
                              <Badge variant="outline" className="text-[9px] py-0">
                                {u.entity_type}
                              </Badge>
                              {u.page && <span className="text-muted-foreground">стр.{u.page}</span>}
                              {u.confidence !== undefined && (
                                <span className="text-muted-foreground">
                                  conf={Math.round((u.confidence || 0) * 100)}%
                                </span>
                              )}
                            </div>
                            <div className="text-[10px] text-muted-foreground mt-0.5 truncate">
                              📄 {u.filename}
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="text-xs text-muted-foreground italic">Не используется в загруженных документах</p>
                    )}
                  </div>
                </div>
              </div>
            </>
          ) : null}
        </DialogContent>
      </Dialog>
    </div>
  );
}

const LANG_NAMES: Record<string, string> = {
  en: "Английский",
  ru: "Русский",
  de: "Немецкий",
  fr: "Французский",
  es: "Испанский",
  zh: "Китайский",
  ja: "Японский",
  ko: "Корейский",
  ar: "Арабский",
  it: "Итальянский",
  pt: "Португальский",
  pl: "Польский",
  uk: "Украинский",
  be: "Белорусский",
  cs: "Чешский",
  nl: "Нидерландский",
  sv: "Шведский",
  fi: "Финский",
  no: "Норвежский",
  da: "Датский",
  tr: "Турецкий",
  he: "Иврит",
  hi: "Хинди",
  fa: "Персидский",
};
