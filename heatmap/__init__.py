"""Market heatmap (moved here from Microvest MarketInfo).

  data.py        tiles for your market lists + per-stock history with indicators
  indicators.py  technical indicator math (SMA/EMA/BB/RSI/MACD/...)
  sectors.py     sector + company name lookups, cached in data/sectors.json
  api.py         /api/heatmap routes (mounted in agent/server.py)

The page side lives in web-next/components/heatmap/.
"""
