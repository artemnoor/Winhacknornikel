# Научный клубок — Modular Monolith (Group 1)

Модульный монолит на FastAPI. Группа 1 — **Фундамент документов**:
`documents → storage → parser → ocr → slicer`.

## Структура

```
nornikel_modular_monolith/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app: монтирует 5 роутеров, общая data-root
│   │   └── modules/
│   │       ├── documents/       # /api/v1/documents
│   │       ├── storage/         # /api/v1/storage
│   │       ├── parser/          # /api/v1/parser
│   │       ├── ocr/             # /api/v1/ocr
│   │       └── slicer/          # /api/v1/slicer
│   ├── tests/
│   │   ├── test_base_contract.py  # базовый контракт (health/status/mock/run) для всех 5
│   │   └── test_pipeline.py       # end-to-end: upload → storage → parse → ocr → slice
│   ├── requirements.txt         # базовые deps (без paddleocr)
│   ├── requirements-optional.txt # paddleocr (тяжёлый, опционально)
│   └── Dockerfile
├── frontend/
│   └── pipeline_tester.html     # ручной HTML-тест pipeline
├── docker-compose.yml
├── data/                        # shared storage root (создаётся автоматически)
└── README.md
```

## Запуск

### Через Docker (рекомендуется)

```bash
cd nornikel_modular_monolith
docker-compose up --build
```

Backend поднимется на `http://localhost:8000`.

### Локально (без Docker)

```bash
# Системные deps (Debian/Ubuntu):
sudo apt-get install -y tesseract-ocr tesseract-ocr-rus tesseract-ocr-eng libgl1

cd backend
pip install -r requirements.txt
# Опционально (тяжёлое, для paddle backend OCR):
# pip install -r requirements-optional.txt

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## Базовый контракт (для каждого модуля)

```
GET  /api/v1/{module}/health    # сервис жив
GET  /api/v1/{module}/status    # mock/partial/real, версия, зависимости, счётчики
GET  /api/v1/{module}/mock      # демо-ответ
POST /api/v1/{module}/run       # основная операция (с fallback на mock)
```

## Сквозной путь Group 1

```
upload (documents/upload)
  → storage/upload (связывает артефакт с document_id)
  → parser/parse-document (по document_id; source roots указывают на storage+documents)
  → ocr/run-document (с skip-text-pages оптимизацией)
  → slicer/slice-document (читает parser cache)
