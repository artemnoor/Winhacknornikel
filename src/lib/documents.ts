// API helper to fetch document list from backend
// GET /api/proxy/api/v1/documents → list of processed documents

export interface DocumentListItem {
  document_id: string;
  filename: string;
  status: string;
  size_bytes: number;
  created_at: string;
}

export async function fetchDocuments(): Promise<DocumentListItem[]> {
  try {
    const r = await fetch("/api/proxy/api/v1/documents", {
      signal: AbortSignal.timeout(5000),
    });
    if (!r.ok) return [];
    const data = await r.json();
    return data?.data?.items || [];
  } catch {
    return [];
  }
}

export async function deleteDocument(documentId: string): Promise<{ ok: boolean; deleted_count: number }> {
  try {
    const r = await fetch(`/api/proxy/api/v1/documents/${documentId}`, {
      method: "DELETE",
    });
    if (!r.ok) return { ok: false, deleted_count: 0 };
    const data = await r.json();
    return { ok: true, deleted_count: data?.data?.count || 0 };
  } catch {
    return { ok: false, deleted_count: 0 };
  }
}

export async function fetchUnifiedGraph(): Promise<any> {
  try {
    const r = await fetch("/api/proxy/api/v1/documents/unified/graph", {
      signal: AbortSignal.timeout(15000),
    });
    if (!r.ok) return null;
    const data = await r.json();
    return data?.data || null;
  } catch {
    return null;
  }
}
