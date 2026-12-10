"""RAG-агент: Qdrant + ProxyAPI (OpenAI-совместимый шлюз).

Класс умеет:
  * хранить и искать векторы в Qdrant (эмбеддинги считаются через ProxyAPI);
  * отвечать на вопросы по найденным в векторной БД фрагментам (RAG);
  * читать URL-страницы: парсинг HTML -> чанки -> эмбеддинги -> Qdrant;
  * вызывать внешние API через функции, помеченные декоратором @tool.

Подключение к Telegram-боту здесь сознательно не реализовано:
агент предоставляется как удобный класс, интерфейс будет добавлен отдельно.

Запуск модулем (``python rag_agent.py``) выполняет тестовую проверку
подключения к векторной базе данных.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.documents import Document
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langchain_qdrant import QdrantVectorStore
from langchain_text_splitters import RecursiveCharacterTextSplitter
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams

DEFAULT_CHAT_MODEL = "openai/gpt-4o-mini"
DEFAULT_EMBEDDING_MODEL = "openai/text-embedding-3-small"
DEFAULT_EMBEDDING_DIM = 1536
DEFAULT_BASE_URL = "https://api.proxyapi.ru/v1"

SYSTEM_PROMPT = (
    "Ты — умный ассистент с долговременной памятью. "
    "Для ответа на вопросы пользователя используй инструмент search_knowledge_base: "
    "найденные фрагменты — это память ассистента, опирайся на них и упоминай источник. "
    "Если во фрагментах нет ответа, честно скажи об этом и предложи добавить нужную страницу. "
    "Для вопросов про внешний мир используй соответствующие инструменты API. "
    "Отвечай на русском языке."
)


class RAGAgent:
    """RAG-агент с векторной памятью в Qdrant и инструментами для внешних API."""

    def __init__(self, *, verbose_tools: bool = False) -> None:
        load_dotenv()
        self.verbose_tools = verbose_tools
        # Настройки внешних API-запросов
        self.api_timeout: int = int(os.getenv("API_TIMEOUT", "15"))
        self.api_max_retries: int = int(os.getenv("API_MAX_RETRIES", "3"))

        # --- ProxyAPI: OpenAI-совместимый шлюз ---
        self.api_key: str = os.getenv("PROXYAPI_API_KEY", "")
        self.base_url: str = os.getenv("PROXYAPI_BASE_URL", DEFAULT_BASE_URL)
        self.chat_model_name: str = os.getenv("OPENAI_CHAT_MODEL", DEFAULT_CHAT_MODEL)
        self.embedding_model_name: str = os.getenv(
            "OPENAI_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL
        )
        self.embedding_dim: int = int(
            os.getenv("OPENAI_EMBEDDING_DIM", DEFAULT_EMBEDDING_DIM)
        )
        if not self.api_key:
            raise RuntimeError(
                "Не задан PROXYAPI_API_KEY. Скопируйте .env.example в .env "
                "и укажите ключ из личного кабинета ProxyAPI."
            )

        # --- Qdrant: векторное хранилище ---
        self.qdrant_url: str = os.getenv("QDRANT_URL", "").strip()
        self.qdrant_api_key: str = os.getenv("QDRANT_API_KEY", "").strip()
        self.collection_name: str = os.getenv("QDRANT_COLLECTION", "assistant_memory")
        self.local_path: str = os.getenv("QDRANT_LOCAL_PATH", "./qdrant_storage")

        self.embeddings = OpenAIEmbeddings(
            model=self.embedding_model_name,
            api_key=self.api_key,
            base_url=self.base_url,
            dimensions=self.embedding_dim,
            check_embedding_ctx_length=False,
        )
        self.chat_model = ChatOpenAI(
            model=self.chat_model_name,
            api_key=self.api_key,
            base_url=self.base_url,
            temperature=0.2,
        )

        self.client = self._connect_qdrant()
        self._ensure_collection()
        # validate_embeddings=False: размерность уже задана при создании коллекции,
        # поэтому не тратим лишний запрос эмбеддингов только на валидацию.
        self.vector_store = QdrantVectorStore(
            client=self.client,
            collection_name=self.collection_name,
            embedding=self.embeddings,
            validate_embeddings=False,
            validate_collection_config=False,
        )
        self.text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=1000,
            chunk_overlap=150,
            separators=["\n\n", "\n", ". ", " ", ""],
        )
        self.tools = self._build_tools()
        self.agent = create_agent(
            model=self.chat_model,
            tools=self.tools,
            system_prompt=SYSTEM_PROMPT,
        )

    # ------------------------------------------------------------------ #
    # Подключение и инфраструктура
    # ------------------------------------------------------------------ #
    def _connect_qdrant(self) -> QdrantClient:
        """Открывает подключение к Qdrant: серверное (URL) или локальное (файлы)."""
        if self.qdrant_url:
            return QdrantClient(url=self.qdrant_url, api_key=self.qdrant_api_key or None)
        os.makedirs(self.local_path, exist_ok=True)
        return QdrantClient(path=self.local_path)

    def _ensure_collection(self) -> None:
        """Создаёт коллекцию нужной размерности, если её ещё нет."""
        if self.client.collection_exists(self.collection_name):
            return
        # Размерность вектора берём из переменной окружения, чтобы не делать
        # лишний платный запрос эмбеддингов на этапе инициализации.
        self.client.create_collection(
            collection_name=self.collection_name,
            vectors_config=VectorParams(size=self.embedding_dim, distance=Distance.COSINE),
        )

    @property
    def documents_count(self) -> int:
        """Сколько чанков сейчас хранится в векторной базе."""
        return self.client.count(self.collection_name).count

    # ------------------------------------------------------------------ #
    # Работа с памятью
    # ------------------------------------------------------------------ #
    def add_texts(self, texts: list[str], *, source: str = "manual") -> int:
        """Добавляет готовые тексты в векторную базу. Возвращает число чанков."""
        documents = [
            Document(page_content=text, metadata={"source": source})
            for text in texts
            if text.strip()
        ]
        if not documents:
            return 0
        self.vector_store.add_documents(documents)
        return len(documents)

    def _fetch_html(self, url: str, *, timeout: int = 30) -> str:
        """Загружает HTML-страницу по URL."""
        response = requests.get(
            url,
            timeout=timeout,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
                ),
                "Accept-Language": "ru,en;q=0.9",
            },
        )
        response.raise_for_status()
        return response.text

    def _split_html(self, html: str, *, url: str) -> list[Document]:
        """Извлекает текст страницы и разбивает его на чанки с метаданными."""
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "svg"]):
            tag.decompose()

        title = (soup.title.get_text(strip=True) if soup.title else "") or url
        text = " ".join(soup.get_text(" ").split())
        chunks = self.text_splitter.split_text(text)
        return [
            Document(
                page_content=chunk,
                metadata={
                    "source": url,
                    "title": title,
                    "chunk": index,
                    "total_chunks": len(chunks),
                },
            )
            for index, chunk in enumerate(chunks)
        ]

    def preview_url(self, url: str, *, timeout: int = 30) -> list[Document]:
        """Парсит URL и возвращает чанки БЕЗ записи в векторную базу.

        Удобно для проверки, что страница корректно скачивается и делится на
        фрагменты, прежде чем тратить токены на эмбеддинги.
        """
        html = self._fetch_html(url, timeout=timeout)
        return self._split_html(html, url=url)

    def add_url(self, url: str, *, timeout: int = 30) -> int:
        """Парсит страницу, режет на чанки, сохраняет эмбеддинги в Qdrant.

        Шаги: скачать HTML -> извлечь текст -> разбить на чанки ->
        посчитать эмбеддинги -> записать в векторную базу.
        Возвращает число сохранённых чанков.
        """
        html = self._fetch_html(url, timeout=timeout)
        documents = self._split_html(html, url=url)
        if not documents:
            return 0
        self.vector_store.add_documents(documents)
        return len(documents)

    def search(self, query: str, *, k: int = 4) -> list[Document]:
        """Ищет релевантные чанки в векторной базе."""
        return self.vector_store.similarity_search(query, k=k)

    def ask(self, question: str) -> str:
        """Отвечает на вопрос, давая агенту инструменты (поиск по памяти и API)."""
        result = self.agent.invoke({"messages": [{"role": "user", "content": question}]})
        messages = result["messages"] if isinstance(result, dict) else result.value
        for message in reversed(messages):
            content = getattr(message, "content", None)
            if isinstance(content, str) and content.strip():
                return content
        return "Не удалось получить ответ модели."

    def remember_about_user(self, fact: str) -> int:
        """Сохраняет факт о пользователе в векторную память (эвристика вызова — в интерфейсе)."""
        return self.add_texts([fact], source="user_memory")

    # ------------------------------------------------------------------ #
    # Инструменты агента (@tool)
    # ------------------------------------------------------------------ #
    def _build_tools(self) -> list[Any]:
        agent = self

        @tool
        def search_knowledge_base(query: str) -> str:
            """Ищет в векторной памяти ассистента. Аргумент query — вопрос или тема поиска."""
            found = agent.search(query)
            if not found:
                return "В векторной базе ничего не найдено."
            parts = []
            for document in found:
                source = document.metadata.get("source", "unknown")
                parts.append(f"[{source}] {document.page_content}")
            return "\n\n".join(parts)

        @tool
        def get_random_cat_fact() -> str:
            """Возвращает случайный факт о кошках через открытое API catfact.ninja."""
            url = "https://catfact.ninja/fact"
            if agent.verbose_tools:
                print(f"[tool] GET {url}")
            last_error = ""
            for attempt in range(1, agent.api_max_retries + 1):
                try:
                    response = requests.get(
                        url,
                        timeout=agent.api_timeout,
                        headers={"Accept": "application/json"},
                    )
                    response.raise_for_status()
                    payload = response.json()
                    fact = str(payload.get("fact", "")).strip()
                    if fact:
                        return fact
                    last_error = "API вернуло пустой ответ."
                except (requests.RequestException, ValueError) as error:
                    last_error = f"{type(error).__name__}: {error}"
                    if agent.verbose_tools:
                        print(f"[tool] попытка {attempt}/{agent.api_max_retries} не удалась: {last_error}")
            return f"Не удалось получить факт о кошках: {last_error}"

        return [search_knowledge_base, get_random_cat_fact]

    def fetch_cat_fact(self) -> str:
        """Прямой вызов инструмента get_random_cat_fact() без обращения к LLM."""
        cat_fact_tool = next(t for t in self.tools if t.name == "get_random_cat_fact")
        return cat_fact_tool.invoke({})

    # ------------------------------------------------------------------ #
    # Тестовая проверка подключения
    # ------------------------------------------------------------------ #
    def check_connection(self) -> dict[str, Any]:
        """Проверяет связку Qdrant + ProxyAPI: эмбеддинг запроса и поиск в БД."""
        report: dict[str, Any] = {
            "chat_model": self.chat_model_name,
            "embedding_model": self.embedding_model_name,
            "base_url": self.base_url,
            "qdrant": self.qdrant_url or f"local:{self.local_path}",
            "collection": self.collection_name,
        }

        vector = self.embeddings.embed_query("test: проверка подключения к векторной базе")
        report["embedding_dim"] = len(vector)

        report["documents_in_store"] = self.documents_count

        found = self.search("Что такое RAG и зачем нужна векторная база данных?", k=3)
        report["search_returned_chunks"] = len(found)
        report["qdrant_ok"] = True
        report["proxyapi_ok"] = len(vector) == self.embedding_dim
        return report


if __name__ == "__main__":
    arguments = os.sys.argv[1:]
    agent = RAGAgent()

    # Проверка п.3 не требует ProxyAPI: это открытое API, обращающееся в сеть напрямую.
    if "--api" in arguments:
        print("=== Тест API-запроса (случайный факт о кошках) ===")
        print(agent.fetch_cat_fact())
    else:
        print("=== Тестовая проверка подключения RAG-агента ===")
        for name, value in agent.check_connection().items():
            print(f"{name}: {value}")

    # Точка входа проверяет доступность LLM только при явном запросе:
    # python rag_agent.py --llm
    if "--llm" in arguments:
        print("\n=== Тестовый вопрос агенту ===")
        print(agent.ask("Что такое RAG? Отвечай кратко."))
