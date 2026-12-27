"""Tests unitarios de plantillas y validación de manifiestos de workspace."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from copiloto.services.workspaces import ROLE_TEMPLATES, WorkspaceManifest


def _manifest(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "slug": "empresa-demo",
        "name": "Empresa Demo",
        "roles": [
            {"key": "operador", "label": "Operador", "rank": 1},
            {"key": "direccion", "label": "Dirección", "rank": 2, "can_manage_kb": True},
        ],
    }
    return {**base, **overrides}


def test_templates_match_plan_roles_and_have_one_admin() -> None:
    """Cada plantilla define los roles esperados y un único administrador."""
    keys = {name: [r.key for r in roles] for name, roles in ROLE_TEMPLATES.items()}
    assert keys == {
        "comercial": ["vendedor", "supervisor", "direccion"],
        "salud": ["recepcion", "profesional", "direccion_rrhh"],
        "generica": ["operador", "supervisor", "direccion"],
    }
    assert all(sum(r.can_manage_kb for r in roles) == 1 for roles in ROLE_TEMPLATES.values())


def test_manifest_exposes_admin_role() -> None:
    assert WorkspaceManifest.model_validate(_manifest()).admin_role == "direccion"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"roles": [{"key": "operador", "label": "O", "rank": 1}]}, "can_manage_kb"),
        (
            {"roles": [{"key": "a_b", "label": "A", "rank": 1, "can_manage_kb": True}] * 2},
            "repetidas",
        ),
        ({"suggested_questions": [{"role": "nadie", "tag": "x", "text": "¿?"}]}, "inexistentes"),
        ({"desconocido": 1}, "Extra inputs"),
    ],
)
def test_manifest_rejects_invalid_configurations(overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        WorkspaceManifest.model_validate(_manifest(**overrides))
