"""Implementaciones de Embedder: GeminiEmbedder (768d + L2), CachedEmbedder y FakeEmbedder."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import OrderedDict
from collections.abc import Sequence

from google import genai
from google.genai import types

from copiloto.llm.errors import LLMError, LLMRequestError
from copiloto.llm.protocol import Embedder
from copiloto.llm.rate_limit import AsyncTokenBucket
from copiloto.llm.retry import RetryPolicy, execute_with_retry
from copiloto.repositories.embedding_cache import EmbeddingCacheRepository
from copiloto.settings import Settings

__all__ = [
    "CachedEmbedder",
    "Embedder",
    "FakeEmbedder",
    "GeminiEmbedder",
    "build_embedder",
    "l2_normalize",
]

_DOC_TASK = "RETRIEVAL_DOCUMENT"
_QUERY_TASK = "RETRIEVAL_QUERY"


def l2_normalize(values: Sequence[float]) -> list[float]:
    """Normaliza un vector a norma euclídea unitaria (L2 = 1)."""
    norm_sq = sum(float(v) * float(v) for v in values)
    if norm_sq <= 0.0:
        return [0.0 for _ in values]
    inv_norm = 1.0 / math.sqrt(norm_sq)
    return [float(v) * inv_norm for v in values]


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _strip_accents_lower(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


class FakeEmbedder:
    """Embedder determinista offline por feature hashing de n-gramas de caracteres (3 a 5)."""

    def __init__(self, dim: int = 768, model_id: str = "fake-embedding-768") -> None:
        if dim <= 0:
            raise ValueError("dim debe ser mayor que 0")
        self.dim = dim
        self.model_id = model_id
        self.document_calls: int = 0
        self.query_calls: int = 0

    def _hash_text(self, text: str) -> list[float]:
        normalized = re.sub(r"\s+", " ", _strip_accents_lower(text)).strip()
        vec = [0.0] * self.dim
        if not normalized:
            vec[0] = 1.0
            return vec

        padded = f" {normalized} "
        features: list[str] = []
        for n in (3, 4, 5):
            if len(padded) >= n:
                features.extend(padded[i : i + n] for i in range(len(padded) - n + 1))

        # Sumamos también tokens completos con mayor peso para reforzar coincidencias exactas
        for token in re.findall(r"[a-z0-9-]+", normalized):
            features.append(f"tok:{token}")

        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            weight = 2.0 if feat.startswith("tok:") else 1.0
            vec[bucket] += sign * weight

        out = l2_normalize(vec)
        if all(v == 0.0 for v in out):
            out[0] = 1.0
        return out

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Calcula embeddings deterministas para un lote de documentos."""
        self.document_calls += 1
        return [self._hash_text(t) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        """Calcula el embedding determinista de una consulta."""
        self.query_calls += 1
        return self._hash_text(text)


class GeminiEmbedder:
    """Cliente de embeddings con batching, rate limit, retry y normalización L2."""

    def __init__(
        self,
        api_key: str,
        *,
        model_id: str = "gemini-embedding-001",
        dim: int = 768,
        batch_size: int = 100,
        rate_limiter: AsyncTokenBucket | None = None,
        retry_policy: RetryPolicy | None = None,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Se requiere GEMINI_API_KEY para usar GeminiEmbedder")
        self.model_id = model_id
        self.dim = dim
        self._batch_size = max(1, batch_size)
        self._client = genai.Client(api_key=api_key)
        self._rate_limiter = rate_limiter
        self._retry_policy = retry_policy or RetryPolicy()

    async def _embed_batch(self, batch: Sequence[str], task_type: str) -> list[list[float]]:
        if not batch:
            return []

        async def _call() -> list[list[float]]:
            if self._rate_limiter is not None:
                await self._rate_limiter.acquire()
            contents_payload = [types.Content(parts=[types.Part.from_text(text=t)]) for t in batch]
            resp = await self._client.aio.models.embed_content(
                model=self.model_id,
                contents=contents_payload,
                config=types.EmbedContentConfig(
                    task_type=task_type,
                    output_dimensionality=self.dim,
                ),
            )
            if not resp.embeddings or len(resp.embeddings) != len(batch):
                raise LLMError("La respuesta de embeddings de Gemini llegó vacía o incompleta")

            vectors: list[list[float]] = []
            for item in resp.embeddings:
                if not item.values:
                    raise LLMError("Gemini devolvió un embedding sin valores numéricos")
                vectors.append(l2_normalize(item.values))
            return vectors

        return await execute_with_retry(_call, self._retry_policy)

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Calcula embeddings en lotes de tamaño EMBED_BATCH_SIZE."""
        results: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            results.extend(await self._embed_batch(batch, _DOC_TASK))
        return results

    async def embed_query(self, text: str) -> list[float]:
        """Calcula el embedding de una consulta individual."""
        vectors = await self._embed_batch([text], _QUERY_TASK)
        return vectors[0]


class CachedEmbedder:
    """Decorador que consulta y persiste embeddings en PostgreSQL + LRU en memoria para queries."""

    def __init__(
        self,
        inner: Embedder,
        cache_repo: EmbeddingCacheRepository,
        *,
        query_lru_size: int = 256,
    ) -> None:
        self._inner = inner
        self._cache = cache_repo
        self._lru_max = max(1, query_lru_size)
        self._query_lru: OrderedDict[str, list[float]] = OrderedDict()

    @property
    def model_id(self) -> str:
        return self._inner.model_id

    @property
    def dim(self) -> int:
        return self._inner.dim

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Usa embedding_cache e invoca al embedder interno únicamente por los faltantes."""
        if not texts:
            return []

        hashes = [_sha256_text(t) for t in texts]
        cached = await self._cache.get_many(
            hashes,
            model=self.model_id,
            dim=self.dim,
            task_type=_DOC_TASK,
        )

        missing_by_hash: OrderedDict[str, str] = OrderedDict()
        for sha, text in zip(hashes, texts, strict=True):
            if sha not in cached and sha not in missing_by_hash:
                missing_by_hash[sha] = text

        if missing_by_hash:
            missing_shas = list(missing_by_hash.keys())
            missing_texts = list(missing_by_hash.values())
            computed = await self._inner.embed_documents(missing_texts)
            new_entries = dict(zip(missing_shas, computed, strict=True))
            await self._cache.put_many(
                new_entries,
                model=self.model_id,
                dim=self.dim,
                task_type=_DOC_TASK,
            )
            cached.update(new_entries)

        return [cached[sha] for sha in hashes]

    async def embed_query(self, text: str) -> list[float]:
        """Consulta primero el cache LRU en memoria, luego PostgreSQL y finalmente el proveedor."""
        sha = _sha256_text(text)
        if sha in self._query_lru:
            self._query_lru.move_to_end(sha)
            return self._query_lru[sha]

        db_hits = await self._cache.get_many(
            [sha],
            model=self.model_id,
            dim=self.dim,
            task_type=_QUERY_TASK,
        )
        if sha in db_hits:
            vec = db_hits[sha]
        else:
            vec = await self._inner.embed_query(text)
            await self._cache.put_many(
                {sha: vec},
                model=self.model_id,
                dim=self.dim,
                task_type=_QUERY_TASK,
            )

        self._query_lru[sha] = vec
        if len(self._query_lru) > self._lru_max:
            self._query_lru.popitem(last=False)
        return vec


def build_embedder(settings: Settings, cache_repo: EmbeddingCacheRepository) -> Embedder:
    """Compone el embedder de Gemini con cache y rate limit propios."""
    if settings.gemini_api_key is None:
        raise LLMRequestError("Falta GEMINI_API_KEY en el entorno o .env.")
    gemini = GeminiEmbedder(
        api_key=settings.gemini_api_key.get_secret_value(),
        model_id=settings.gemini_embed_model,
        dim=768,
        batch_size=settings.embed_batch_size,
        rate_limiter=AsyncTokenBucket(settings.embed_rpm),
    )
    return CachedEmbedder(gemini, cache_repo)
