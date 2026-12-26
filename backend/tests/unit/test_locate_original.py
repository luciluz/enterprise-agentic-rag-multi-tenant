"""La ruta de un original sobrevive al cambio entre el host y el contenedor."""

from __future__ import annotations

from pathlib import Path

from copiloto.ingestion.pipeline import locate_original


def test_existing_path_is_used_as_is(tmp_path: Path) -> None:
    stored = tmp_path / "ws" / "doc.pdf"
    stored.parent.mkdir()
    stored.write_bytes(b"x")

    assert locate_original(str(stored), tmp_path / "otra") == stored


def test_path_from_another_root_is_rebased_on_uploads_dir(tmp_path: Path) -> None:
    stored = tmp_path / "ws" / "doc.pdf"
    stored.parent.mkdir()
    stored.write_bytes(b"x")

    assert locate_original("/no-existe/data/uploads/ws/doc.pdf", tmp_path) == stored


def test_without_uploads_dir_the_path_is_unchanged() -> None:
    assert locate_original("/no-existe/ws/doc.pdf", None) == Path("/no-existe/ws/doc.pdf")
