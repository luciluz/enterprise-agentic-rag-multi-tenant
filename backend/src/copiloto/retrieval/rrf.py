"""Fusión de rankings heterogéneos mediante Reciprocal Rank Fusion (RRF) determinista."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FusedHit:
    """Resultado fusionado con su score RRF acumulado y el rank 1-based en cada canal."""

    chunk_id: int
    score: float
    ranks: dict[str, int]


def fuse(
    rankings: Mapping[str, Sequence[int]],
    *,
    k: int = 60,
    weights: Mapping[str, float] | None = None,
) -> list[FusedHit]:
    """Fusiona listas de chunk_ids por canal con RRF: Σ weight / (k + rank).

    Desempate determinista: menor rank mínimo alcanzado en cualquier canal y luego menor chunk_id.
    """
    if k <= 0:
        raise ValueError("El parámetro k de RRF debe ser mayor que 0")

    scores: dict[int, float] = {}
    ranks_by_chunk: dict[int, dict[str, int]] = {}

    for channel, chunk_ids in rankings.items():
        weight = float(weights.get(channel, 1.0)) if weights is not None else 1.0
        if weight <= 0.0:
            continue

        for idx, chunk_id in enumerate(chunk_ids):
            rank = idx + 1
            per_channel = ranks_by_chunk.setdefault(chunk_id, {})
            if channel in per_channel:
                # Si un canal repitiera un id, conservamos únicamente su mejor posición (1-based).
                continue
            per_channel[channel] = rank
            scores[chunk_id] = scores.get(chunk_id, 0.0) + weight * (1.0 / (k + rank))

    hits = [
        FusedHit(
            chunk_id=cid,
            score=score,
            ranks=ranks_by_chunk[cid],
        )
        for cid, score in scores.items()
    ]

    hits.sort(
        key=lambda h: (
            -round(h.score, 12),
            min(h.ranks.values()),
            h.chunk_id,
        )
    )
    return hits
