# Научный клубок

Монорепозиторий с двумя частями:

- `src/` - фронтенд на Next.js
- `nornikel_modular_monolith/backend/` - FastAPI backend с pipeline для документов

## Что здесь есть

- загрузка документов
- проксирование запросов к backend через `/api/proxy/*`
- чат с RAG-контекстом
- просмотр фактов, сущностей, источников и противоречий

## Быстрый старт через Docker

Это самый простой способ запустить весь проект локально.

```bash
docker compose up --build
```

После старта:

- фронтенд: [http://localhost:3000](http://localhost:3000)
- backend: [http://localhost:8000](http://localhost:8000)
- Swagger backend: [http://localhost:8000/docs](http://localhost:8000/docs)

Для быстрой пересборки можно запускать конкретный сервис:

```bash
docker compose up --build frontend
```

При стандартной конфигурации backend всё равно поднимется как зависимость.

## Как это устроено

```mermaid
flowchart LR
  Browser["Браузер"] --> Frontend["Next.js frontend :3000"]
  Frontend --> Proxy["/api/proxy/*"]
  Frontend --> Chat["/api/chat"]
  Proxy --> Backend["FastAPI backend :8000"]
  Chat --> Backend
  Backend --> Data["nornikel_modular_monolith/data"]
```

- Фронтенд ходит в backend через `BACKEND_URL`
- В Docker `BACKEND_URL` указывает на сервис `backend`
- Локально по умолчанию используется `http://127.0.0.1:8000`

## Локальный запуск без Docker

1. Установите зависимости:

```bash
npm ci
```

2. Запустите frontend:

```bash
npm run dev
```

3. Отдельно поднимите backend:

```bash
cd nornikel_modular_monolith/backend
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## Продакшн-сборка локально

```bash
npm run build
npm run start
```

## Переменные окружения

### Frontend

| Variable | Назначение | Пример |
|---|---|---|
| `BACKEND_URL` | Адрес FastAPI backend для proxy и чата | `http://127.0.0.1:8000` |
| `BACKEND_MANAGED_EXTERNALLY` | Отключает автостарт backend из UI | `1` |
| `YANDEX_API_KEY` | Ключ для fallback LLM | `...` |
| `YANDEX_FOLDER_ID` | Folder ID для Yandex GPT | `...` |

### Backend

| Variable | Назначение | Пример |
|---|---|---|
| `MONOLITH_DATA_DIR` | Директория с данными и кэшем | `/app/data` |
| `USE_REAL_DOCUMENTS` | Включить real documents-модуль | `1` |
| `USE_REAL_STORAGE` | Включить real storage-модуль | `1` |
| `USE_REAL_PARSER` | Включить real parser-модуль | `1` |
| `USE_REAL_OCR` | Включить real OCR-модуль | `1` |
| `USE_REAL_SLICER` | Включить real slicer-модуль | `1` |
| `OCR_BACKEND` | Предпочтительный OCR backend | `auto` |
| `OCR_LANG` | Языки OCR | `rus+eng` |
| `OCR_VERSION` | Версия OCR | `PP-OCRv5` |

## Полезные команды

```bash
npm run lint
docker compose logs -f frontend
docker compose logs -f backend
docker compose restart backend
```

## Важные замечания

- Кнопка restart backend удобна в локальном режиме, где backend запускается как отдельный процесс.
- В Docker backend управляется `docker compose`, поэтому для перезапуска лучше использовать `docker compose restart backend`.
- Файлы `.env` и `.env.local` не должны попадать в образ, поэтому для Docker переменные лучше задавать через окружение или `env_file`.
