"use client";

import { useCallback, useEffect, useState } from "react";
import {
  fetchModuleHealth,
  fetchModuleStatus,
  ModuleName,
  MODULES,
  ModuleResponse,
} from "@/lib/api";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Loader2, RefreshCw } from "lucide-react";

interface ModuleState {
  health: ModuleResponse | null;
  status: ModuleResponse | null;
  loading: boolean;
  error: string | null;
}

const EMPTY: ModuleState = { health: null, status: null, loading: false, error: null };

export function ModulesDashboard() {
  // Initialize all 18 modules from the MODULES constant — avoids manual listing
  // that gets out of sync when new groups are added.
  const [states, setStates] = useState<Record<ModuleName, ModuleState>>(
    () => Object.fromEntries(MODULES.map((m) => [m, { ...EMPTY }])) as Record<ModuleName, ModuleState>
  );

  const loadModule = useCallback(async (m: ModuleName) => {
    setStates((s) => ({ ...s, [m]: { ...s[m], loading: true, error: null } }));
    try {
      const [health, status] = await Promise.all([
        fetchModuleHealth(m),
        fetchModuleStatus(m),
      ]);
      setStates((s) => ({
        ...s,
        [m]: { health, status, loading: false, error: null },
      }));
    } catch (e) {
      setStates((s) => ({
        ...s,
        [m]: { ...EMPTY, loading: false, error: e instanceof Error ? e.message : String(e) },
      }));
    }
  }, []);

  const loadAll = useCallback(async () => {
    await Promise.all(MODULES.map((m) => loadModule(m)));
  }, [loadModule]);

  useEffect(() => {
    // Defer to avoid setState inside the effect's sync phase.
    const t = setTimeout(loadAll, 0);
    return () => clearTimeout(t);
  }, [loadAll]);

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <div>
            <CardTitle>Статусы всех модулей</CardTitle>
            <p className="text-sm text-muted-foreground mt-1">
              Базовый контракт: GET /health, GET /status, GET /mock, POST /run
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={loadAll}>
            <RefreshCw className="mr-2 h-4 w-4" /> Refresh all
          </Button>
        </CardHeader>
      </Card>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {MODULES.map((m) => {
          const st = states[m] ?? EMPTY;
          const mode = (st.status?.data as Record<string, unknown>)?.mode as string | undefined;
          const backend = (st.status?.data as Record<string, unknown>)?.backend as string | undefined;
          const count =
            ((st.status?.data as Record<string, unknown>)?.documents_count as number) ??
            ((st.status?.data as Record<string, unknown>)?.artifacts_count as number) ??
            ((st.status?.data as Record<string, unknown>)?.parsed_documents_count as number) ??
            0;
          const cache_dir = (st.status?.data as Record<string, unknown>)?.cache_dir as string | undefined;
          const storage_dir = (st.status?.data as Record<string, unknown>)?.storage_dir as string | undefined;
          const deps = ((st.status?.data as Record<string, unknown>)?.dependencies as string[]) ?? [];

          return (
            <Card key={m}>
              <CardHeader className="pb-3">
                <div className="flex items-center justify-between">
                  <CardTitle className="text-base font-mono">{m}</CardTitle>
                  <div className="flex gap-1">
                    {st.loading && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
                    {st.error ? (
                      <Badge variant="destructive">error</Badge>
                    ) : mode ? (
                      <Badge
                        className={
                          mode === "real"
                            ? "bg-emerald-600 hover:bg-emerald-600"
                            : mode === "mock"
                            ? "bg-amber-500 hover:bg-amber-500"
                            : "bg-blue-500 hover:bg-blue-500"
                        }
                      >
                        {mode}
                      </Badge>
                    ) : null}
                  </div>
                </div>
                <p className="text-xs text-muted-foreground">
                  /api/v1/{m}
                </p>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                {st.error && (
                  <p className="text-red-600 dark:text-red-400 break-all">{st.error}</p>
                )}
                {st.health && (
                  <div className="space-y-1">
                    <div className="flex justify-between">
                      <span className="text-muted-foreground">/health</span>
                      <span className="font-mono">{(st.health.data as Record<string, unknown>).healthy ? "✓ healthy" : "unhealthy"}</span>
                    </div>
                    {backend && (
                      <div className="flex justify-between">
                        <span className="text-muted-foreground">backend</span>
                        <span className="font-mono">{backend}</span>
                      </div>
                    )}
                    <div className="flex justify-between">
                      <span className="text-muted-foreground">objects</span>
                      <span className="font-mono">{count}</span>
                    </div>
                    {(cache_dir || storage_dir) && (
                      <div className="flex justify-between gap-2">
                        <span className="text-muted-foreground shrink-0">storage</span>
                        <span className="font-mono text-muted-foreground truncate" title={cache_dir || storage_dir}>
                          {(cache_dir || storage_dir)?.split("/").slice(-3).join("/")}
                        </span>
                      </div>
                    )}
                  </div>
                )}
                {deps.length > 0 && (
                  <div className="pt-2 border-t border-slate-200 dark:border-slate-800">
                    <p className="text-muted-foreground mb-1">dependencies:</p>
                    <div className="flex flex-wrap gap-1">
                      {deps.map((dep) => (
                        <Badge key={dep} variant="outline" className="text-[10px] py-0">
                          {dep}
                        </Badge>
                      ))}
                    </div>
                  </div>
                )}
                <div className="pt-2 flex flex-wrap gap-1">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => loadModule(m)}
                    disabled={st.loading}
                  >
                    <RefreshCw className="mr-1 h-3 w-3" /> Refresh
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => window.open(`/api/proxy/api/v1/${m}/mock`, "_blank")}
                  >
                    /mock
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => window.open(`/api/proxy/api/v1/${m}/status`, "_blank")}
                  >
                    /status
                  </Button>
                </div>
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
