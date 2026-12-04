/* Aurelia Quant Dashboard — Frontend Controller */

(() => {
  "use strict";

  const state = {
    portfolio: null,
    history: null,
    news: null,
    chart: null,
    chartRange: "ALL",
    tradeFilter: "ALL",
    tradeQuery: "",
    radarQuery: "",
  };

  const eurFmt = new Intl.NumberFormat("es-ES", {
    style: "currency",
    currency: "EUR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  const numFmt = new Intl.NumberFormat("es-ES", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });

  const qtyFmt = new Intl.NumberFormat("es-ES", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 6,
  });

  function formatEur(val) {
    return eurFmt.format(Number(val || 0));
  }

  function formatSignedEur(val) {
    const n = Number(val || 0);
    const prefix = n > 0 ? "+" : "";
    return `${prefix}${eurFmt.format(n)}`;
  }

  function formatSignedPct(val) {
    const n = Number(val || 0);
    const prefix = n > 0 ? "+" : "";
    return `${prefix}${numFmt.format(n)}%`;
  }

  function formatDateTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString("es-ES", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function formatShortDate(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString("es-ES", {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function formatRelativeTime(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    const diffSec = Math.max(0, Math.floor((Date.now() - d.getTime()) / 1000));
    if (diffSec < 60) return "hace unos segundos";
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return `hace ${diffMin} min`;
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return `hace ${diffHr} h`;
    const diffDays = Math.floor(diffHr / 24);
    return `hace ${diffDays} d`;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  async function fetchJson(path) {
    const cacheBust = `t=${Date.now()}`;
    const sep = path.includes("?") ? "&" : "?";
    const resp = await fetch(`${path}${sep}${cacheBust}`, { cache: "no-store" });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status} al cargar ${path}`);
    }
    return resp.json();
  }

  function showError(message) {
    const banner = document.getElementById("error-banner");
    if (!banner) return;
    if (message) {
      banner.textContent = message;
      banner.hidden = false;
    } else {
      banner.hidden = true;
    }
  }

  function renderHeaderAndKpis() {
    const p = state.portfolio;
    if (!p) return;

    document.getElementById("fund-name").textContent = p.fund_name || "Aurelia Quant";
    document.getElementById("last-updated-text").textContent = formatDateTime(p.last_updated);
    document.getElementById("run-relative-time").textContent = formatRelativeTime(p.last_updated);

    const statusDot = document.getElementById("status-dot");
    const statusBadge = document.getElementById("run-status-badge");
    const runStatus = p.last_run_status || "INITIALIZED";
    statusBadge.textContent = runStatus;
    statusDot.className = "status-dot";
    statusBadge.className = "run-badge";
    if (runStatus === "OK") {
      statusBadge.classList.add("ok");
    } else if (runStatus.includes("ERROR")) {
      statusDot.classList.add("warn");
      statusBadge.classList.add("warn");
    }

    document.getElementById("last-run-summary").textContent =
      p.last_run_summary || "Esperando primera ejecución automática.";

    document.getElementById("fx-rate-badge").textContent =
      `EUR/USD ${Number(p.eur_usd_rate || 1.08).toFixed(4)}`;

    document.getElementById("kpi-total-value").textContent = formatEur(p.total_value);
    document.getElementById("kpi-positions-value").textContent = formatEur(p.positions_value);

    const retEurEl = document.getElementById("kpi-return-eur");
    const retPctEl = document.getElementById("kpi-return-pct");
    const retEur = Number(p.total_return_eur || 0);
    const retPct = Number(p.total_return_pct || 0);

    retEurEl.textContent = formatSignedEur(retEur);
    retEurEl.className = "kpi-value mono";
    retPctEl.textContent = formatSignedPct(retPct);
    retPctEl.className = "delta-badge mono";

    if (retEur > 0) {
      retEurEl.classList.add("positive");
      retPctEl.classList.add("positive");
    } else if (retEur < 0) {
      retEurEl.classList.add("negative");
      retPctEl.classList.add("negative");
    }

    const totalVal = Number(p.total_value || 0);
    const cashVal = Number(p.cash || 0);
    const cashPct = totalVal > 0 ? (cashVal / totalVal) * 100 : 100;

    document.getElementById("kpi-cash").textContent = formatEur(cashVal);
    document.getElementById("kpi-cash-pct").textContent = `${numFmt.format(cashPct)}%`;
    document.getElementById("kpi-commissions").textContent = formatEur(p.total_commissions);
    document.getElementById("kpi-trades").textContent = String(p.total_trades || 0);

    const wins = Number(p.winning_trades || 0);
    const losses = Number(p.losing_trades || 0);
    const winLossEl = document.getElementById("kpi-win-loss");
    if (wins + losses > 0) {
      const winRate = ((wins / (wins + losses)) * 100).toFixed(0);
      winLossEl.textContent = `${wins} ganadoras · ${losses} perdedoras (${winRate}%)`;
    } else {
      winLossEl.textContent = "Sin ventas cerradas todavía";
    }
  }

  function renderAllocation() {
    const container = document.getElementById("allocation-bars");
    const p = state.portfolio;
    if (!container || !p) return;

    const totalVal = Number(p.total_value || 0);
    const cashPct = totalVal > 0 ? (Number(p.cash || 0) / totalVal) * 100 : 100;

    const rows = [
      {
        label: "Efectivo (EUR)",
        pct: cashPct,
        amount: formatEur(p.cash),
        isCash: true,
      },
      ...(p.positions || [])
        .slice()
        .sort((a, b) => Number(b.weight_pct || 0) - Number(a.weight_pct || 0))
        .map((pos) => ({
          label: `${pos.ticker} · ${pos.name}`,
          pct: Number(pos.weight_pct || 0),
          amount: formatEur(pos.market_value),
          isCash: false,
        })),
    ];

    container.innerHTML = rows
      .map(
        (r) => `
      <div class="alloc-row">
        <div class="alloc-meta">
          <span>${escapeHtml(r.label)}</span>
          <span class="mono">${numFmt.format(r.pct)}% · ${r.amount}</span>
        </div>
        <div class="alloc-track">
          <div class="alloc-fill ${r.isCash ? "cash" : ""}" style="width: ${Math.min(100, Math.max(0, r.pct)).toFixed(1)}%"></div>
        </div>
      </div>`
      )
      .join("");
  }

  function filterSnapshotsByRange(snapshots, range) {
    if (!Array.isArray(snapshots) || snapshots.length === 0) return [];
    if (range === "ALL") return snapshots;

    const daysMap = { "7D": 7, "30D": 30, "90D": 90 };
    const days = daysMap[range] || 3650;
    const cutoff = Date.now() - days * 24 * 60 * 60 * 1000;
    const filtered = snapshots.filter((s) => new Date(s.timestamp).getTime() >= cutoff);
    return filtered.length > 0 ? filtered : snapshots.slice(-1);
  }

  function renderChart() {
    const canvas = document.getElementById("equity-chart");
    const footnote = document.getElementById("chart-footnote");
    if (!canvas || !state.history || typeof Chart === "undefined") return;

    const allSnaps = state.history.snapshots || [];
    const snaps = filterSnapshotsByRange(allSnaps, state.chartRange);
    const initialCapital = Number(state.portfolio?.initial_capital || 1000);

    const labels = snaps.map((s) => formatShortDate(s.timestamp));
    const values = snaps.map((s) => Number(s.total_value || initialCapital));
    const baseline = snaps.map(() => initialCapital);

    if (snaps.length <= 1) {
      footnote.textContent =
        "Se muestran los datos iniciales (1.000,00 €). La curva histórica se ampliará automáticamente en cada ejecución de GitHub Actions.";
    } else {
      const minVal = Math.min(...values);
      const maxVal = Math.max(...values);
      footnote.textContent = `${snaps.length} registros en el periodo · Mínimo: ${formatEur(minVal)} · Máximo: ${formatEur(maxVal)}`;
    }

    const ctx = canvas.getContext("2d");
    const gradient = ctx.createLinearGradient(0, 0, 0, 300);
    gradient.addColorStop(0, "rgba(56, 189, 248, 0.24)");
    gradient.addColorStop(1, "rgba(56, 189, 248, 0.0)");

    if (state.chart) {
      state.chart.destroy();
    }

    state.chart = new Chart(ctx, {
      type: "line",
      data: {
        labels,
        datasets: [
          {
            label: "Valor de Cartera (€)",
            data: values,
            borderColor: "#38bdf8",
            backgroundColor: gradient,
            borderWidth: 2,
            fill: true,
            tension: 0.25,
            pointRadius: snaps.length <= 2 ? 4 : 0,
            pointHoverRadius: 5,
            pointBackgroundColor: "#38bdf8",
          },
          {
            label: "Capital Inicial (1.000 €)",
            data: baseline,
            borderColor: "rgba(148, 163, 184, 0.45)",
            borderWidth: 1.4,
            borderDash: [5, 5],
            fill: false,
            pointRadius: 0,
            pointHoverRadius: 0,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: {
          mode: "index",
          intersect: false,
        },
        plugins: {
          legend: {
            display: true,
            position: "top",
            align: "end",
            labels: {
              color: "#94a3b8",
              boxWidth: 12,
              boxHeight: 2,
              font: { family: "Inter", size: 11 },
            },
          },
          tooltip: {
            backgroundColor: "#0f172a",
            borderColor: "rgba(255, 255, 255, 0.12)",
            borderWidth: 1,
            titleColor: "#eef2f6",
            bodyColor: "#cbd5e1",
            padding: 12,
            titleFont: { family: "JetBrains Mono", size: 11 },
            bodyFont: { family: "JetBrains Mono", size: 12 },
            callbacks: {
              label(context) {
                const val = context.parsed.y;
                if (context.datasetIndex === 0) {
                  const diff = val - initialCapital;
                  const pct = initialCapital > 0 ? (diff / initialCapital) * 100 : 0;
                  return ` Cartera: ${formatEur(val)} (${formatSignedPct(pct)})`;
                }
                return ` Referencia: ${formatEur(val)}`;
              },
            },
          },
        },
        scales: {
          x: {
            grid: { color: "rgba(255, 255, 255, 0.03)" },
            ticks: {
              color: "#64748b",
              maxTicksLimit: 7,
              font: { family: "JetBrains Mono", size: 10 },
            },
          },
          y: {
            grid: { color: "rgba(255, 255, 255, 0.05)" },
            ticks: {
              color: "#64748b",
              font: { family: "JetBrains Mono", size: 11 },
              callback: (v) => `${numFmt.format(v)} €`,
            },
          },
        },
      },
    });
  }

  function renderPositions() {
    const tbody = document.getElementById("positions-tbody");
    const pill = document.getElementById("positions-count-pill");
    const positions = state.portfolio?.positions || [];

    pill.textContent = `${positions.length} ${positions.length === 1 ? "activa" : "activas"}`;

    if (positions.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="7" class="empty-cell">
            100% en liquidez — El motor autónomo todavía no tiene posiciones abiertas.
          </td>
        </tr>`;
      return;
    }

    tbody.innerHTML = positions
      .map((pos) => {
        const pnlEur = Number(pos.unrealized_pnl_eur || 0);
        const pnlPct = Number(pos.unrealized_pnl_pct || 0);
        const cls = pnlEur > 0 ? "positive" : pnlEur < 0 ? "negative" : "";
        return `
        <tr>
          <td>
            <div class="asset-cell">
              <span class="asset-ticker mono">${escapeHtml(pos.ticker)}</span>
              <span class="asset-name">${escapeHtml(pos.name)}</span>
            </div>
          </td>
          <td class="num mono">${qtyFmt.format(Number(pos.quantity || 0))}</td>
          <td class="num mono">${formatEur(pos.avg_buy_price)}</td>
          <td class="num mono">${formatEur(pos.current_price)}</td>
          <td class="num mono"><strong>${formatEur(pos.market_value)}</strong></td>
          <td class="num mono ${cls}">
            <strong>${formatSignedEur(pnlEur)}</strong>
            <div style="font-size:0.74rem">${formatSignedPct(pnlPct)}</div>
          </td>
          <td class="num mono">${numFmt.format(Number(pos.weight_pct || 0))}%</td>
        </tr>`;
      })
      .join("");
  }

  function renderRadar() {
    const section = document.getElementById("radar-section");
    const grid = document.getElementById("radar-grid");
    const pill = document.getElementById("radar-count-pill");
    const snapshot = state.portfolio?.market_snapshot || [];

    if (!snapshot.length) {
      section.hidden = true;
      return;
    }

    section.hidden = false;
    const q = state.radarQuery.toLowerCase();
    const filtered = q
      ? snapshot.filter((item) =>
          `${item.ticker} ${item.name} ${item.category}`.toLowerCase().includes(q)
        )
      : snapshot;

    if (pill) {
      pill.textContent =
        q && filtered.length !== snapshot.length
          ? `${filtered.length} / ${snapshot.length} activos`
          : `${snapshot.length} activos`;
    }

    if (filtered.length === 0) {
      grid.innerHTML = `<p class="empty-state-text" style="grid-column: 1 / -1">Ningún activo coincide con "${escapeHtml(state.radarQuery)}".</p>`;
      return;
    }

    grid.innerHTML = filtered
      .map((item) => {
        const chg = Number(item.change_1d_pct || 0);
        const chgCls = chg > 0 ? "positive" : chg < 0 ? "negative" : "";
        const score = Number(item.score || 0);
        const scoreCls = score >= 0.25 ? "positive" : score <= -0.25 ? "negative" : "";
        return `
        <div class="radar-item" title="${escapeHtml(item.name)} (${escapeHtml(item.category)})">
          <div class="radar-top">
            <span class="radar-ticker mono">${escapeHtml(item.ticker)}</span>
            <span class="mono ${chgCls}" style="font-size:0.78rem">${formatSignedPct(chg)}</span>
          </div>
          <div class="radar-price mono">${formatEur(item.price_eur)} <span class="muted" style="font-size:0.7rem">· ${escapeHtml(item.category || "")}</span></div>
          <div class="radar-metrics mono">
            <span>RSI ${Number(item.rsi_14 || 50).toFixed(0)}</span>
            <span class="${scoreCls}">Score ${score >= 0 ? "+" : ""}${score.toFixed(2)}</span>
          </div>
        </div>`;
      })
      .join("");
  }

  function renderTrades() {
    const tbody = document.getElementById("trades-tbody");
    const allTrades = (state.history?.trades || []).slice().reverse();

    const filtered = allTrades.filter((t) => {
      if (state.tradeFilter !== "ALL" && t.type !== state.tradeFilter) {
        return false;
      }
      if (state.tradeQuery) {
        const q = state.tradeQuery.toLowerCase();
        const hay = `${t.ticker} ${t.name} ${t.reason} ${t.type}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (filtered.length === 0) {
      tbody.innerHTML = `
        <tr>
          <td colspan="7" class="empty-cell">
            ${
              allTrades.length === 0
                ? "Aún no se ha ejecutado ninguna operación. El bot evaluará el mercado en la próxima ejecución."
                : "Ninguna operación coincide con el filtro actual."
            }
          </td>
        </tr>`;
      return;
    }

    tbody.innerHTML = filtered
      .map((t) => {
        const isBuy = t.type === "COMPRA";
        const pnlHtml =
          !isBuy && t.realized_pnl_eur !== null && t.realized_pnl_eur !== undefined
            ? `<span class="realized-pnl-tag mono ${
                t.realized_pnl_eur >= 0 ? "positive" : "negative"
              }">Resultado neto: ${formatSignedEur(t.realized_pnl_eur)} (${formatSignedPct(
                t.realized_pnl_pct
              )})</span>`
            : "";

        return `
        <tr>
          <td class="mono" style="white-space:nowrap;font-size:0.78rem">${formatDateTime(t.timestamp)}</td>
          <td><span class="type-badge ${isBuy ? "buy" : "sell"}">${escapeHtml(t.type)}</span></td>
          <td>
            <div class="asset-cell">
              <span class="asset-ticker mono">${escapeHtml(t.ticker)}</span>
              <span class="asset-name">${escapeHtml(t.name)}</span>
            </div>
          </td>
          <td class="num mono">${qtyFmt.format(Number(t.quantity || 0))}</td>
          <td class="num mono">${formatEur(t.price)}</td>
          <td class="num mono muted">${formatEur(t.commission)}</td>
          <td class="reason-cell">
            ${escapeHtml(t.reason)}
            ${pnlHtml}
          </td>
        </tr>`;
      })
      .join("");
  }

  function renderNews() {
    const list = document.getElementById("news-list");
    const badge = document.getElementById("overall-sentiment-badge");
    const news = state.news;

    if (!news) return;

    const overall = Number(news.overall_sentiment || 0);
    const label = news.overall_sentiment_label || "Neutral";
    badge.textContent = `${label} (${overall >= 0 ? "+" : ""}${overall.toFixed(2)})`;
    badge.className = "sentiment-summary-badge";
    if (overall >= 0.15) badge.classList.add("positive");
    else if (overall <= -0.15) badge.classList.add("negative");

    const items = news.items || [];
    if (items.length === 0) {
      list.innerHTML = `
        <p class="empty-state-text">
          Todavía no hay noticias registradas. Se cargarán automáticamente cuando el bot procese los feeds RSS financieros.
        </p>`;
      return;
    }

    list.innerHTML = items
      .map((item) => {
        const s = Number(item.sentiment_score || 0);
        const sCls = s >= 0.15 ? "positive" : s <= -0.15 ? "negative" : "";
        const tickersHtml = (item.matched_tickers || [])
          .map((tk) => `<span class="ticker-chip">${escapeHtml(tk)}</span>`)
          .join("");

        const safeLink =
          item.link && /^https?:\/\//i.test(item.link) ? item.link : "#";

        return `
        <a class="news-item" href="${escapeHtml(safeLink)}" target="_blank" rel="noopener noreferrer">
          <div class="news-meta">
            <span>${escapeHtml(item.source)}</span>
            <span class="mono">${formatShortDate(item.published)}</span>
          </div>
          <h3 class="news-title">${escapeHtml(item.title)}</h3>
          <div class="news-footer">
            <div class="ticker-chips">${tickersHtml || '<span class="muted" style="font-size:0.72rem">Macro / Mercado</span>'}</div>
            <span class="news-sent ${sCls}">${escapeHtml(item.sentiment_label)} (${s >= 0 ? "+" : ""}${s.toFixed(2)})</span>
          </div>
        </a>`;
      })
      .join("");
  }

  async function loadAllData() {
    const reloadBtn = document.getElementById("reload-btn");
    reloadBtn?.classList.add("loading");
    showError("");

    try {
      const [portfolio, history, news] = await Promise.all([
        fetchJson("./data/portfolio.json"),
        fetchJson("./data/history.json"),
        fetchJson("./data/news.json"),
      ]);

      state.portfolio = portfolio;
      state.history = history;
      state.news = news;

      renderHeaderAndKpis();
      renderAllocation();
      renderChart();
      renderPositions();
      renderRadar();
      renderTrades();
      renderNews();
    } catch (err) {
      console.error(err);
      showError(
        `No se pudieron cargar los datos JSON (${err.message}). Si estás abriendo index.html localmente sin servidor web, inicia un servidor HTTP local (ej: python3 -m http.server 8000).`
      );
    } finally {
      reloadBtn?.classList.remove("loading");
    }
  }

  const TRIGGER_ENDPOINT =
    "https://fondo-autonomo-cron.roicortegosoperez.workers.dev/trigger";

  function showToast(message, variant = "") {
    const el = document.getElementById("bot-toast");
    if (!el) return;
    if (!message) {
      el.hidden = true;
      return;
    }
    el.textContent = message;
    el.className = `bot-toast${variant ? ` ${variant}` : ""}`;
    el.hidden = false;
  }

  async function triggerBotNow() {
    const btn = document.getElementById("trigger-bot-btn");
    const label = document.getElementById("trigger-bot-label");
    if (!btn || btn.disabled) return;

    const previousUpdated = state.portfolio?.last_updated || "";
    btn.disabled = true;
    btn.classList.add("running");
    if (label) label.textContent = "Lanzando bot...";
    showToast("Enviando orden al bot en GitHub Actions...");

    try {
      const resp = await fetch(TRIGGER_ENDPOINT, { method: "POST" });
      const data = await resp.json().catch(() => ({}));

      if (resp.status === 429) {
        showToast(
          data.error || "Espera unos segundos antes de volver a ejecutar el bot.",
          "warn"
        );
        return;
      }
      if (!resp.ok || !data.ok) {
        throw new Error(data.error || `HTTP ${resp.status}`);
      }

      if (label) label.textContent = "Bot ejecutándose...";
      showToast(
        "Bot activado correctamente. Consultando precios en tiempo real y noticias (~45-70s); la web se actualizará sola al terminar."
      );

      // Poll portfolio.json every 8s up to 120s until last_updated changes
      const deadline = Date.now() + 120_000;
      while (Date.now() < deadline) {
        await new Promise((r) => setTimeout(r, 8_000));
        try {
          const latest = await fetchJson("./data/portfolio.json");
          if (latest.last_updated && latest.last_updated !== previousUpdated) {
            await loadAllData();
            showToast(
              `¡Actualización completada! Último dato: ${formatDateTime(latest.last_updated)}.`,
              "success"
            );
            setTimeout(() => showToast(""), 10_000);
            return;
          }
        } catch (_) {
          // ignore transient fetch errors while GitHub Pages rebuilds
        }
      }

      await loadAllData();
      showToast(
        "El bot terminó o GitHub Pages aún está publicando los datos. Se recargará automáticamente en 60s.",
        "warn"
      );
    } catch (err) {
      console.error(err);
      showToast(`No se pudo activar el bot (${err.message}).`, "warn");
    } finally {
      btn.disabled = false;
      btn.classList.remove("running");
      if (label) label.textContent = "Ejecutar bot ahora";
    }
  }

  function bindEvents() {
    document.getElementById("trigger-bot-btn")?.addEventListener("click", triggerBotNow);
    document.getElementById("reload-btn")?.addEventListener("click", loadAllData);

    document.querySelectorAll(".range-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".range-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.chartRange = btn.dataset.range || "ALL";
        renderChart();
      });
    });

    document.querySelectorAll(".filter-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.tradeFilter = btn.dataset.filter || "ALL";
        renderTrades();
      });
    });

    document.getElementById("trade-search")?.addEventListener("input", (e) => {
      state.tradeQuery = e.target.value.trim();
      renderTrades();
    });

    document.getElementById("radar-search")?.addEventListener("input", (e) => {
      state.radarQuery = e.target.value.trim();
      renderRadar();
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    bindEvents();
    loadAllData();
    // Auto-recarga silenciosa cada 60 segundos mientras la pestaña está activa
    setInterval(() => {
      if (!document.hidden) {
        loadAllData();
      }
    }, 60_000);
  });
})();
