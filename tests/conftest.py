"""Shared offline fixtures for the jobhunt test suite."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

_EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def examples_dir() -> Path:
    """Return the read-only path to the fictional Star Wars examples dataset."""
    return _EXAMPLES_DIR


@pytest.fixture
def examples_copy(tmp_path: Path) -> Path:
    """Return a writable temporary copy of the fictional Star Wars examples dataset."""
    dest = tmp_path / "data"
    shutil.copytree(_EXAMPLES_DIR, dest)
    return dest
