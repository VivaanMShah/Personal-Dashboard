"""Heatmap backend with fake Yahoo data (no network)."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import heatmap, indicators  # noqa: E402


def frame(n=300, start=100.0, step=0.5, volume=1_000_000):
    idx = pd.bdate_range(end="2026-12-02", periods=n)
    close = start + np.arange(n) * step + np.sin(np.arange(n) / 5) * 3
    return pd.DataFrame(
        {"Open": close - 1, "High": close + 2, "Low": close - 2, "Close": close, "Volume": volume}, index=idx
    )


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    lists = [{"name": "Idx", "symbols": ["^GSPC"]}, {"name": "Tech", "symbols": ["NVDA", "AMD"]}]
    monkeypatch.setattr(heatmap.markets, "get", lambda: lists)
    monkeypatch.setattr(heatmap, "FILE", tmp_path / "sectors.json")
    monkeypatch.setattr(heatmap, "fill_missing", lambda syms: None)
    monkeypatch.setattr(heatmap, "_lookup", lambda s: {"sector": "Technology", "name": s + " Inc"})
    heatmap._tiles.update(at=0, key=None, data=None)
    heatmap._hist.clear()

    def download(symbols, **kw):
        if isinstance(symbols, str):
            return frame()
        parts = {s: frame(25, volume=0 if s.startswith("^") else 2_000_000) for s in symbols}
        return pd.concat(parts, axis=1)

    monkeypatch.setattr(heatmap.yf, "download", download)


def test_tiles_have_changes_lists_and_weights():
    d = heatmap.tiles(force=True)
    by = {t["symbol"]: t for t in d["tiles"]}
    assert set(by) == {"^GSPC", "NVDA", "AMD"}
    assert by["NVDA"]["lists"] == ["Tech"] and by["^GSPC"]["sector"] == "Macro"
    assert by["^GSPC"]["weight"] is None  # no volume -> page sizes it at the median
    assert by["NVDA"]["weight"] > 0
    assert by["NVDA"]["change_pct"] is not None and by["NVDA"]["chg_5d"] is not None
    assert len(by["NVDA"]["spark"]) == 25
    assert d["lists"][1]["name"] == "Tech"


def test_tiles_cache_then_sectors_apply_late():
    heatmap.tiles(force=True)
    heatmap.ensure("NVDA")  # lookup lands after the tiles were cached
    t = {x["symbol"]: x for x in heatmap.tiles()["tiles"]}
    assert t["NVDA"]["sector"] == "Technology" and t["NVDA"]["name"] == "NVDA Inc"


def test_history_every_indicator_serializes():
    every = list(indicators.INDICATOR_SPECS)
    h = heatmap.history("NVDA", every)
    assert len(h["candles"]) == 300
    assert set(h["indicators"]) == set(every)
    for key, ind in h["indicators"].items():
        assert ind["lines"], key
        for ln in ind["lines"]:
            assert ln["data"] and all(isinstance(p["value"], float) for p in ln["data"][:5]), (key, ln["name"])
    s = h["stats"]
    assert s["high_52w"] >= s["price"] >= s["low_52w"] and 0 <= s["rsi14"] <= 100
    assert h["indicators"]["rsi14"]["levels"] == [30, 70]


def test_history_ignores_unknown_indicators():
    h = heatmap.history("NVDA", ["sma20", "nope"])
    assert list(h["indicators"]) == ["sma20"]
