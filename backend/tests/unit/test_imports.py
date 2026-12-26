"""Cada módulo debe poder importarse primero, sin depender del orden (evita ciclos latentes)."""

from __future__ import annotations

import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "copiloto.cli",
        "copiloto.repositories.chunks",
        "copiloto.retrieval.hybrid",
        "copiloto.evals.retrieval_eval",
        "copiloto.services.seeding",
        "copiloto.services.sources",
        "copiloto.agent.grounding",
        "copiloto.agent.runner",
        "copiloto.agent.tools.submit_final_answer",
        "copiloto.domain.context",
        "copiloto.retrieval.embeddings",
        "copiloto.services.chat",
        "copiloto.api.app",
        "copiloto.api.schemas",
    ],
)
def test_module_imports_in_clean_interpreter(module: str) -> None:
    proc = subprocess.run(
        [sys.executable, "-c", f"import {module}"], capture_output=True, text=True, check=False
    )
    assert proc.returncode == 0, proc.stderr