```

Все кеши лежат в одной общей `data/` директории:
- `data/documents/` — загруженные документы (метаданные + content.bin)
- `data/storage/` — артефакты (метаданные + content.bin)
- `data/parser/{document_id}/` — `summary.json`, `pages.jsonl`, `blocks.jsonl`, `tables.jsonl`, `images.jsonl`
- `data/ocr/{document_id}/` — `ocr.json`
- `data/slicer/{document_id}/` — `slicer.json` + общий `slice_index.json`

## Endpoints по модулям

### documents
- `GET  /api/v1/documents/health`
- `GET  /api/v1/documents/status`
- `GET  /api/v1/documents/mock`
- `POST /api/v1/documents/run`
- `POST /api/v1/documents/upload` (multipart: file, request_id?, metadata_json?, options_json?)
- `GET  /api/v1/documents` (list)
- `GET  /api/v1/documents/{document_id}` (detail)
- `GET  /api/v1/documents/{document_id}/status`

### storage
- `GET  /api/v1/storage/health`
- `GET  /api/v1/storage/status`
- `GET  /api/v1/storage/mock`
- `POST /api/v1/storage/run`
- `POST /api/v1/storage/upload` (multipart: file, document_id?, request_id?, metadata_json?, options_json?)
- `GET  /api/v1/storage/artifacts?document_id=...`
- `GET  /api/v1/storage/artifacts/{artifact_id}`
- `GET  /api/v1/storage/artifacts/{artifact_id}/download`

### parser
- `GET  /api/v1/parser/health`
- `GET  /api/v1/parser/status`
- `GET  /api/v1/parser/mock`
- `POST /api/v1/parser/run`
- `POST /api/v1/parser/parse-document` — **возвращает только summary** (без pages/blocks/tables/images inline)
- `GET  /api/v1/parser/documents/{document_id}/pages?limit=&offset=`
- `GET  /api/v1/parser/documents/{document_id}/blocks?limit=&offset=`
- `GET  /api/v1/parser/documents/{document_id}/tables?limit=&offset=`
- `GET  /api/v1/parser/documents/{document_id}/images?limit=&offset=`

### ocr
- `GET  /api/v1/ocr/health`
- `GET  /api/v1/ocr/status`
- `GET  /api/v1/ocr/mock`
- `POST /api/v1/ocr/run`
- `POST /api/v1/ocr/run-page` (одна страница)
- `POST /api/v1/ocr/run-document` (весь документ, с skip-text-pages)
- `GET  /api/v1/ocr/documents/{document_id}/ocr-blocks`

### slicer
- `GET  /api/v1/slicer/health`
- `GET  /api/v1/slicer/status`
- `GET  /api/v1/slicer/mock`
- `POST /api/v1/slicer/run`
- `POST /api/v1/slicer/slice-document`
- `GET  /api/v1/slicer/documents/{document_id}/slices`
- `GET  /api/v1/slicer/slices/{slice_id}`

## Оптимизации производительности

1. **Parser PDF**: `fitz.open(stream=content)` один раз, итерация по страницам через `document.load_page(i)`. `pdfplumber.open()` тоже один раз для таблиц. Table extraction в `ThreadPoolExecutor` с таймаутом `PARSER_TABLE_TIMEOUT_SECONDS` (по умолчанию 12с).
2. **Parser summary-only**: `parse-document` возвращает только `ParsedDocumentRecord` (counts + cache_paths + result_ids). Полные `pages/blocks/tables/images` — отдельными пагинируемыми endpoints, читаются из JSONL-файлов потоково.
3. **Parser XLSX**: `openpyxl.load_workbook(read_only=True)` + `iter_rows(values_only=True)` — потоковое чтение.
4. **OCR skip-text-pages** (новое): если `skip_text_pages=True` (по умолчанию), OCR читает `pages.jsonl` из parser cache и пропускает страницы, у которых `text_length ≥ skip_text_min_chars` (50). Если все страницы пропущены — возвращает статус `skipped` (не mock, не failed).
5. **OCR backend chain**: `auto` → paddle (PP-OCRv5) → tesseract → mock. PaddleOCR client кешируется через `@lru_cache(maxsize=4)`.
6. **Slicer**: читает только нужное — либо `blocks` напрямую из payload, либо из parser/ocr cache через `load_cached_payload`. Не грузит весь parsed JSON без необходимости.

## HTML-тест pipeline

Откройте в браузере:

```
http://localhost:8000/frontend/pipeline_tester.html
```

Выберите файл, нажмите «Проверить» для ping backend, затем «▶ Запустить pipeline».
Видите статусы 5 этапов и summary: document_id, artifact_id, страниц, blocks, OCR-blocks, slices.
Кнопки справа подгружают details (с жёстким limit, чтобы не зависать).

## Тесты

```bash
cd backend
pytest -q
```

Покрытие:
- `test_base_contract.py` — для каждого из 5 модулей: health, status, mock, run; системный /health; Swagger /docs + /openapi.json.
- `test_pipeline.py` — end-to-end: TXT-документ через всю цепочку; синтетический 2-страничный PDF через всю цепочку.

## Статусы модулей (после интеграции Group 1)

| Module | Status | Notes |
|---|---|---|
| documents | **real** | файловая персистентность, метаданные, checksum |
| storage | **real** | файловая персистентность, артефакты, download |
| parser | **real** | PyMuPDF + pdfplumber + python-docx + openpyxl |
| ocr | **real** (с fallback) | paddle → tesseract → mock; skip-text-pages оптимизация |
| slicer | **real** | rule-based + mock_ai fallback |

## Rollback plan

Каждый модуль изолирован. Для отката:
1. Удалить роутер модуля из `app/main.py`.
2. Удалить папку модуля из `app/modules/`.
3. Удалить соответствующую строку из `requirements.txt`.

Mock fallback сохранён во всех модулях: если real-зависимость не установлена (paddleocr, tesseract), `/run` вернёт mock-ответ вместо ошибки.

## Что дальше (Group 2)

Следующая группа — `term_normalization → entities → relations → confidence`.
Ждём подтверждения готовности Group 1 от пользователя.
