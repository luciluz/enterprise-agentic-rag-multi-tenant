"""Tests unitarios para la fusión Reciprocal Rank Fusion (RRF)."""

from __future__ import annotations

import pytest

from copiloto.retrieval.rrf import fuse


def test_rrf_known_hand_calculated_ranking() -> None:
    """Verifica el orden y los scores exactos sobre un caso calculado a mano (k=60)."""
    rankings = {
        "semantic": [10, 20, 30],
        "lexical": [20, 40, 10],
    }

    hits = fuse(rankings, k=60)

    # chunk 20: 1/62 + 1/61 = 0.03252247488...
    # chunk 10: 1/61 + 1/63 = 0.03226645849...
    # chunk 40: 1/62        = 0.01612903225...
    # chunk 30: 1/63        = 0.01587301587...
    assert [h.chunk_id for h in hits] == [20, 10, 40, 30]
    assert hits[0].score == pytest.approx(1.0 / 62.0 + 1.0 / 61.0)
    assert hits[0].ranks == {"semantic": 2, "lexical": 1}
    assert hits[1].score == pytest.approx(1.0 / 61.0 + 1.0 / 63.0)
    assert hits[1].ranks == {"semantic": 1, "lexical": 3}


def test_rrf_deterministic_tie_breaking_by_min_rank_then_chunk_id() -> None:
    """Ante empate exacto de score, gana el menor rank mínimo y después el menor chunk_id."""
    # Con k=10:
    # - chunk 99 está #1 en c2 (peso 1.0) => score = 1.0 / (10 + 1) = 1/11, min_rank = 1
    # - chunk 10 está #12 en c1 (peso 2.0) => score = 2.0 / (10 + 12) = 2/22 = 1/11, min_rank = 12
    # - chunk 50 está #1 en c3 (peso 1.0) => score = 1.0 / (10 + 1) = 1/11, min_rank = 1
    c1_list = [1000 + i for i in range(11)] + [10]
    rankings = {
        "c1": c1_list,
        "c2": [99],
        "c3": [50],
    }
    weights = {"c1": 2.0, "c2": 1.0, "c3": 1.0}

    hits = fuse(rankings, k=10, weights=weights)
    tied = [h for h in hits if h.chunk_id in {10, 50, 99}]

    assert len(tied) == 3
    assert tied[0].score == pytest.approx(1.0 / 11.0)
    assert tied[1].score == pytest.approx(1.0 / 11.0)
    assert tied[2].score == pytest.approx(1.0 / 11.0)
    # 50 y 99 empatan en min_rank=1 (50 < 99 gana por chunk_id), y ambos superan a 10 (min_rank=12)
    assert [h.chunk_id for h in tied] == [50, 99, 10]


def test_rrf_weights_empty_channels_and_single_channel_ids() -> None:
    """El peso 1.5 del canal code prioriza el match exacto y canales vacíos no fallan."""
    rankings = {
        "semantic": [101, 102],
        "lexical": [],
        "code": [555],
    }
    weights = {"semantic": 1.0, "lexical": 1.0, "code": 1.5}

    hits = fuse(rankings, k=60, weights=weights)
    assert [h.chunk_id for h in hits] == [555, 101, 102]
    assert hits[0].ranks == {"code": 1}
    assert hits[1].ranks == {"semantic": 1}

    assert fuse({"semantic": [], "lexical": []}) == []
    assert fuse({}) == []
