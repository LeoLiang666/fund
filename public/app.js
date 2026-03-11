const $ = (id) => document.getElementById(id);

function normalizeSymbol(raw) {
  if (!raw) return null;
  const s = raw.trim().toLowerCase().replaceAll(".", "");
  if (!s) return null;

  if ((s.startsWith("sh") || s.startsWith("sz")) && s.length >= 4) {
    const code = s.slice(2).replaceAll(/\D/g, "");
    return code.length === 6 ? s.slice(0, 2) + code : null;
  }

  const code = s.replaceAll(/\D/g, "");
  return code.length === 6 ? code : null;
}

function parseSymbols(text) {
  const parts = String(text)
    .split(/[\s,，;；]+/g)
    .map((x) => x.trim())
    .filter(Boolean);
  const out = [];
  for (const p of parts) {
    const s = normalizeSymbol(p);
    if (s) out.push(s);
  }
  return Array.from(new Set(out));
}

function formatTs(ts) {
  const d = new Date(ts);
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

const state = {
  ws: null,
  connected: false,
  symbols: [],
  quotes: new Map(),
  missing: [],
  selected: null,
  reconnectTimer: null,
};

function setStatus(text) {
  $("status").textContent = text;
}

function setHint(text) {
  $("hint").textContent = text || "";
}

function updateHint() {
  if (!state.symbols.length) {
    setHint("未设置监控代码");
    return;
  }
  let text = `监控：${state.symbols.join(", ")} ｜ 点击行查看持仓`;
  if (state.missing && state.missing.length) {
    text += ` ｜ 无数据：${state.missing.join(", ")}（可能不是基金代码/暂停估值）`;
  }
  setHint(text);
}

function render() {
  const tbody = $("tbody");
  const items = Array.from(state.quotes.values());
  items.sort((a, b) => (b.holdScaledPct ?? 0) - (a.holdScaledPct ?? 0));
  tbody.innerHTML = items
    .map((q) => {
      const estCls = q.changePct > 0 ? "pos" : q.changePct < 0 ? "neg" : "";
      const holdCls = q.holdScaledPct > 0 ? "pos" : q.holdScaledPct < 0 ? "neg" : "";
      const estPct = (q.changePct ?? 0).toFixed(2) + "%";
      const holdPct = (q.holdScaledPct ?? 0).toFixed(2) + "%";
      const coverage = (q.holdCoveragePct ?? 0).toFixed(1) + "%";
      const price = q.price ? (q.price ?? 0).toFixed(4) : "--";
      const name = q.name || q.symbol;
      const code = q.code || q.symbol;
      return `<tr data-symbol="${escapeHtml(q.symbol)}">
        <td>${escapeHtml(name)}</td>
        <td class="mono">${escapeHtml(code)}</td>
        <td class="right mono">${price}</td>
        <td class="right mono ${estCls}">${estPct}</td>
        <td class="right mono ${holdCls}">${holdPct}</td>
        <td class="right mono">${coverage}</td>
        <td class="right mono">${formatTs(q.ts || Date.now())}</td>
      </tr>`;
    })
    .join("");
}

function renderDetails() {
  const panel = $("detailPanel");
  const title = $("detailTitle");
  const body = $("detailBody");

  if (!state.selected) {
    panel.style.display = "none";
    return;
  }

  const q = state.quotes.get(state.selected);
  if (!q) {
    panel.style.display = "none";
    return;
  }

  const asOf = q.holdAsOf ? `｜持仓口径 ${q.holdAsOf}` : "";
  const cov = q.holdCoveragePct != null ? `｜覆盖率 ${(q.holdCoveragePct ?? 0).toFixed(1)}%` : "";
  title.textContent = `${q.name || q.code || q.symbol}（${q.code || q.symbol}）${asOf}${cov}`;

  const list = Array.isArray(q.holdingsTop) ? q.holdingsTop : [];
  body.innerHTML = list
    .map((h) => {
      const cls = h.changePct > 0 ? "pos" : h.changePct < 0 ? "neg" : "";
      const w = (h.weightPct ?? 0).toFixed(2) + "%";
      const p = h.price ? (h.price ?? 0).toFixed(2) : "--";
      const pct = (h.changePct ?? 0).toFixed(2) + "%";
      return `<tr>
        <td>${escapeHtml(h.name || h.code || h.symbol)}</td>
        <td class="mono">${escapeHtml(h.code || "")}</td>
        <td class="right mono">${w}</td>
        <td class="right mono">${p}</td>
        <td class="right mono ${cls}">${pct}</td>
      </tr>`;
    })
    .join("");

  panel.style.display = "block";
}

function escapeHtml(s) {
  return String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function applySymbols(symbols) {
  state.symbols = symbols;
  localStorage.setItem("symbols", symbols.join(","));
  state.quotes.clear();
  state.missing = [];
  render();
  updateHint();

  if (state.ws && state.connected) {
    state.ws.send(JSON.stringify({ type: "watch", symbols }));
  }
}

function connect() {
  if (state.ws) {
    try {
      state.ws.close();
    } catch {}
  }

  const proto = location.protocol === "https:" ? "wss" : "ws";
  const wsUrl = `${proto}://${location.host}/ws`;
  const ws = new WebSocket(wsUrl);
  state.ws = ws;
  setStatus("连接中…");

  ws.onopen = () => {
    state.connected = true;
    setStatus("已连接");
    if (state.symbols.length) {
      ws.send(JSON.stringify({ type: "watch", symbols: state.symbols }));
    }
  };

  ws.onclose = () => {
    state.connected = false;
    setStatus("已断开，重连中…");
    scheduleReconnect();
  };

  ws.onerror = () => {
    state.connected = false;
    setStatus("连接异常，重连中…");
  };

  ws.onmessage = (ev) => {
    let msg;
    try {
      msg = JSON.parse(ev.data);
    } catch {
      return;
    }
    if (msg.type === "quotes" && Array.isArray(msg.data)) {
      for (const q of msg.data) {
        if (!q || !q.symbol) continue;
        state.quotes.set(q.symbol, q);
      }
      state.missing = Array.isArray(msg.missing) ? msg.missing : [];
      render();
      updateHint();
      renderDetails();
    }
  };
}

function scheduleReconnect() {
  if (state.reconnectTimer) return;
  state.reconnectTimer = setTimeout(() => {
    state.reconnectTimer = null;
    connect();
  }, 1200);
}

function init() {
  const saved = localStorage.getItem("symbols") || "004752,012414,008591";
  $("symbols").value = saved;
  applySymbols(parseSymbols(saved));

  $("btnApply").addEventListener("click", () => {
    const syms = parseSymbols($("symbols").value);
    applySymbols(syms);
  });

  $("btnDemo").addEventListener("click", () => {
    const demo = "004752,012414,008591";
    $("symbols").value = demo;
    applySymbols(parseSymbols(demo));
  });

  $("tbody").addEventListener("click", (ev) => {
    const tr = ev.target && ev.target.closest ? ev.target.closest("tr[data-symbol]") : null;
    const sym = tr ? tr.getAttribute("data-symbol") : null;
    if (sym) {
      state.selected = sym;
      renderDetails();
    }
  });

  $("btnCloseDetail").addEventListener("click", () => {
    state.selected = null;
    renderDetails();
  });

  connect();
}

init();

