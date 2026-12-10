# Инструкция: проверка п.2 (обработка URL)

Домашнее задание, п.2: **парсинг страницы → чанки → эмбеддинги → векторная база.**

Проверка делится на два уровня:

* **Уровень A — без ключей и серверов**: доказывает, что скачивание, очистка
  HTML и разбиение на чанки работают.
* **Уровень B — полный цикл**: добавление страницы в Qdrant через эмбеддинги
  ProxyAPI и поиск по сохранённым чанкам.

---

## Уровень A. Парсинг и чанкинг (без ключей и серверов)

Работает при заглушке ключа и в локальном режиме Qdrant, сеть нужна только
для самой проверяемой страницы.

```powershell
# из корня проекта
Rename-Item .env .env.bak
$env:PROXYAPI_API_KEY='sk-dummy'
$env:QDRANT_LOCAL_PATH="$env:TEMP\rag_check"

.\venv\Scripts\python.exe -c "from rag_agent import RAGAgent; a=RAGAgent(); d=a.preview_url('https://proxyapi.ru/models/openai'); print('chunks:', len(d)); print('sizes:', [len(x.page_content) for x in d[:8]]); print('title:', d[0].metadata['title'])"

Remove-Item -Recurse -Force "$env:TEMP\rag_check"
Rename-Item .env.bak .env
```

Ожидаемый результат (ориентир):

```text
chunks: 15
sizes: [1000, 994, 996, 998, 994, 998, 999, 999]
title: OpenAI API в России: ключ и оплата в рублях без VPN — ProxyAPI
```

Что это подтверждает: страница скачана, теги-«мусор» удалены, текст разбит на
чанки ~1000 символов, метаданные (`source`, `title`, `chunk`, `total_chunks`)
заполнены.

---

## Уровень B. Полный цикл: запись в Qdrant и поиск

### Шаг 1. Переменные окружения

В файле `.env` должны быть:

```ini
PROXYAPI_API_KEY=sk-you…-key          # ключ из console.proxyapi.ru
```

Выберите режим хранилища:

**Вариант 1 — локальные файлы (проще всего).** Очистите `QDRANT_URL`
(данные попадут в `./qdrant_storage`):

```powershell
((Get-Content .env) -replace '^QDRANT_URL=.*', 'QDRANT_URL=') | Set-Content .env
```

**Вариант 2 — сервер Qdrant.** Оставьте `QDRANT_URL=http://localhost:6333`
и запустите сервер:

```powershell
docker run -p 6333:6333 qdrant/qdrant
```

### Шаг 2. Тест подключения (п.1, бонусом)

```powershell
.\venv\Scripts\python.exe rag_agent.py
```

Ожидаемый результат:

```text
=== Тестовая проверка подключения RAG-агента ===
chat_model: openai/gpt-4o-mini
embedding_model: openai/text-embedding-3-small
base_url: https://api.proxyapi.ru/v1
qdrant: local:./qdrant_storage        # или http://localhost:6333
collection: assistant_memory
embedding_dim: 1536
documents_in_store: 0                  # до добавления страниц
search_returned_chunks: 0              # база пуста — это нормально
qdrant_ok: True
proxyapi_ok: True                      # эмбеддинг 1536-мерный получен от ProxyAPI
```

### Шаг 3. Добавление URL в векторную базу (суть п.2)

```powershell
.\venv\Scripts\python.exe -c "from rag_agent import RAGAgent; a=RAGAgent(); n=a.add_url('https://proxyapi.ru/models/openai'); print('сохранено чанков:', n); print('всего в базе:', a.documents_count)"
```

Ожидаемый результат:

```text
сохранено чанков: 15
всего в базе: 15
```

Это и есть п.2: содержимое страницы разбито на чанки, каждый чанк превращён
в эмбеддинг и сохранён в векторную базу.

### Шаг 4. Проверка, что чанки реально ищутся

```powershell
.\venv\Scripts\python.exe -c "from rag_agent import RAGAgent; a=RAGAgent(); [print('---', d.metadata['source'], '|', d.page_content[:120]) for d in a.search('базовый адрес и ключ OpenAI через ProxyAPI', k=3)]"
```

Ожидаемый результат: 3 найденных чанка с текстом про `https://api.proxyapi.ru/v1`,
ключи API и формат моделей `vendor/name`.

### Шаг 5. Ответ агента по добавленной странице (опционально)

```powershell
.\venv\Scripts\python.exe -c "from rag_agent import RAGAgent; a=RAGAgent(); print(a.ask('Какой базовый адрес нужно указать в SDK для ProxyAPI?'))"
```

Ожидаемый результат: агент вызывает инструмент `search_knowledge_base`
и отвечает, что базовый адрес — `https://api.proxyapi.ru/v1`.

---

## Критерии сдачи п.2

| # | Что проверяем | Команда | Успех |
| - | ------------- | ------- | ----- |
| 1 | Парсинг + чанкинг | Уровень A | `chunks > 1`, размеры ~1000 |
| 2 | Эмбеддинги через ProxyAPI | Шаг 2 | `proxyapi_ok: True`, `embedding_dim: 1536` |
| 3 | Сохранение в Qdrant | Шаг 3 | `сохранено чанков: N`, `всего в базе: N` |
| 4 | Поиск по сохранённому | Шаг 4 | найдены чанки с текстом страницы |
| 5 | Ответ по памяти | Шаг 5 | агент нашёл ответ через инструмент |

## Частые проблемы

* **401 от ProxyAPI** — нет/неверный `PROXYAPI_API_KEY` или нулевой баланс.
* **Connection refused к localhost:6333** — не запущен сервер Qdrant:
  поднимите Docker-контейнер или очистите `QDRANT_URL` (локальный режим).
* **403/429 при скачивании страницы** — сайт блокирует ботов
  (например, Википедия). Возьмите другую страницу или откройте её в браузере
  и сохраните локально.
* **`ImportError: sys.meta_path is None ...`** в самом конце вывода —
  безобидное сообщение Qdrant при завершении интерпретатора, на результат не влияет.
