"""LLM-based entity + relation extractor — AI analyzes each slice and extracts
ALL entity types (not just Materials) plus relations within the slice.

Current rule-based extraction only finds:
  - Materials (via dictionary matching: Ni, Cu, Co, etc.)
  - Unknown (everything else that looks like a capitalized word)
  - Units (г/т, %, etc.)

It MISSES:
  - Process: "выщелачивание", "добыча", "переработка", "освоение"
  - Equipment: "конкреции", "корки", "сульфиды", "колонна", "печь"
  - Parameter: "глубина", "плотность", "содержание", "мощность"
  - Geography: "Мировой океан", "Кларион-Клиппертон", "Приморский край"
  - Organization: "ВНИИОкеангеология", "МОМД ООН"
  - Result: "94,5 млрд. т", "603,5 млн. т"

This module sends each slice to an LLM with instructions to:
  1. Extract ALL entities with proper types
  2. Draw connections between them with explanations
  3. Score confidence 0-100

The LLM also validates existing entities — if a rule-based entity is wrong
(e.g. "ОКЕАНИЧЕСКИЕ" as Unknown → should be part of a title, not an entity),
the LLM can drop it.
"""
from __future__ import annotations

import json
import subprocess
import time
from typing import Any


def extract_entities_and_relations_llm(
    slice_text: str,
    existing_entities: list[dict[str, Any]],
    document_id: str,
    slice_id: str,
    page: int | None = None,
    timeout: int = 45,
) -> dict[str, Any]:
    """Analyze a single slice with LLM — extract entities + relations.

    Args:
        slice_text: Full text of the slice.
        existing_entities: Entities already found by rule-based extraction.
        document_id: Document ID.
        slice_id: Slice ID.
        page: Page number.
        timeout: LLM timeout.

    Returns:
        {
            "new_entities": [{raw_text, entity_type, confidence, reason}, ...],
            "relations": [{source_text, target_text, relation_type, explanation, confidence, evidence}, ...],
            "dropped_entity_ids": ["entity-xxx", ...],  # entities the LLM says are wrong
        }
    """
    if not slice_text or len(slice_text.strip()) < 30:
        return {"new_entities": [], "relations": [], "dropped_entity_ids": []}

    # Build existing entity list for the prompt
    existing_list = []
    for e in existing_entities[:30]:
        existing_list.append({
            "id": e.get("entity_id", ""),
            "text": e.get("raw_text", ""),
            "type": e.get("entity_type", "Unknown"),
        })

    prompt = _build_prompt(slice_text, existing_list)

    response_text = _call_llm(prompt, timeout)
    if not response_text:
        return {"new_entities": [], "relations": [], "dropped_entity_ids": []}

    return _parse_llm_response(response_text)


def _build_prompt(slice_text: str, existing_entities: list[dict[str, Any]]) -> str:
    return f"""Ты — эксперт по анализу научных и технических текстов по геологии, металлургии и океаническим ресурсам.

Проанализируй текст слайса и:
1. НАЙДИ ВСЕ сущности, которые пропущены (не только материалы!)
2. ПОСТРОЙ связи между сущностями (включая уже найденные)
3. Оцени каждую связь по шкале 0-100

ТЕКСТ СЛАЙСА:
{slice_text[:2500]}

УЖЕ НАЙДЕННЫЕ СУЩНОСТИ:
{json.dumps(existing_entities, ensure_ascii=False, indent=2)}

ТИПЫ СУЩНОСТЕЙ (используй эти):
- Material: химические элементы и соединения (Ni, Cu, Co, Mn, Fe, Au, Ag, Pb, Zn, Pt, серная кислота)
- Process: процессы (выщелачивание, добыча, переработка, освоение, плавка, флотация, разведка)
- Equipment: оборудование и объекты (конкреции, корки, сульфиды, колонна, печь, автоклав, судно)
- Parameter: параметры (глубина, плотность, содержание, мощность, толщина, температура, давление)
- Geography: места (Мировой океан, Кларион-Клиппертон, Тихий океан, Приморский край, САХ)
- Organization: организации (ВНИИОкеангеология, ООН, МОМД)
- Result: результаты и факты (94,5 млрд. т, 603,5 млн. т, 9 участков)
- Publication: публикации (отчёт, статья, таблица)
- Expert: люди (Андреев, Бабаева)
- Property: свойства (состав, плотность, влажность)

ТИПЫ СВЯЗЕЙ:
- contains: A содержит B (ЖМК contains Ni)
- occurs_at: A встречается на/в B (ЖМК occurs_at глубина 4000-5000м)
- has_parameter: A имеет параметр B (ЖМК has_parameter содержание Mn)
- measured_in: A измеряется в B (Au measured_in г/т)
- part_of: A часть B (ЖМК part_of Мировой океан)
- produces: A производит B (добыча produces руда)
- uses: A использует B (переработка uses кислота)
- associated_with: A связано с B (общая связь)
- located_at: A расположен в B (участок located_at Тихий океан)
- ranges_from: A в диапазоне B (содержание ranges_from 0,63-1,42%)
- described_in: A описано в B (данные described_in таблица)

ШКАЛА УВЕРЕННОСТИ (0-100):
- 90-100: Прямое утверждение ("Mn=27,96%" после "ЖМК")
- 70-89: Сильное следствие ("залегает на глубинах" + число)
- 50-69: Разумный вывод (сущности в одном абзаце)
- 30-49: Слабая связь (разные абзацы, один слайс)
- 0-29: Сомнительно

Ответь ТОЛЬКО в JSON:
```json
{{
  "new_entities": [
    {{"raw_text": "выщелачивание", "entity_type": "Process", "confidence": 85, "reason": "Процесс переработки руды"}}
  ],
  "relations": [
    {{
      "source_text": "ЖМК",
      "target_text": "Ni",
      "relation_type": "contains",
      "explanation": "ЖМК содержит никель как основной полезный компонент",
      "confidence": 95,
      "evidence": "Основными полезными компонентами являются Mn, Ni, Cu и Co"
    }}
  ],
  "dropped_entity_ids": []
}}
```"""


