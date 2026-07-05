// Chat API route — RAG over the unified /api/v1/rag_context/build endpoint.
//
// Previously this route made 6 separate HTTP calls to the backend per chat
// message (semantic_search, search, entities, relations, slices, contradictions),
// which OOM-killed the 4GB backend after 2-3 messages.
//
// Now it calls ONE unified endpoint that returns the full RAG context in a
// single round-trip. The backend uses per-document_id TTL caches (10 min) so
// the second chat message about the same document is essentially free.
//
// LLM: Pollinations (free) first, Yandex GPT fallback.

import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const apiKey = process.env.YANDEX_API_KEY;
const folderId = process.env.YANDEX_FOLDER_ID;
const modelUri = `gpt://${folderId}/yandexgpt-5-lite`;
const yandexUrl = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion";
const BACKEND_URL = (process.env.BACKEND_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
const RAG_CONTEXT_URL = `${BACKEND_URL}/api/v1/rag_context/build`;

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

interface ChatMessage {
  role: "user" | "assistant" | "system";
  content: string;
}

interface ChatRequest {
  message: string;
  document_id?: string;
  history?: ChatMessage[];
}

// Fetch the unified RAG context from backend via fetch (single HTTP call).
async function fetchRagContext(message: string, documentId: string | undefined): Promise<{
  context_text: string;
  sources: any[];
  entities: any[];
  contradictions: any[];
} | null> {
  try {
    const response = await fetch(RAG_CONTEXT_URL, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        query: message,
        document_id: documentId ?? "__all__",
        top_k: 5,
      }),
      signal: AbortSignal.timeout(65000),
    });

    if (!response.ok) {
      console.error("[chat] fetchRagContext backend error:", response.status, response.statusText);
      return null;
    }

    const parsed = await response.json();
    const data = parsed?.data;
    if (!data || !data.context_text) {
      return null;
    }
    return {
      context_text: data.context_text,
      sources: data.sources || [],
      entities: data.entities || [],
      contradictions: data.contradictions || [],
    };
  } catch (e) {
    console.error("[chat] fetchRagContext error:", e);
    return null;
  }
}

const SYSTEM_PROMPT = `Ты — аналитик документов для системы «Научный клубок».

ПРАВИЛА:
1. Отвечай ТОЛЬКО на основе предоставленного контекста. Не выдумывай факты.
2. Если данных нет — честно скажи: "В документе нет данных по этому вопросу."
3. Если ты добавляешь своё объяснение (не из источника) — помечай его: *Примечание ИИ: ...*

ЦИТИРОВАНИЕ ИСТОЧНИКОВ (ВАЖНО!):
4. Когда ты приводишь факт из документа, ОБЯЗАТЕЛЬНО добавляй кликабельную ссылку на источник
   в формате [[source:SLICE_ID|стр.N]], где SLICE_ID — id слайса из контекста, N — номер страницы.
5. SLICE_ID можно найти в контексте в строках вида "--- Стр.5 [slice_id=slice-abc123] ---".
   Используй ТОЧНО этот slice_id (начинается с "slice-"), а НЕ entity_id (который начинается с "entity-").
6. Пример: "Никель выщелачивается при pH 1.5-2.0 [[source:slice-abc123|стр.5]]"
7. Если используешь несколько источников — ставь несколько ссылок: "... [[source:slice-id1|стр.3]] и [[source:slice-id2|стр.7]]"
8. Ссылки на источники должны быть встроены в текст ответа, а не в отдельном списке.
9. НЕ используй entity_id в качестве slice_id — это разные вещи! entity_id = сущность, slice_id = фрагмент текста.

ГРАФИКИ (используй когда уместно!):
9. Если в ответе есть числовые данные (3+ значений) — построй график:
   [[chart:{"type":"bar","title":"Заголовок","data":[{"name":"X","value":10}],"xKey":"name","yKey":"value"}]]
10. Для временных рядов используй type:"line", для долей — type:"pie".
11. Не строй графики ради графика — только если они помогают ответить на вопрос.

СТРУКТУРИРОВАННЫЙ RAG (используй эти секции если они есть):
12. QUESTION PLAN — описывает тип вопроса и target_metric. Следуй этому плану.
13. EVIDENCE TABLE — структурированные факты. Используй ТОЛЬКО эти значения.
14. CALCULATOR RESULTS — детерминированные расчёты. НЕ пересчитывай сам.

ЗАПРЕЩЕНО:
15. Не выбирай максимум/минимум по proxy-показателю (например, resource), если вопрос требует производную метрику.
16. Не подменяй метрику: если спрашивают "объём металла" — это contained_amount, а не total_resource.
17. Не выполняй арифметику сам, если есть CALCULATOR RESULTS.
18. Не выдавай raw fact как derived conclusion (и наоборот).

ФОРМАТИРОВАНИЕ:
- **жирный** для ключевых терминов и числовых ответов
- Списки для перечислений, таблицы для сравнений
- Markdown таблицы поддерживаются
- Формулы: $E=mc^2$ или $$\\int_0^1 x\\,dx$$
- Ссылки на узлы графа: [[node:entity-id|имя]]

Будь конкретным. Цитируй источник через [[source:slice_id|стр.N]]. Не уклоняйся от ответа, если данные в контексте есть.`;

