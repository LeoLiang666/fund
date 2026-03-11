from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import random
from concurrent.futures import ThreadPoolExecutor, as_completed
import time
from typing import Iterable
import urllib.parse
import urllib.request


@dataclass(frozen=True)
class Quote:
    symbol: str
    code: str
    name: str
    price: float
    prev_close: float
    open: float
    change: float
    change_pct: float
    ts: int


def normalize_symbol(raw: str) -> str | None:
    s = raw.strip().lower().replace(".", "")
    if not s:
        return None

    if s.startswith(("sh", "sz")) and len(s) >= 4:
        code = "".join(ch for ch in s[2:] if ch.isdigit())
        if len(code) == 6:
            return s[:2] + code
        return None

    code = "".join(ch for ch in s if ch.isdigit())
    if len(code) == 6:
        return code
    return None


def _safe_float(x: str) -> float:
    try:
        return float(x)
    except Exception:
        return 0.0


def _parse_gztime_ms(text: str) -> int:
    s = (text or "").strip()
    if not s:
        return int(time.time() * 1000)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            dt = datetime.strptime(s, fmt)
            return int(dt.timestamp() * 1000)
        except Exception:
            continue
    return int(time.time() * 1000)


def _fetch_fund_estimate(code: str, timeout_s: float) -> Quote | None:
    rt = str(random.random())
    url = f"https://fundgz.1234567.com.cn/js/{code}.js?rt={rt}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://fund.eastmoney.com/",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read()
    except Exception:
        return None

    text = raw.decode("utf-8", errors="ignore").strip()
    if not text.startswith("jsonpgz("):
        return None
    lp = text.find("(")
    rp = text.rfind(")")
    if lp < 0 or rp <= lp:
        return None
    payload = text[lp + 1 : rp]
    try:
        data = json.loads(payload)
    except Exception:
        return None

    fundcode = str(data.get("fundcode") or "").strip() or code
    name = str(data.get("name") or "").strip() or fundcode
    dwjz = _safe_float(str(data.get("dwjz") or "0"))
    gsz = _safe_float(str(data.get("gsz") or "0"))
    gszzl = _safe_float(str(data.get("gszzl") or "0"))
    ts = _parse_gztime_ms(str(data.get("gztime") or ""))
    change = gsz - dwjz

    return Quote(
        symbol=fundcode,
        code=fundcode,
        name=name,
        price=gsz,
        prev_close=dwjz,
        open=0.0,
        change=change,
        change_pct=gszzl,
        ts=ts,
    )


def _fetch_fund_mob_quote(code: str, timeout_s: float) -> Quote | None:
    url = (
        "https://fundmobapi.eastmoney.com/FundMNewApi/FundMNFInfo"
        "?pageIndex=1&pageSize=50&plat=Android&appType=ttjj&product=EFund&Version=1"
        "&deviceid=00000000000000000000000000000000"
        f"&Fcodes={code}"
    )
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://fund.eastmoney.com/",
            "Accept": "application/json",
        },
        method="GET",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read()
    except Exception:
        return None

    try:
        data = json.loads(raw.decode("utf-8", errors="ignore"))
    except Exception:
        return None

    items = data.get("Datas")
    if not isinstance(items, list) or not items:
        return None
    item = items[0] if isinstance(items[0], dict) else None
    if not item:
        return None

    fundcode = str(item.get("FCODE") or "").strip() or code
    name = str(item.get("SHORTNAME") or "").strip() or fundcode
    nav = _safe_float(str(item.get("NAV") or "0"))
    nav_chg = _safe_float(str(item.get("NAVCHGRT") or "0"))
    gsz_raw = item.get("GSZ")
    gszzl_raw = item.get("GSZZL")
    gsz = _safe_float(str(gsz_raw)) if gsz_raw is not None else 0.0
    gszzl = _safe_float(str(gszzl_raw)) if gszzl_raw is not None else 0.0
    ts = int(time.time() * 1000)

    if gsz_raw is not None and gszzl_raw is not None and gsz:
        prev_close = nav
        change = gsz - prev_close
        return Quote(
            symbol=fundcode,
            code=fundcode,
            name=name,
            price=gsz,
            prev_close=prev_close,
            open=0.0,
            change=change,
            change_pct=gszzl,
            ts=ts,
        )

    if nav:
        prev_close = nav / (1.0 + nav_chg / 100.0) if nav_chg else 0.0
        change = nav - prev_close if prev_close else 0.0
        return Quote(
            symbol=fundcode,
            code=fundcode,
            name=name,
            price=nav,
            prev_close=prev_close,
            open=0.0,
            change=change,
            change_pct=nav_chg,
            ts=ts,
        )

    return None


