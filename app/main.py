from __future__ import annotations

import asyncio
import json
import os
from dataclasses import asdict
import time
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .quotes import fetch_quotes, normalize_symbol
from .portfolio import compute_fund_portfolio_estimates


APP_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC_DIR = os.path.join(APP_ROOT, "public")


app = FastAPI()
app.mount("/public", StaticFiles(directory=PUBLIC_DIR), name="public")

_clients: dict[WebSocket, set[str]] = {}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(os.path.join(PUBLIC_DIR, "index.html"))


def _parse_watch_message(data: Any) -> tuple[bool, set[str]]:
    if not isinstance(data, dict):
        return False, set()
    if data.get("type") != "watch":
        return False, set()
    symbols = data.get("symbols")
    if not isinstance(symbols, list):
        return False, set()
    out: set[str] = set()
    for s in symbols:
        if not isinstance(s, str):
            continue
        ns = normalize_symbol(s)
        if ns:
            out.add(ns)
    return True, out


def _placeholder_quote(sym: str) -> dict:
    now = int(time.time() * 1000)
    return {
        "symbol": sym,
        "code": sym,
        "name": sym,
        "price": 0.0,
        "prev_close": 0.0,
        "open": 0.0,
        "change": 0.0,
        "change_pct": 0.0,
        "ts": now,
    }


def _merge_payload(watch: set[str], quotes: dict, portfolios: dict) -> tuple[list[dict], list[str]]:
    payload: list[dict] = []
    missing = sorted(set(watch) - set(quotes.keys()))
    for sym in sorted(watch):
        base = asdict(quotes[sym]) if sym in quotes else _placeholder_quote(sym)
        key = sym[2:] if sym.startswith(("sh", "sz")) else sym
        extra = portfolios.get(key)
        if extra:
            base.update(extra)
        payload.append(base)
    return payload, missing


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    _clients[ws] = set()
    try:
        await ws.send_text(json.dumps({"type": "hello", "pollIntervalMs": 2000}))
        while True:
            msg = await ws.receive_text()
            try:
                data = json.loads(msg)
            except Exception:
                continue
            is_watch, watch = _parse_watch_message(data)
            if is_watch:
                _clients[ws] = watch
                await ws.send_text(json.dumps({"type": "watchAck", "symbols": sorted(watch)}))
                quotes = await asyncio.to_thread(fetch_quotes, watch)
                port_codes = [s[2:] if s.startswith(("sh", "sz")) else s for s in watch]
                portfolios = await asyncio.to_thread(compute_fund_portfolio_estimates, port_codes)
                payload, missing = _merge_payload(watch, quotes, portfolios)
                await ws.send_text(json.dumps({"type": "quotes", "data": payload, "missing": missing}))
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        _clients.pop(ws, None)


async def _poll_loop() -> None:
    interval_s = 2.0
    while True:
        await asyncio.sleep(interval_s)
        if not _clients:
            continue

        union: set[str] = set()
        for syms in _clients.values():
            union |= syms
        if not union:
            continue

        quotes = await asyncio.to_thread(fetch_quotes, union)
        port_codes = [s[2:] if s.startswith(("sh", "sz")) else s for s in union]
        portfolios = await asyncio.to_thread(compute_fund_portfolio_estimates, port_codes)

        dead: list[WebSocket] = []
        for ws, watch in list(_clients.items()):
            if not watch:
                continue
            payload, missing = _merge_payload(watch, quotes, portfolios)
            try:
                await ws.send_text(json.dumps({"type": "quotes", "data": payload, "missing": missing}))
            except Exception:
                dead.append(ws)

        for ws in dead:
            _clients.pop(ws, None)


@app.on_event("startup")
async def _startup() -> None:
    asyncio.create_task(_poll_loop())