// Call LLM — uses z-ai-web-dev-sdk (GLM-4.6) as primary, falls back to Pollinations, then Yandex GPT
async function callLLM(messages: { role: string; text: string }[]): Promise<string> {
  // 1. Try z-ai SDK (GLM-4.6) — most reliable in this environment
  try {
    const result = await callZAISdk(messages);
    if (result) return result;
  } catch (e) {
    console.error("[chat] ZAI SDK failed:", e instanceof Error ? e.message : String(e));
  }

  // 2. Fall back to Pollinations (free, no API key)
  try {
    const pollinationsResult = await callPollinations(messages);
    if (pollinationsResult) return pollinationsResult;
  } catch (e) {
    console.error("[chat] Pollinations failed:", e instanceof Error ? e.message : String(e));
  }

  // 3. Last resort: Yandex GPT if configured
  if (!apiKey || !folderId) {
    throw new Error("Все LLM провайдеры недоступны (ZAI, Pollinations, Yandex GPT не настроен)");
  }

  return callYandexGPT(messages);
}

// Call z-ai-web-dev-sdk (GLM-4.6) — primary LLM
async function callZAISdk(messages: { role: string; text: string }[]): Promise<string> {
  const ZAI = (await import("z-ai-web-dev-sdk")).default;
  const zai = await ZAI.create();

  const response = await zai.chat.completions.create({
    messages: messages.map((m) => ({ role: m.role as "system" | "user" | "assistant", content: m.text })),
    thinking: { type: "disabled" },
  });

  const content = response?.choices?.[0]?.message?.content;
  if (!content) throw new Error("ZAI returned empty response");
  return content;
}

// Call Pollinations Text AI (free, no API key)
async function callPollinations(messages: { role: string; text: string }[]): Promise<string> {
  const pollinationsUrl = "https://text.pollinations.ai/openai";
  const payload = {
    model: "openai",
    messages: messages.map((m) => ({ role: m.role, content: m.text })),
  };

  // Retry up to 3 times on rate limit (429)
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const response = await fetch(pollinationsUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        signal: AbortSignal.timeout(65000),
      });
      const text = await response.text();

      // Check for 429 Queue full
      if (response.status === 429 || text.includes("Queue full")) {
        const waitMs = 5000 + attempt * 5000;
        await sleep(waitMs);
        continue;
      }

      const data = text ? JSON.parse(text) : {};
      let content = data?.choices?.[0]?.message?.content;
      if (content) {
        // Clean Pollinations ads/watermarks from response
        content = content
          .replace(/---\s*\n\s*\*\*Support Pollinations[\s\S]*$/i, "")
          .replace(/🌸[\s\S]*$/i, "")
          .replace(/Powered by Pollinations[\s\S]*$/i, "")
          .replace(/^\s*Ad\s*$/im, "")
          .trim();
        return content;
      }
    } catch (e) {
      if (attempt < 2) {
        const waitMs = 5000 + attempt * 5000;
        await sleep(waitMs);
        continue;
      }
      throw e;
    }
  }
  return "";
}

// Call Yandex GPT via fetch (fallback)
async function callYandexGPT(messages: { role: string; text: string }[]): Promise<string> {
  const payload = {
    modelUri,
    completionOptions: { temperature: 0.3, maxTokens: "1000" },
    messages,
  };

  try {
    const response = await fetch(yandexUrl, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "x-folder-id": folderId ?? "",
        "Content-Type": "application/json",
      },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(35000),
    });
    const text = await response.text();
    const data = text ? JSON.parse(text) : {};
    return data?.result?.alternatives?.[0]?.message?.text || "Нет ответа от модели.";
  } catch (e) {
    throw new Error(`Yandex API call failed: ${e instanceof Error ? e.message : String(e)}`);
  }
}

export async function POST(req: NextRequest) {
  try {
    const body = (await req.json()) as ChatRequest;
    const { message, document_id, history } = body;

    if (!message?.trim()) {
      return NextResponse.json({ error: "message is required" }, { status: 400 });
    }

    // Fetch unified RAG context — ONE backend call instead of 6
    const rag = await fetchRagContext(message, document_id);
    const ragContext = rag?.context_text || "Контекст недоступен — возможно документ не обработан через pipeline.";

    // Build messages for LLM
    const messages = [
      { role: "system", text: `${SYSTEM_PROMPT}\n\nКонтекст из pipeline:\n${ragContext}` },
      ...(history || []).slice(-10).map((m) => ({ role: m.role, text: m.content })),
      { role: "user", text: message },
    ];

    // Call LLM (ZAI SDK first, Pollinations fallback, Yandex GPT last resort)
    const aiResponse = await callLLM(messages);

    return NextResponse.json({
      ok: true,
      response: aiResponse,
      context_used: ragContext.length > 100,
      document_id: document_id || null,
      sources: rag?.sources || [],
      entities: rag?.entities || [],
      contradictions: rag?.contradictions || [],
    });
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    console.error("[chat] error:", msg);
    return NextResponse.json(
      { error: "chat_failed", message: msg },
      { status: 500 }
    );
  }
}