def _fetch_tencent_quotes(symbols: list[str], timeout_s: float) -> dict[str, Quote]:
    query = urllib.parse.quote(",".join(symbols), safe=",")
    url = f"https://qt.gtimg.cn/q={query}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://gu.qq.com/",
        },
        method="GET",
    )

    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        raw = resp.read()

    text = raw.decode("gbk", errors="ignore")
    ts = int(time.time() * 1000)

    out: dict[str, Quote] = {}
    for part in text.split(";"):
        part = part.strip()
        if not part:
            continue
        if not part.startswith("v_"):
            continue

        eq = part.find("=")
        if eq <= 2:
            continue
        key = part[2:eq].strip()

        q1 = part.find('"', eq)
        q2 = part.rfind('"')
        if q1 < 0 or q2 <= q1:
            continue
        payload = part[q1 + 1 : q2]
        if not payload:
            continue

        fields = payload.split("~")
        if len(fields) < 6:
            continue

        name = fields[1].strip()
        code = fields[2].strip()
        price = _safe_float(fields[3])
        prev_close = _safe_float(fields[4])
        open_ = _safe_float(fields[5])
        change = price - prev_close
        change_pct = (change / prev_close * 100.0) if prev_close else 0.0

        out[key] = Quote(
            symbol=key,
            code=code or key[2:],
            name=name or key,
            price=price,
            prev_close=prev_close,
            open=open_,
            change=change,
            change_pct=change_pct,
            ts=ts,
        )

    return out


def _guess_market_symbol(code: str) -> str:
    c = "".join(ch for ch in code if ch.isdigit())
    if len(c) != 6:
        return ""
    if c[0] in ("5", "6", "9"):
        return "sh" + c
    return "sz" + c


def _coerce_market_quote_to_code(q: Quote, code: str) -> Quote:
    c = "".join(ch for ch in code if ch.isdigit())
    return Quote(
        symbol=c,
        code=c,
        name=q.name,
        price=q.price,
        prev_close=q.prev_close,
        open=q.open,
        change=q.change,
        change_pct=q.change_pct,
        ts=q.ts,
    )


def fetch_market_quotes(symbols: Iterable[str], timeout_s: float = 4.0) -> dict[str, Quote]:
    syms: list[str] = []
    for s in symbols:
        ss = s.strip().lower().replace(".", "")
        if ss.startswith(("sh", "sz")) and len(ss) >= 8:
            code = "".join(ch for ch in ss[2:] if ch.isdigit())
            if len(code) == 6:
                syms.append(ss[:2] + code)
    syms = sorted(set(syms))
    if not syms:
        return {}
    return _fetch_tencent_quotes(syms, timeout_s)


def fetch_quotes(symbols: Iterable[str], timeout_s: float = 4.0) -> dict[str, Quote]:
    syms = []
    for s in symbols:
        ns = normalize_symbol(s)
        if ns:
            syms.append(ns)
    syms = sorted(set(syms))
    if not syms:
        return {}

    fund_codes = [s for s in syms if not s.startswith(("sh", "sz"))]
    etf_syms = [s for s in syms if s.startswith(("sh", "sz"))]

    out: dict[str, Quote] = {}

    if fund_codes:
        max_workers = min(12, max(1, len(fund_codes)))
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            futures = [ex.submit(_fetch_fund_estimate, code, timeout_s) for code in fund_codes]
            for f in as_completed(futures):
                q = f.result()
                if q:
                    out[q.symbol] = q

        missing_funds = sorted(set(fund_codes) - set(out.keys()))
        if missing_funds:
            max_workers2 = min(12, max(1, len(missing_funds)))
            with ThreadPoolExecutor(max_workers=max_workers2) as ex:
                futures = [ex.submit(_fetch_fund_mob_quote, code, timeout_s) for code in missing_funds]
                for f in as_completed(futures):
                    q = f.result()
                    if q:
                        out[q.symbol] = q

        missing_funds = sorted(set(fund_codes) - set(out.keys()))
        if missing_funds:
            market_syms = []
            mapping: dict[str, str] = {}
            for code in missing_funds:
                ms = _guess_market_symbol(code)
                if ms:
                    mapping[ms] = code
                    market_syms.append(ms)
            if market_syms:
                try:
                    market = _fetch_tencent_quotes(sorted(set(market_syms)), timeout_s)
                    for ms, q in market.items():
                        code = mapping.get(ms)
                        if code:
                            out[code] = _coerce_market_quote_to_code(q, code)
                except Exception:
                    pass

    if etf_syms:
        try:
            out.update(_fetch_tencent_quotes(etf_syms, timeout_s))
        except Exception:
            pass

    return out

