"""LLM-based relation extractor — uses AI to discover meaningful connections
between entities that rule-based extraction misses.

The rule-based extractor only connects entities when:
  - Their type-pair matches a rule (e.g. Process→Material)
  - A trigger keyword appears in the sentence (e.g. "uses", "operates at")

This misses many real-world connections:
  - "Никель содержится в ЖМК" → Ni is_contained_in ЖМК (no trigger keyword)
  - "Глубина залегания 4000-5000 м" → ЖМК occurs_at_depth 4000-5000 (no Process entity)
  - Cross-sentence connections: "КМК залегают на горах. Глубина 1000-3500 м."
    → КМК occurs_at_depth 1000-3500 (entities in different sentences)

The LLM extractor:
  1. Takes a slice's text + all entities in that slice
  2. Sends them to an LLM (Pollinations → Yandex GPT fallback)
  3. LLM returns JSON with connections + explanations + confidence (0-100)
  4. Results are merged with rule-based relations

Confidence scoring rubric (0-100):
  - 90-100: Explicit statement in text (e.g. "Mn=27,96%" directly follows "ЖМК")
  - 70-89:  Strong implication (e.g. "залегает на глубинах" + number in same sentence)
  - 50-69:  Reasonable inference (e.g. entities co-occur in same paragraph)
  - 30-49:  Weak connection (e.g. entities in same slice but different paragraphs)
  - 0-29:   Speculative or uncertain
"""
from __future__ import annotations

import json
import subprocess
import time
from typing import Any


def extract_relations_llm(
    slice_text: str,
    entities: list[dict[str, Any]],
    document_id: str,
    slice_id: str,
    page: int | None = None,
    timeout: int = 45,
) -> list[dict[str, Any]]:
    """Extract relations from a slice using LLM analysis.

    Args:
        slice_text: The full text of the slice.
        entities: List of entities in this slice, each with at least:
                  entity_id, raw_text, entity_type, normalized_text
        document_id: Document ID for context.
        slice_id: Slice ID for context.
        page: Page number.
        timeout: LLM call timeout in seconds.

    Returns:
        List of relation dicts:
        [{
            "source_entity_id": "...",
            "target_entity_id": "...",
            "relation_type": "contains|operates_at|produces|located_at|...",
            "explanation": "почему эти сущности связаны",
            "confidence": 0-100,
            "evidence_text": "цитата из текста",
        }, ...]
    """
    if not slice_text or len(entities) < 2:
        return []

    # Build a compact entity list for the prompt
    entity_list = []
    for e in entities[:30]:  # limit to 30 entities per slice
        entity_list.append({
            "id": e.get("entity_id", ""),
            "text": e.get("raw_text", ""),
            "type": e.get("entity_type", "Unknown"),
        })

    prompt = _build_prompt(slice_text, entity_list)

    # Call LLM (Pollinations first, Yandex GPT fallback)
    response_text = _call_llm(prompt, timeout)
    if not response_text:
        return []

    # Parse JSON response
    relations = _parse_llm_response(response_text, entities)
    return relations


def _build_prompt(slice_text: str, entities: list[dict[str, Any]]) -> str:
    """Build the LLM prompt for relation extraction."""
    return f"""Ты — эксперт по анализу научных и технических текстов.
Проанализируй текст и найди ВСЕ осмысленные связи между сущностями.

ТЕКСТ:
{slice_text[:2000]}

СУЩНОСТИ (id | текст | тип):
{json.dumps(entities, ensure_ascii=False, indent=2)}

ЗАДАЧА: Найди связи между сущностями. Для каждой связи укажи:
1. source_entity_id — id сущности-источника
2. target_entity_id — id сущности-цели
3. relation_type — тип связи на английском (например: contains, occurs_at, produces, located_at, has_parameter, has_property, uses, part_of, associated_with, measured_in, ranges_from, consists_of)
4. explanation — краткое объяснение на русском, ПОЧЕМУ эти сущности связаны и что именно их связывает
5. confidence — степень уверенности от 0 до 100 (целое число)
6. evidence — цитата из текста, подтверждающая связь

ШКАЛА УВЕРЕННОСТИ (0-100):
- 90-100: Прямое утверждение в тексте (например, "Mn=27,96%" после "ЖМК")
- 70-89: Сильное следствие (например, "залегает на глубинах" + число в том же предложении)
- 50-69: Разумный вывод (сущности в одном абзаце, связь очевидна из контекста)
- 30-49: Слабая связь (сущности в одном слайсе, но разных абзацах)
- 0-29: Сомнительно или неуверенно

ПРАВИЛА:
- Найди КАК МИНИМУМ 2 связи (если они есть в тексте)
- Не выдумывай связи, которых нет в тексте
- Объяснение должно быть конкретным: "ЖМК содержит марганец в концентрации 27,96%" лучше чем "ЖМК связан с марганцем"
- Если связь между двумя материалами (например ЖМК и Ni), используй тип "contains" или "associated_with"
- Если связь между материалом и числом/параметром, используй "has_parameter" или "measured_in"

Ответь ТОЛЬКО в формате JSON:
```json
[
  {{
    "source_entity_id": "entity-xxx",
    "target_entity_id": "entity-yyy",
    "relation_type": "contains",
    "explanation": "В тексте указано, что ЖМК содержит никель",
    "confidence": 85,
    "evidence": "Основными полезными компонентами являются Mn, Ni, Cu и Co"
  }}
]
```"""


