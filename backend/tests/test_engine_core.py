"""The ENGINE_CORE switch and its fallback to the Python search."""
import pytest

from app.models.engine import GameEngine
from app.models.types import Country
from app.services import analysis_engine as ae
from app.services import engine_core


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    ae._CACHE.clear()
    monkeypatch.setattr(engine_core, "_HELPER", engine_core._Helper())
    yield
    ae._CACHE.clear()


@pytest.mark.parametrize("value,judge,bots", [
    (None, False, False), ("python", False, False), ("judge", True, False), ("all", True, True),
    ("ALL ", True, True), ("rust", False, False),   # unknown values mean Python
])
def test_modes(monkeypatch, value, judge, bots):
    if value is None:
        monkeypatch.delenv("ENGINE_CORE", raising=False)
    else:
        monkeypatch.setenv("ENGINE_CORE", value)
    assert engine_core.wanted(judge=True) is judge
    assert engine_core.wanted(judge=False) is bots


def test_missing_core_falls_back_to_python(monkeypatch, tmp_path):
    monkeypatch.setenv("ENGINE_CORE", "all")
    monkeypatch.setenv("ENGINE_CORE_BIN", str(tmp_path / "missing"))
    result = ae.analyze_position(GameEngine(Country.NORMAL, Country.UK), 2, 5.0, multipv=2, judge=True)
    assert result["engine"] == "WorldChess Reversible Analysis"
    assert result["best_move"] and result["completed_depth"] == 2


def test_crashing_core_falls_back_to_python(monkeypatch, tmp_path):
    broken = tmp_path / "core"
    broken.write_text("#!/bin/sh\nexit 3\n")
    broken.chmod(0o755)
    monkeypatch.setenv("ENGINE_CORE", "all")
    monkeypatch.setenv("ENGINE_CORE_BIN", str(broken))
    result = ae.analyze_position(GameEngine(Country.RUSSIA, Country.JEFF), 2, 5.0, multipv=1)
    assert result["engine"] == "WorldChess Reversible Analysis"
    assert result["best_move"]


def test_encode_carries_rule_state():
    engine = GameEngine(Country.FRANCE, Country.COLOMBIA)
    text = engine_core.encode(engine).split("|")
    assert len(text) == 9 and text[3] == "w" and text[5:7] == ["FRANCE", "COLOMBIA"]
    assert text[7].split(",")[:3] == ["0", "15", "0"]          # France: moves made, queen removed at 15
    assert text[8].split(",")[10] != "-"                         # Colombia's target square


@pytest.mark.skipif(engine_core.binary() is None, reason="the Rust core is not built here")
def test_rust_core_gives_the_python_result(monkeypatch):
    """With whole-position tables in both, the two searches are identical."""
    engine = GameEngine(Country.GERMANY, Country.JAPAN)
    monkeypatch.setattr(ae.JUDGE, "tt", _ExactTable())
    python = ae.analyze_position(engine, 3, 15.0, multipv=3, max_nodes=12_000, judge=True)
    rust = engine_core.analyze(engine, 3, 15.0, 3, False, 12_000, judge=True, table="exact")
    skip = {"elapsed_ms", "nodes_per_second", "engine", "engine_clones", "cache_hit"}
    assert {k: v for k, v in python.items() if k not in skip} == {k: v for k, v in rust.items() if k not in skip}


class _ExactTable:
    def __init__(self): self.entries, self.generation = {}, 0
    def new_search(self): self.generation += 1; return self.generation
    def get(self, key): return self.entries.get(key)
    def put(self, entry):
        old = self.entries.get(entry.key)
        if old is None or entry.depth >= old.depth or entry.generation > old.generation:
            self.entries[entry.key] = entry