def _call_llm(prompt: str, timeout: int) -> str | None:
    """Call LLM — Pollinations first, Yandex GPT fallback."""
    result = _call_pollinations(prompt, timeout)
    if result:
        return result
    return _call_yandex_gpt(prompt, timeout)


def _call_pollinations(prompt: str, timeout: int) -> str | None:
    import os
    url = "https://text.pollinations.ai/openai"
    payload = json.dumps({
        "model": "openai",
        "messages": [{"role": "user", "content": prompt}],
    })
    escaped = payload.replace("'", "'\\''")
    cmd = f"curl -s --connect-timeout 15 --max-time {timeout} -X POST '{url}' -H 'Content-Type: application/json' -d '{escaped}'"
    try:
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout + 5)
        if result.returncode != 0:
            return None
        data = json.loads(result.stdout)
        content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        if content:
            content = content.replace("---\n\n**Support Pollinations", "").split("🌸")[0].strip()
            return content
    except Exception as e:
        print(f"[llm_entity] Pollinations failed: {e}")
    return None


def _call_yandex_gpt(prompt: str, timeout: int) -> str | None:
    import os
    api_key = os.getenv("YANDEX_API_KEY", "")
    folder_id = os.getenv("YANDEX_FOLDER_ID", "")
    if not api_key or not folder_id:
        return None
    model_uri = f"gpt://{folder_id}/yandexgpt-5-lite"
    url = "https://llm.api.cloud.yandex.net/foundationModels/v1/completion"
    payload = json.dumps({
        "modelUri": model_uri,
        "completionOptions": {"temperature": 0.3, "maxTokens": "3000"},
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
        print(f"[llm_entity] Yandex GPT failed: {e}")
    return None


def _parse_llm_response(response: str) -> dict[str, Any]:
    """Parse the LLM JSON response."""
    if not response:
        return {"new_entities": [], "relations": [], "dropped_entity_ids": []}

    json_str = response.strip()
    if "```json" in json_str:
        json_str = json_str.split("```json")[1].split("```")[0].strip()
    elif "```" in json_str:
        json_str = json_str.split("```")[1].split("```")[0].strip()

    try:
        parsed = json.loads(json_str)
    except json.JSONDecodeError:
        import re
        match = re.search(r'\{.*\}', json_str, re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group(0))
            except json.JSONDecodeError:
                return {"new_entities": [], "relations": [], "dropped_entity_ids": []}
        else:
            return {"new_entities": [], "relations": [], "dropped_entity_ids": []}

    return {
        "new_entities": parsed.get("new_entities", []),
        "relations": parsed.get("relations", []),
        "dropped_entity_ids": parsed.get("dropped_entity_ids", []),
    }


# ============================================================
# Cross-slice analyzer — looks at multiple slices together
# ============================================================

def analyze_cross_slice_connections(
    slices: list[dict[str, Any]],
    all_entities: list[dict[str, Any]],
    document_id: str,
    timeout: int = 60,
) -> list[dict[str, Any]]:
    """Analyze multiple slices together to find cross-slice connections.

    The single-slice analyzer can't find connections like:
      - Slice 1: "ЖМК распространены в абиссальных районах"
      - Slice 6: "общие масштабы 94,5 млрд. т"
      → Cross-slice: ЖМК has_total_resources 94,5 млрд. т

    This function takes groups of 3-5 adjacent slices and sends them to
    the LLM together, asking for connections between entities that appear
    in DIFFERENT slices.

    Args:
        slices: List of slice dicts (slice_id, text, page_start).
        all_entities: All entities in the document.
        document_id: Document ID.
        timeout: LLM timeout.

    Returns:
        List of cross-slice relation dicts.
    """
    if len(slices) < 2:
        return []

    # Group slices into batches of 3-5 adjacent slices
    batch_size = min(5, len(slices))
    cross_relations: list[dict[str, Any]] = []

    for i in range(0, len(slices), batch_size - 1):  # overlap by 1
        batch = slices[i:i + batch_size]
        if len(batch) < 2:
            break

        # Build combined text with slice markers
        combined_text = ""
        slice_ids = []
        for j, s in enumerate(batch):
            sid = s.get("slice_id", f"slice-{i+j}")
            slice_ids.append(sid)
            txt = (s.get("text") or "")[:800]  # truncate each slice
            combined_text += f"\n--- СЛАЙС {j+1} (id: {sid}) ---\n{txt}\n"

        # Find entities in these slices
        batch_entity_ids = set()
        for e in all_entities:
            if e.get("slice_id") in slice_ids:
                batch_entity_ids.add(e.get("entity_id"))

        batch_entities = [e for e in all_entities if e.get("entity_id") in batch_entity_ids]
        if len(batch_entities) < 2:
            continue

        # Build entity list for prompt
        entity_list = []
        for e in batch_entities[:40]:
            entity_list.append({
                "id": e.get("entity_id", ""),
                "text": e.get("raw_text", ""),
                "type": e.get("entity_type", "Unknown"),
                "slice": e.get("slice_id", ""),
            })

        prompt = _build_cross_slice_prompt(combined_text, entity_list)

        response_text = _call_llm(prompt, timeout)
        if not response_text:
            continue

        relations = _parse_cross_slice_response(response_text, batch_entities)
        cross_relations.extend(relations)

    return cross_relations


def _build_cross_slice_prompt(combined_text: str, entities: list[dict[str, Any]]) -> str:
    return f"""Ты — эксперт по анализу научных текстов. Перед тобой НЕСКОЛЬКО слайсов из одного документа.

Найди связи между сущностями, которые находятся в РАЗНЫХ слайсах. Такие связи не видны при анализе одного слайса.

ТЕКСТ (несколько слайсов):
{combined_text[:4000]}

СУЩНОСТИ (id | текст | тип | слайс):
{json.dumps(entities, ensure_ascii=False, indent=2)}

ЗАДАЧА: Найди связи между сущностями из РАЗНЫХ слайсов. Для каждой:
1. source_entity_id — id сущности-источника
2. target_entity_id — id сущности-цели
3. relation_type — тип связи (contains, occurs_at, has_parameter, part_of, associated_with, produces, uses, located_at, ranges_from, has_total_resources, has_area, has_depth)
4. explanation — ПОЧЕМУ они связаны (с указанием из каких слайсов взят факт)
5. confidence — 0-100
6. evidence — цитата

ШКАЛА УВЕРЕННОСТИ:
- 90-100: Прямая связь, явно stated в тексте
- 70-89: Сильное следствие из контекста
- 50-69: Разумный вывод из нескольких слайсов
- 30-49: Слабая связь
- 0-29: Сомнительно

Важно: ищи ТОЛЬКО cross-slice связи (сущности в разных слайсах). Не дублируй связи внутри одного слайса.

Ответь ТОЛЬКО JSON:
```json
[
  {{
    "source_entity_id": "entity-xxx",
    "target_entity_id": "entity-yyy",
    "relation_type": "has_total_resources",
    "explanation": "ЖМК (слайс 1) имеет общие ресурсы 94,5 млрд.т (слайс 3)",
    "confidence": 85,
    "evidence": "оцениваются в 94,5 млрд. т"
  }}
]
```"""


def _parse_cross_slice_response(response: str, entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parse cross-slice LLM response."""
    if not response:
        return []

    json_str = response.strip()
    if "```json" in json_str:
        json_str = json_str.split("```json")[1].split("```")[0].strip()
    elif "```" in json_str:
        json_str = json_str.split("```")[1].split("```")[0].strip()

    try:
        relations_raw = json.loads(json_str)
    except json.JSONDecodeError:
        import re
        match = re.search(r'\[.*\]', json_str, re.DOTALL)
        if match:
            try:
                relations_raw = json.loads(match.group(0))
            except json.JSONDecodeError:
                return []
        else:
            return []

    if not isinstance(relations_raw, list):
        return []

    entity_ids = {e.get("entity_id") for e in entities}
    entity_map = {e.get("entity_id"): e for e in entities}
    relations: list[dict[str, Any]] = []

    for rel in relations_raw:
        if not isinstance(rel, dict):
            continue
        source_id = rel.get("source_entity_id", "")
        target_id = rel.get("target_entity_id", "")
        if not source_id or not target_id:
            continue
        if source_id not in entity_ids or target_id not in entity_ids:
            continue

        confidence = rel.get("confidence", 50)
        try:
            confidence = int(confidence)
        except (ValueError, TypeError):
            confidence = 50
        confidence = max(0, min(100, confidence))

        src_ent = entity_map.get(source_id, {})
        tgt_ent = entity_map.get(target_id, {})

        relations.append({
            "source_entity_id": source_id,
            "target_entity_id": target_id,
            "relation_type": rel.get("relation_type", "associated_with"),
            "explanation": rel.get("explanation", ""),
            "confidence": confidence,
            "evidence_text": rel.get("evidence", ""),
            "extraction_method": "llm_cross_slice",
            "source_entity": src_ent,
            "target_entity": tgt_ent,
        })

    return relations
