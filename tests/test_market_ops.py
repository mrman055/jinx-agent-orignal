"""Live market quote helpers."""

from __future__ import annotations

from src.tools.market_ops import resolve_market_symbol


def test_resolve_nasdaq_aliases():
    symbol, label = resolve_market_symbol("Nasdaq")
    assert symbol == "^IXIC"
    assert "Nasdaq" in label


def test_resolve_sp500_aliases():
    symbol, _label = resolve_market_symbol("current S&P 500 price")
    assert symbol == "^GSPC"


def test_resolve_plain_ticker():
    symbol, label = resolve_market_symbol("AAPL")
    assert symbol == "AAPL"
    assert label == "AAPL"