def _call_llm(prompt: str, timeout: int) -> str | None:
    """Call LLM via curl — Pollinations first, Yandex GPT fallback."""
    # Try Pollinations first (free, no API key)
    result = _call_pollinations(prompt, timeout)
    if result:
        return result

    # Fallback to Yandex GPT
    return _call_yandex_gpt(prompt, timeout)


def _call_pollinations(prompt: str, timeout: int) -> str | None:
    """Call Pollinations text AI."""
    import os
    pollinations_url = "https://text.pollinations.ai/openai"
    payload = json.dumps({
        "model": "openai",
        "messages": [{"role": "user", "content": prompt}],
    })
    escaped = payload.replace("'", "'\\''")
    cmd = f"curl -s --connect-timeout 15 --max-time {timeout} -X POST '{pollinations_url}' -H 'Content-Type: application/json' -d '{escaped}'"

    try:
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout + 5)
        if result.returncode != 0:
            return None
        data = json.loads(result.stdout)
        content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        if content:
            # Clean Pollinations ads
            content = content.replace("---\n\n**Support Pollinations", "").split("🌸")[0].strip()
            return content
    except Exception as e:
        print(f"[llm_relations] Pollinations failed: {e}")
    return None


def _call_yandex_gpt(prompt: str, timeout: int) -> str | None:
    """Call Yandex GPT as fallback."""
    import os
    api_key = os.getenv("YANDEX_API_KEY", "")
    folder_id = os.getenv("YANDEX_FOLDER_ID", "")
    if not api_key or not folder_id:
        return None

    model_uri = f"gpt://{folder_id}/yandexgpt-5-lite"
    url = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
    payload = json.dumps({
        "modelUri": model_uri,
        "completionOptions": {"temperature": 0.3, "maxTokens": "2000"},
        "messages": [{"role": "user", "text": prompt}],
    })
    escaped = payload.replace("'", "'\\''")
    cmd = f"curl -s --connect-timeout 10 --max-time {timeout} -X POST '{url}' -H 'Authorization: Bearer {api_key}' -H 'x-folder-id: {folder_id}' -H 'Content-Type: application/json' -d '{escaped}'"

    try:
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout + 5)
        if result.returncode != 0:
            return None
        data = json.loads(result.stdout)
        return data.get("result", {}).get("alternatives", [{}])[0].get("message", {}).get("text", "")
    except Exception as e:
        print(f"[llm_relations] Yandex GPT failed: {e}")
    return None


def _parse_llm_response(response: str, entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parse the LLM JSON response into relation dicts."""
    if not response:
        return []

    # Extract JSON from response (may be wrapped in markdown code block)
    json_str = response.strip()
    if "```json" in json_str:
        json_str = json_str.split("```json")[1].split("```")[0].strip()
    elif "```" in json_str:
        json_str = json_str.split("```")[1].split("```")[0].strip()

    try:
        relations_raw = json.loads(json_str)
    except json.JSONDecodeError:
        # Try to find JSON array in the text
        import re
        match = re.search(r'\[.*\]', json_str, re.DOTALL)
        if match:
            try:
                relations_raw = json.loads(match.group(0))
            except json.JSONDecodeError:
                print(f"[llm_relations] Failed to parse LLM response as JSON")
                return []
        else:
            return []

    if not isinstance(relations_raw, list):
        return []

    # Validate and normalize each relation
    entity_ids = {e.get("entity_id") for e in entities}
    relations: list[dict[str, Any]] = []

    for rel in relations_raw:
        if not isinstance(rel, dict):
            continue
        source_id = rel.get("source_entity_id", "")
        target_id = rel.get("target_entity_id", "")
        if not source_id or not target_id:
            continue
        if source_id not in entity_ids or target_id not in entity_ids:
            continue  # entity_id not in this slice
        if source_id == target_id:
            continue  # skip self-relations

        confidence = rel.get("confidence", 50)
        try:
            confidence = int(confidence)
        except (ValueError, TypeError):
            confidence = 50
        confidence = max(0, min(100, confidence))

        relations.append({
            "source_entity_id": source_id,
            "target_entity_id": target_id,
            "relation_type": rel.get("relation_type", "associated_with"),
            "explanation": rel.get("explanation", ""),
            "confidence": confidence,
            "evidence_text": rel.get("evidence", ""),
            "extraction_method": "llm",
        })

    return relations
