from __future__ import annotations

from dataclasses import dataclass
import html
import random
import re
import time
from html.parser import HTMLParser
from typing import Iterable
import urllib.request


@dataclass(frozen=True)
class Holding:
    symbol: str
    code: str
    name: str
    weight_pct: float


@dataclass(frozen=True)
class FundHoldings:
    fund_code: str
    as_of: str
    holdings: list[Holding]
    fetched_at_ms: int


_CACHE: dict[str, FundHoldings] = {}
_CACHE_TTL_S = 12 * 60 * 60


def normalize_fund_code(raw: str) -> str | None:
    s = raw.strip()
    if not s:
        return None
    code = "".join(ch for ch in s if ch.isdigit())
    if len(code) == 6:
        return code
    return None


def normalize_stock_symbol(code: str) -> str | None:
    c = "".join(ch for ch in code if ch.isdigit())
    if len(c) != 6:
        return None
    if c[0] == "6":
        return "sh" + c
    return "sz" + c


def _extract_js_string(text: str, key: str) -> str | None:
    marker = f'{key}:"'
    i = text.find(marker)
    if i < 0:
        return None
    i += len(marker)

    out: list[str] = []
    esc = False
    while i < len(text):
        ch = text[i]
        i += 1
        if esc:
            if ch == "n":
                out.append("\n")
            elif ch == "r":
                out.append("\r")
            elif ch == "t":
                out.append("\t")
            else:
                out.append(ch)
            esc = False
            continue
        if ch == "\\":
            esc = True
            continue
        if ch == '"':
            break
        out.append(ch)
    return "".join(out)


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._in_td = False
        self._cells: list[str] = []
        self.rows: list[list[str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._cells = []
        if tag in ("td", "th"):
            self._in_td = True

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th"):
            self._in_td = False
        if tag == "tr":
            if self._cells:
                self.rows.append([c.strip() for c in self._cells if c.strip()])
            self._cells = []

    def handle_data(self, data: str) -> None:
        if self._in_td:
            self._cells.append(data)


def fetch_fund_holdings(fund_code: str, topline: int = 50, timeout_s: float = 6.0) -> FundHoldings | None:
    code = normalize_fund_code(fund_code)
    if not code:
        return None

    now = time.time()
    cached = _CACHE.get(code)
    if cached and (now - cached.fetched_at_ms / 1000.0) < _CACHE_TTL_S:
        return cached

    rt = random.random()
    url = (
        "https://fundf10.eastmoney.com/FundArchivesDatas.aspx"
        f"?type=jjcc&code={code}&topline={int(topline)}&year=&month=&rt={rt}"
    )
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://fundf10.eastmoney.com/",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read()
    except Exception:
        return None

    text = raw.decode("utf-8", errors="ignore")
    content = _extract_js_string(text, "content")
    if not content:
        return None

    as_of = ""
    m = re.search(r"(\d{4})\s*年\s*([1-4])\s*季", content)
    if m:
        as_of = f"{m.group(1)}Q{m.group(2)}"

    content = html.unescape(content)
    parser = _TableParser()
    parser.feed(content)

    holdings: list[Holding] = []
    for row in parser.rows:
        if len(row) < 4:
            continue
        code_idx = None
        for idx, cell in enumerate(row):
            if re.fullmatch(r"\d{6}", cell):
                code_idx = idx
                break
        if code_idx is None:
            continue

        stock_code = row[code_idx]
        stock_name = row[code_idx + 1].strip() if code_idx + 1 < len(row) else ""
        if not stock_name:
            continue

        weight = None
        for cell in row[code_idx + 2 :]:
            s = cell.strip()
            if "%" not in s:
                continue
            mm = re.search(r"(-?\d+(?:\.\d+)?)", s)
            if mm:
                weight = float(mm.group(1))
                break
        if weight is None:
            for cell in row[code_idx + 2 :]:
                s = cell.strip()
                if "." not in s:
                    continue
                mm = re.fullmatch(r"(-?\d+(?:\.\d+)?)", s)
                if mm:
                    weight = float(mm.group(1))
                    break

        if not stock_code or not stock_name or weight is None:
            continue

        sym = normalize_stock_symbol(stock_code)
        if not sym:
            continue

        holdings.append(Holding(symbol=sym, code=stock_code, name=stock_name, weight_pct=weight))
        if len(holdings) >= int(topline):
            break

    res = FundHoldings(
        fund_code=code,
        as_of=as_of,
        holdings=holdings,
        fetched_at_ms=int(now * 1000),
    )
    _CACHE[code] = res
    return res


def fetch_many_fund_holdings(codes: Iterable[str], topline: int = 50, timeout_s: float = 6.0) -> dict[str, FundHoldings]:
    out: dict[str, FundHoldings] = {}
    for c in codes:
        r = fetch_fund_holdings(c, topline=topline, timeout_s=timeout_s)
        if r:
            out[r.fund_code] = r
    return out

