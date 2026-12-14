"""Shared market lists: validation, storage, and how they map onto snapshot keys."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import market_lists as ml  # noqa: E402


@pytest.fixture(autouse=True)
def tmp_file(tmp_path, monkeypatch):
    monkeypatch.setattr(ml, "FILE", tmp_path / "market_lists.json")
    monkeypatch.setattr(ml, "load", lambda: {"market": {"indices": ["^GSPC"], "watchlist": ["NVDA"]}})


def test_first_run_seeds_from_config():
    lists = ml.get()
    assert lists == [{"name": "Indices & macro", "symbols": ["^GSPC"]}, {"name": "Watchlist", "symbols": ["NVDA"]}]
    assert ml.FILE.exists()


def test_save_cleans_and_dedupes():
    out = ml.save([{"name": " Tech ", "symbols": ["nvda", "NVDA", " brk-b ", "BTC-USD", "^vix"]}])
    assert out == [{"name": "Tech", "symbols": ["NVDA", "BRK-B", "BTC-USD", "^VIX"]}]
    assert ml.get() == out


@pytest.mark.parametrize("bad", [
    [],
    [{"name": "", "symbols": []}],
    [{"name": "A", "symbols": []}, {"name": "a", "symbols": []}],
    [{"name": "A", "symbols": ["NOT A TICKER"]}],
    [{"name": "A", "symbols": ["../etc"]}],
])
def test_rejects_bad_lists(bad):
    with pytest.raises(ValueError):
        ml.save(bad)


def test_build_first_list_is_market_rest_is_watchlist():
    lists = [{"name": "Idx", "symbols": ["^GSPC", "NVDA"]},
             {"name": "Tech", "symbols": ["NVDA", "AMD", "ZZZZ"]},
             {"name": "More", "symbols": ["AMD", "INTC"]}]
    q = lambda s: {"symbol": s, "name": s, "price": 1, "change_pct": 0}
    snap = ml.build(lists, [q("^GSPC"), q("NVDA"), q("AMD"), q("INTC")])
    assert [x["symbol"] for x in snap["market"]] == ["^GSPC", "NVDA"]
    # no duplicates, and nothing already in the overview list
    assert [x["symbol"] for x in snap["watchlist"]] == ["AMD", "INTC"]
    assert snap["market_lists"][1]["missing"] == ["ZZZZ"]
