from __future__ import annotations

from typing import Iterable

from .holdings import fetch_many_fund_holdings
from .quotes import Quote, fetch_market_quotes


def compute_fund_portfolio_estimates(
    fund_codes: Iterable[str],
    topline: int = 50,
    timeout_s: float = 6.0,
) -> dict[str, dict]:
    holdings_map = fetch_many_fund_holdings(fund_codes, topline=topline, timeout_s=timeout_s)

    stock_symbols: set[str] = set()
    for fh in holdings_map.values():
        for h in fh.holdings:
            stock_symbols.add(h.symbol)

    stock_quotes: dict[str, Quote] = fetch_market_quotes(stock_symbols, timeout_s=timeout_s) if stock_symbols else {}

    out: dict[str, dict] = {}
    for fund_code, fh in holdings_map.items():
        coverage = 0.0
        contribution_pct = 0.0
        items: list[dict] = []

        for h in fh.holdings:
            q = stock_quotes.get(h.symbol)
            if q and q.prev_close:
                coverage += h.weight_pct
                contribution_pct += (h.weight_pct / 100.0) * q.change_pct
                items.append(
                    {
                        "symbol": h.symbol,
                        "code": h.code,
                        "name": h.name,
                        "weightPct": h.weight_pct,
                        "price": q.price,
                        "changePct": q.change_pct,
                    }
                )
            else:
                items.append(
                    {
                        "symbol": h.symbol,
                        "code": h.code,
                        "name": h.name,
                        "weightPct": h.weight_pct,
                        "price": 0.0,
                        "changePct": 0.0,
                    }
                )

        scaled_pct = (contribution_pct * 100.0 / coverage) if coverage > 0 else 0.0
        out[fund_code] = {
            "holdAsOf": fh.as_of,
            "holdCoveragePct": coverage,
            "holdContributionPct": contribution_pct,
            "holdScaledPct": scaled_pct,
            "holdingsTop": items,
        }

    return out

