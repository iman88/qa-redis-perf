import json
import shutil
from pathlib import Path

import pytest

from benchmark.case import load_cases

FIXTURES = Path(__file__).parent / "fixtures"
RUN_2026_11_13 = FIXTURES / "run-2026-11-13"


@pytest.fixture(scope="session")
def cases():
    return load_cases()


@pytest.fixture(scope="session")
def golden() -> dict:
    """Checks produced by the pre-refactor code on the 2026-11-13 run, keyed by TC number (str)."""
    return json.loads((FIXTURES / "golden_checks.json").read_text(encoding="utf-8"))


@pytest.fixture
def results_dir(tmp_path, monkeypatch) -> Path:
    """An isolated RESULTS_DIR holding a copy of the 2026-11-13 run as results/run-2026-11-13/."""
    root = tmp_path / "results"
    shutil.copytree(RUN_2026_11_13, root / RUN_2026_11_13.name)
    monkeypatch.setenv("RESULTS_DIR", str(root))
    return root


def raw(name: str) -> str:
    return (FIXTURES / "raw" / name).read_text(encoding="utf-8")
