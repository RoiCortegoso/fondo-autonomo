#!/usr/bin/env python3
"""Autonomous simulated investment fund bot (EUR, fixed 1.00 EUR commission).

Fetches live market prices via yfinance, parses free financial RSS feeds for
news sentiment, runs a quantitative + sentiment decision engine with strict
risk and cash management, and updates data/*.json for GitHub Pages.
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import feedparser
import numpy as np
import pandas as pd
import requests
import yfinance as yf

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("aurelia_trader")

ROOT_DIR = Path(__file__).resolve().parent.parent
BOT_DIR = ROOT_DIR / "bot"
DATA_DIR = ROOT_DIR / "data"
CONFIG_PATH = BOT_DIR / "config.json"
PORTFOLIO_PATH = DATA_DIR / "portfolio.json"
HISTORY_PATH = DATA_DIR / "history.json"
NEWS_PATH = DATA_DIR / "news.json"

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; AureliaQuantBot/1.0; "
        "+https://github.com/features/actions)"
    )
}

# Bilingual (EN + ES) financial sentiment lexicon
POSITIVE_WORDS = {
    "surge", "surges", "surged", "rally", "rallies", "rallied", "gain", "gains",
    "beat", "beats", "beating", "record", "high", "highs", "growth", "upgrade",
    "upgraded", "bullish", "profit", "profits", "strong", "boost", "boosts",
    "outperform", "buy", "optimism", "rebound", "jump", "jumps", "soar", "soars",
    "expand", "expansion", "dividend", "breakthrough", "recovery", "momentum",
    "sube", "suben", "subida", "alcista", "récord", "beneficio", "beneficios",
    "crecimiento", "supera", "mejora", "rebote", "fuerte", "máximos", "repunte",
    "impulso", "gana", "ganancias", "positivo", "positiva", "expansión",
}

NEGATIVE_WORDS = {
    "plunge", "plunges", "plunged", "crash", "crashes", "drop", "drops", "fall",
    "falls", "fell", "miss", "misses", "missed", "loss", "losses", "downgrade",
    "downgraded", "bearish", "recession", "inflation", "layoffs", "cuts", "slump",
    "slumps", "weak", "selloff", "sell-off", "decline", "declines", "risk",
    "warning", "warns", "lawsuit", "tariff", "tariffs", "deficit", "volatility",
    "tumble", "tumbles", "sink", "sinks", "fear", "fears", "default", "crisis",
    "cae", "caen", "caída", "bajista", "pérdida", "pérdidas", "recesión",
    "desplome", "despidos", "recorte", "débil", "riesgo", "alerta", "tensión",
    "inflación", "aranceles", "mínimos", "negativo", "negativa", "retrocede",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("No se pudo leer %s: %s", path, exc)
        return None


def save_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    tmp_path.replace(path)


def init_portfolio(config: dict[str, Any], now_iso: str) -> dict[str, Any]:
    initial_capital = round(float(config.get("initial_capital", 1000.0)), 2)
    commission = round(float(config.get("commission_per_trade", 1.0)), 2)
    return {
        "fund_name": config.get("fund_name", "Aurelia Quant"),
        "currency": config.get("currency", "EUR"),
        "initial_capital": initial_capital,
        "commission_per_trade": commission,
        "cash": initial_capital,
        "positions_value": 0.0,
        "total_value": initial_capital,
        "total_return_eur": 0.0,
        "total_return_pct": 0.0,
        "total_commissions": 0.0,
        "total_trades": 0,
        "winning_trades": 0,
        "losing_trades": 0,
        "eur_usd_rate": 1.08,
        "last_updated": now_iso,
        "last_run_status": "INITIALIZED",
        "last_run_summary": (
            f"Cartera inicializada con {initial_capital:,.2f} € en efectivo."
        ),
        "positions": [],
        "market_snapshot": [],
    }


def init_history(initial_capital: float, now_iso: str) -> dict[str, Any]:
    return {
        "snapshots": [
            {
                "timestamp": now_iso,
                "total_value": round(initial_capital, 2),
                "cash": round(initial_capital, 2),
                "positions_value": 0.0,
                "benchmark_value": round(initial_capital, 2),
                "return_pct": 0.0,
            }
        ],
        "trades": [],
    }


def fetch_eur_usd_rate(fallback: float = 1.08) -> float:
    """Return EUR/USD rate (USD per 1 EUR) using yfinance."""
    try:
        hist = yf.Ticker("EURUSD=X").history(period="5d", interval="1d")
        if hist is not None and not hist.empty and "Close" in hist:
            val = float(hist["Close"].dropna().iloc[-1])
            if 0.5 < val < 2.5:
                logger.info("Tipo de cambio EUR/USD actualizado: %.4f", val)
                return round(val, 4)
    except Exception as exc:
        logger.warning("Error obteniendo EUR/USD (%s). Usando fallback %.4f", exc, fallback)
    return fallback


def compute_rsi(closes: pd.Series, period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    delta = closes.diff().dropna()
    gains = delta.clip(lower=0.0)
    losses = -delta.clip(upper=0.0)
    avg_gain = gains.ewm(alpha=1 / period, min_periods=period, adjust=False).mean().iloc[-1]
    avg_loss = losses.ewm(alpha=1 / period, min_periods=period, adjust=False).mean().iloc[-1]
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return float(100.0 - (100.0 / (1.0 + rs)))


def _extract_close_series(batch_df: Any, ticker: str, single_ticker: bool) -> pd.Series | None:
    if batch_df is None or getattr(batch_df, "empty", True):
        return None
    try:
        if single_ticker:
            if "Close" in batch_df:
                return batch_df["Close"].dropna()
            return None
        if isinstance(batch_df.columns, pd.MultiIndex):
            if ticker in batch_df.columns.get_level_values(0):
                sub = batch_df[ticker]
                if "Close" in sub:
                    return sub["Close"].dropna()
        elif "Close" in batch_df:
            return batch_df["Close"].dropna()
    except Exception:
        return None
    return None


KRAKEN_PAIR_MAP = {
    "BTC-EUR": ("XBTEUR", "XXBTZEUR"),
    "ETH-EUR": ("ETHEUR", "XETHZEUR"),
    "SOL-EUR": ("SOLEUR", "SOLEUR"),
    "XRP-EUR": ("XRPEUR", "XXRPZEUR"),
    "ADA-EUR": ("ADAEUR", "ADAEUR"),
    "LINK-EUR": ("LINKEUR", "LINKEUR"),
}


def fetch_kraken_live_crypto_eur() -> dict[str, float]:
    """Fetch real-time second-by-second EUR spot prices from Kraken public API."""
    live_prices: dict[str, float] = {}
    pairs_param = ",".join(pair[0] for pair in KRAKEN_PAIR_MAP.values())
    try:
        resp = requests.get(
            f"https://api.kraken.com/0/public/Ticker?pair={pairs_param}",
            headers=HTTP_HEADERS,
            timeout=8,
        )
        resp.raise_for_status()
        payload = resp.json()
        result = payload.get("result", {})
        for ticker, (req_pair, resp_key) in KRAKEN_PAIR_MAP.items():
            entry = result.get(resp_key) or result.get(req_pair)
            if entry and "c" in entry and entry["c"]:
                val = float(entry["c"][0])
                if val > 0:
                    live_prices[ticker] = val
        if live_prices:
            logger.info("Precios cripto en tiempo real (Kraken): %d activos", len(live_prices))
    except Exception as exc:
        logger.warning("No se pudo consultar Kraken en tiempo real (%s).", exc)
    return live_prices


def fetch_intraday_live_prices(tickers: list[str]) -> dict[str, float]:
    """Fetch 1-minute live intraday (including pre/post-market) prices via yfinance."""
    live_map: dict[str, float] = {}
    chunk_size = 50
    for i in range(0, len(tickers), chunk_size):
        chunk = tickers[i : i + chunk_size]
        single = len(chunk) == 1
        try:
            df = yf.download(
                tickers=chunk,
                period="1d",
                interval="1m",
                prepost=True,
                group_by="ticker",
                threads=True,
                progress=False,
                auto_adjust=True,
            )
            for t in chunk:
                s = _extract_close_series(df, t, single)
                if s is not None and len(s) > 0:
                    val = float(s.iloc[-1])
                    if val > 0 and not np.isnan(val):
                        live_map[t] = val
        except Exception as exc:
            logger.warning("Descarga intradía 1m lote %d falló (%s).", i // chunk_size + 1, exc)
    if live_map:
        logger.info("Precios intradía 1m actualizados: %d activos", len(live_map))
    return live_map


def fetch_market_data(
    assets: list[dict[str, Any]], eur_usd_rate: float
) -> dict[str, dict[str, Any]]:
    """Fetch price history + real-time spot/intraday prices and compute indicators."""
    market_data: dict[str, dict[str, Any]] = {}
    if not assets:
        return market_data

    # 1. Daily 4-month bars in chunks of 50 for SMA / RSI / Momentum
    chunk_size = 50
    closes_map: dict[str, pd.Series] = {}
    all_tickers = [a["ticker"] for a in assets]
    for i in range(0, len(all_tickers), chunk_size):
        chunk = all_tickers[i : i + chunk_size]
        single = len(chunk) == 1
        try:
            batch_df = yf.download(
                tickers=chunk,
                period="4mo",
                interval="1d",
                group_by="ticker",
                threads=True,
                progress=False,
                auto_adjust=True,
            )
            for t in chunk:
                s = _extract_close_series(batch_df, t, single)
                if s is not None and len(s) >= 20:
                    closes_map[t] = s
        except Exception as exc:
            logger.warning("Descarga en lote %d falló (%s).", i // chunk_size + 1, exc)

    # 2. Real-time spot/intraday layer (Kraken for crypto + Yahoo 1m prepost for stocks/ETFs)
    kraken_live = fetch_kraken_live_crypto_eur()
    intraday_live = fetch_intraday_live_prices(all_tickers)

    for asset in assets:
        ticker = asset["ticker"]
        currency = asset.get("currency", "EUR").upper()
        try:
            closes = closes_map.get(ticker)
            if closes is None or len(closes) < 20:
                hist = yf.Ticker(ticker).history(period="4mo", interval="1d")
                if hist is not None and not hist.empty and "Close" in hist:
                    closes = hist["Close"].dropna()

            if closes is None or len(closes) < 20:
                logger.warning("Datos insuficientes para %s", ticker)
                continue

            closes = closes.copy()
            live_override = kraken_live.get(ticker) or intraday_live.get(ticker)
            if live_override and live_override > 0:
                closes.iloc[-1] = live_override

            native_price = float(closes.iloc[-1])
            prev_close = float(closes.iloc[-2]) if len(closes) >= 2 else native_price
            price_eur = native_price / eur_usd_rate if currency == "USD" else native_price

            if price_eur <= 0 or np.isnan(price_eur):
                continue

            sma_10 = float(closes.tail(10).mean())
            sma_20 = float(closes.tail(20).mean())
            sma_50 = float(closes.tail(50).mean()) if len(closes) >= 50 else sma_20
            rsi_14 = compute_rsi(closes, 14)
            ref_5d = float(closes.iloc[-6]) if len(closes) >= 6 else prev_close
            momentum_5d = ((native_price - ref_5d) / ref_5d) * 100.0 if ref_5d > 0 else 0.0
            change_1d_pct = ((native_price - prev_close) / prev_close) * 100.0 if prev_close > 0 else 0.0

            returns = closes.pct_change().dropna().tail(20)
            volatility_20d = float(returns.std() * np.sqrt(252) * 100.0) if len(returns) >= 5 else 20.0

            market_data[ticker] = {
                "ticker": ticker,
                "name": asset["name"],
                "category": asset.get("category", "General"),
                "currency": currency,
                "native_price": round(native_price, 4),
                "price_eur": round(price_eur, 4),
                "change_1d_pct": round(change_1d_pct, 2),
                "sma_10": round(sma_10, 4),
                "sma_20": round(sma_20, 4),
                "sma_50": round(sma_50, 4),
                "rsi_14": round(rsi_14, 2),
                "momentum_5d": round(momentum_5d, 2),
                "volatility_20d": round(volatility_20d, 2),
                "above_sma20": native_price > sma_20,
                "above_sma50": native_price > sma_50,
            }
            logger.info(
                "Datos %s: %.2f € (%.2f %s) | 1d: %+.2f%% | RSI: %.1f",
                ticker, price_eur, native_price, currency, change_1d_pct, rsi_14
            )
        except Exception as exc:
            logger.warning("Fallo al descargar %s: %s", ticker, exc)

    return market_data


def clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def score_text_sentiment(text: str) -> float:
    """Return lexicon sentiment score in [-1.0, +1.0]."""
    tokens = re.findall(r"[a-zA-ZáéíóúÁÉÍÓÚñÑüÜ-]+", text.lower())
    if not tokens:
        return 0.0
    pos = sum(1 for tok in tokens if tok in POSITIVE_WORDS)
    neg = sum(1 for tok in tokens if tok in NEGATIVE_WORDS)
    total = pos + neg
    if total == 0:
        return 0.0
    raw_score = (pos - neg) / max(total, 2)
    return round(max(-1.0, min(1.0, raw_score)), 3)


def sentiment_label(score: float) -> str:
    if score >= 0.15:
        return "Positivo"
    if score <= -0.15:
        return "Negativo"
    return "Neutral"


def parse_feed_date(entry: Any, fallback_iso: str) -> str:
    for field in ("published", "updated"):
        raw = entry.get(field)
        if raw:
            try:
                dt = parsedate_to_datetime(raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except (TypeError, ValueError):
                pass
    return fallback_iso


def fetch_news_and_sentiment(
    config: dict[str, Any], now_iso: str
) -> tuple[dict[str, Any], dict[str, float], float]:
    """Fetch RSS headlines, score sentiment, and map relevance to tracked assets."""
    feeds = config.get("rss_feeds", [])
    assets = config.get("assets", [])
    max_items = int(config.get("max_news_items", 25))

    seen_titles: set[str] = set()
    items: list[dict[str, Any]] = []
    sources_ok = 0

    for feed_cfg in feeds:
        source_name = feed_cfg["name"]
        url = feed_cfg["url"]
        try:
            resp = requests.get(url, headers=HTTP_HEADERS, timeout=10)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
            sources_ok += 1
            for entry in parsed.entries[:12]:
                title = clean_text(entry.get("title"))
                if not title or title.lower() in seen_titles:
                    continue
                seen_titles.add(title.lower())

                summary = clean_text(entry.get("summary") or entry.get("description"))
                if len(summary) > 220:
                    summary = summary[:217].rstrip() + "..."

                combined = f"{title} {summary}".lower()
                score = score_text_sentiment(combined)

                matched_tickers: list[str] = []
                for asset in assets:
                    ticker = asset["ticker"]
                    keywords = [kw.lower() for kw in asset.get("keywords", [])]
                    if any(kw in combined for kw in keywords):
                        matched_tickers.append(ticker)

                items.append(
                    {
                        "title": title,
                        "source": source_name,
                        "published": parse_feed_date(entry, now_iso),
                        "link": entry.get("link", ""),
                        "sentiment_score": score,
                        "sentiment_label": sentiment_label(score),
                        "matched_tickers": matched_tickers,
                        "summary": summary,
                    }
                )
        except Exception as exc:
            logger.warning("Error leyendo RSS %s (%s): %s", source_name, url, exc)

    items.sort(key=lambda x: x["published"], reverse=True)
    items = items[:max_items]

    if items:
        overall_sentiment = round(
            float(np.mean([it["sentiment_score"] for it in items])), 3
        )
    else:
        overall_sentiment = 0.0

    ticker_scores: dict[str, list[float]] = {a["ticker"]: [] for a in assets}
    for it in items:
        for t in it["matched_tickers"]:
            if t in ticker_scores:
                ticker_scores[t].append(it["sentiment_score"])

    ticker_sentiment: dict[str, float] = {}
    for ticker, scores in ticker_scores.items():
        if scores:
            # Blend asset-specific sentiment (75%) with macro market sentiment (25%)
            ticker_sentiment[ticker] = round(
                0.75 * float(np.mean(scores)) + 0.25 * overall_sentiment, 3
            )
        else:
            ticker_sentiment[ticker] = overall_sentiment

    news_payload = {
        "last_updated": now_iso,
        "overall_sentiment": overall_sentiment,
        "overall_sentiment_label": sentiment_label(overall_sentiment),
        "sources_checked": sources_ok,
        "items": items,
    }
    return news_payload, ticker_sentiment, overall_sentiment


def compute_asset_signal(
    data: dict[str, Any], sentiment_score: float, weights: dict[str, float]
) -> tuple[float, dict[str, float]]:
    """Compute composite quantitative + news score in [-1.0, +1.0]."""
    price = data["native_price"]
    sma_10 = data["sma_10"]
    sma_20 = data["sma_20"]
    sma_50 = data["sma_50"]
    rsi = data["rsi_14"]
    mom_5d = data["momentum_5d"]

    # 1. Trend score: price vs SMA20 & SMA50 + SMA10 vs SMA20
    trend_score = 0.0
    trend_score += 0.40 if price > sma_20 else -0.40
    trend_score += 0.35 if price > sma_50 else -0.35
    trend_score += 0.25 if sma_10 > sma_20 else -0.25

    # 2. RSI score: oversold bullish, healthy uptrend mildly bullish, overbought bearish
    if rsi < 32:
        rsi_score = 0.85
    elif rsi < 45:
        rsi_score = 0.45
    elif rsi <= 62:
        rsi_score = 0.20
    elif rsi <= 72:
        rsi_score = -0.25
    else:
        rsi_score = -0.80

    # 3. Momentum 5d score (clamped and normalized)
    mom_score = max(-1.0, min(1.0, mom_5d / 6.0))

    # 4. News sentiment score already in [-1.0, 1.0]
    sent_score = max(-1.0, min(1.0, sentiment_score))

    w_trend = float(weights.get("trend", 0.35))
    w_rsi = float(weights.get("rsi", 0.25))
    w_mom = float(weights.get("momentum", 0.20))
    w_sent = float(weights.get("sentiment", 0.20))

    composite = (
        w_trend * trend_score
        + w_rsi * rsi_score
        + w_mom * mom_score
        + w_sent * sent_score
    )
    composite = round(max(-1.0, min(1.0, composite)), 3)

    breakdown = {
        "trend": round(trend_score, 3),
        "rsi": round(rsi_score, 3),
        "momentum": round(mom_score, 3),
        "sentiment": round(sent_score, 3),
    }
    return composite, breakdown


def update_positions_valuation(
    portfolio: dict[str, Any],
    market_data: dict[str, dict[str, Any]],
    scores: dict[str, float],
) -> None:
    """Refresh live market values, P&L, and weights for all open positions."""
    positions_value = 0.0
    for pos in portfolio["positions"]:
        ticker = pos["ticker"]
        m = market_data.get(ticker)
        if m:
            pos["current_price"] = round(m["price_eur"], 4)
            pos["native_price"] = round(m["native_price"], 4)
        qty = float(pos["quantity"])
        cur_price = float(pos["current_price"])
        avg_price = float(pos["avg_buy_price"])

        market_value = round(qty * cur_price, 2)
        cost_basis = round(qty * avg_price, 2)
        pnl_eur = round(market_value - cost_basis, 2)
        pnl_pct = round(((cur_price - avg_price) / avg_price) * 100.0, 2) if avg_price > 0 else 0.0

        pos["market_value"] = market_value
        pos["cost_basis"] = cost_basis
        pos["unrealized_pnl_eur"] = pnl_eur
        pos["unrealized_pnl_pct"] = pnl_pct
        if ticker in scores:
            pos["last_signal_score"] = scores[ticker]
        positions_value += market_value

    positions_value = round(positions_value, 2)
    cash = round(float(portfolio["cash"]), 2)
    total_value = round(cash + positions_value, 2)
    initial_capital = float(portfolio["initial_capital"])

    portfolio["cash"] = cash
    portfolio["positions_value"] = positions_value
    portfolio["total_value"] = total_value
    portfolio["total_return_eur"] = round(total_value - initial_capital, 2)
    portfolio["total_return_pct"] = (
        round(((total_value - initial_capital) / initial_capital) * 100.0, 2)
        if initial_capital > 0
        else 0.0
    )

    for pos in portfolio["positions"]:
        pos["weight_pct"] = (
            round((pos["market_value"] / total_value) * 100.0, 2)
            if total_value > 0
            else 0.0
        )


def hours_since(ts_iso: str | None, now_dt: datetime) -> float:
    dt = parse_iso_utc(ts_iso)
    if dt is None:
        return 9999.0
    return (now_dt - dt).total_seconds() / 3600.0


def recently_sold(
    ticker: str, trades: list[dict[str, Any]], now_dt: datetime, cooldown_hours: float
) -> bool:
    for tr in reversed(trades):
        if tr.get("ticker") == ticker and tr.get("type") == "VENTA":
            if hours_since(tr.get("timestamp"), now_dt) < cooldown_hours:
                return True
            return False
    return False


EU_SUFFIXES = (".MC", ".DE", ".PA", ".AS", ".MI", ".L", ".SW")


def is_asset_market_open(ticker: str, category: str, now_dt: datetime) -> bool:
    """Return True if the asset's exchange is open at now_dt (UTC).

    Crypto trades 24/7. European and US stocks/ETFs trade Monday-Friday during
    their respective market windows so weekend/overnight runs never execute
    stale stock prices while still protecting crypto and updating news 24/7.
    """
    t = ticker.upper()
    if category.lower() == "cripto" or t.endswith("-EUR") or t.endswith("-USD"):
        return True

    # Weekend: traditional exchanges closed
    if now_dt.weekday() >= 5:
        return False

    minutes_utc = now_dt.hour * 60 + now_dt.minute
    if any(t.endswith(sfx) for sfx in EU_SUFFIXES):
        # European exchanges: 07:00 - 17:00 UTC (covers CET/CEST)
        return 7 * 60 <= minutes_utc <= 17 * 60

    # US exchanges: 13:00 - 21:15 UTC (covers EST/EDT)
    return 13 * 60 <= minutes_utc <= 21 * 60 + 15


def active_markets_label(now_dt: datetime) -> str:
    active = ["Cripto 24/7"]
    if now_dt.weekday() < 5:
        minutes_utc = now_dt.hour * 60 + now_dt.minute
        if 7 * 60 <= minutes_utc <= 17 * 60:
            active.append("Europa")
        if 13 * 60 <= minutes_utc <= 21 * 60 + 15:
            active.append("EEUU")
    return ", ".join(active)


def execute_trading_cycle(
    portfolio: dict[str, Any],
    history: dict[str, Any],
    market_data: dict[str, dict[str, Any]],
    ticker_sentiment: dict[str, float],
    config: dict[str, Any],
    now_iso: str,
) -> list[dict[str, Any]]:
    """Run quantitative + sentiment decision engine with strict cash/commission rules."""
    strategy = config["strategy"]
    commission = round(float(config.get("commission_per_trade", 1.0)), 2)
    min_order_eur = float(strategy.get("min_order_eur", 50.0))
    target_weight_pct = float(strategy.get("target_position_weight_pct", 18.0))
    max_weight_pct = float(strategy.get("max_position_weight_pct", 25.0))
    max_open_positions = int(strategy.get("max_open_positions", 5))
    max_trades_per_run = int(strategy.get("max_trades_per_run", 2))
    stop_loss_pct = float(strategy.get("stop_loss_pct", 6.0))
    take_profit_pct = float(strategy.get("take_profit_pct", 12.0))
    buy_threshold = float(strategy.get("buy_score_threshold", 0.28))
    sell_threshold = float(strategy.get("sell_score_threshold", -0.25))
    min_hold_hours = float(strategy.get("min_hold_hours", 12.0))
    rebuy_cooldown_hours = float(strategy.get("rebuy_cooldown_hours", 24.0))
    weights = strategy.get("weights", {})

    now_dt = parse_iso_utc(now_iso) or datetime.now(timezone.utc)

    # Compute scores for all available market assets
    scores: dict[str, float] = {}
    breakdowns: dict[str, dict[str, float]] = {}
    for ticker, m in market_data.items():
        s, b = compute_asset_signal(m, ticker_sentiment.get(ticker, 0.0), weights)
        scores[ticker] = s
        breakdowns[ticker] = b

    # Refresh current valuation before making decisions
    update_positions_valuation(portfolio, market_data, scores)

    executed_trades: list[dict[str, Any]] = []
    trades_count = len(history["trades"])

    # --- STEP 1: EVALUATE SELLS (Risk Management + Bearish Signals) ---
    remaining_positions: list[dict[str, Any]] = []
    for pos in portfolio["positions"]:
        ticker = pos["ticker"]
        m = market_data.get(ticker)
        if not m or len(executed_trades) >= max_trades_per_run:
            remaining_positions.append(pos)
            continue

        if not is_asset_market_open(ticker, pos.get("category", ""), now_dt):
            remaining_positions.append(pos)
            continue

        pnl_pct = float(pos["unrealized_pnl_pct"])
        score = scores.get(ticker, 0.0)
        held_hours = hours_since(pos.get("opened_at"), now_dt)

        sell_reason: str | None = None
        if pnl_pct <= -stop_loss_pct:
            sell_reason = (
                f"Stop-Loss activado ({pnl_pct:+.2f}% <= -{stop_loss_pct:.1f}%): "
                f"cierre de protección de capital. Precio actual {m['price_eur']:.2f} €."
            )
        elif pnl_pct >= take_profit_pct:
            sell_reason = (
                f"Take-Profit alcanzado ({pnl_pct:+.2f}% >= +{take_profit_pct:.1f}%): "
                f"consolidación de beneficios. Precio actual {m['price_eur']:.2f} €."
            )
        elif score <= sell_threshold and held_hours >= min_hold_hours:
            sent = ticker_sentiment.get(ticker, 0.0)
            sell_reason = (
                f"Señal bajista ({score:+.2f} <= {sell_threshold:+.2f}): "
                f"RSI {m['rsi_14']:.1f}, mom. 5d {m['momentum_5d']:+.2f}%, "
                f"sentimiento noticias {sent:+.2f}."
            )

        if sell_reason:
            qty = float(pos["quantity"])
            price_eur = float(m["price_eur"])
            gross_amount = round(qty * price_eur, 2)

            # Ensure sale proceeds cover the 1.00 EUR commission (no negative cash)
            if gross_amount <= commission:
                logger.warning(
                    "Omitiendo venta de %s: valor bruto %.2f € <= comisión %.2f €",
                    ticker, gross_amount, commission
                )
                remaining_positions.append(pos)
                continue

            net_proceeds = round(gross_amount - commission, 2)
            cost_basis = round(qty * float(pos["avg_buy_price"]), 2)
            realized_pnl_eur = round(net_proceeds - cost_basis, 2)
            realized_pnl_pct = (
                round((realized_pnl_eur / cost_basis) * 100.0, 2)
                if cost_basis > 0
                else 0.0
            )

            portfolio["cash"] = round(float(portfolio["cash"]) + net_proceeds, 2)
            portfolio["total_commissions"] = round(
                float(portfolio["total_commissions"]) + commission, 2
            )
            portfolio["total_trades"] = int(portfolio["total_trades"]) + 1
            if realized_pnl_eur >= 0:
                portfolio["winning_trades"] = int(portfolio["winning_trades"]) + 1
            else:
                portfolio["losing_trades"] = int(portfolio["losing_trades"]) + 1

            trades_count += 1
            trade_record = {
                "id": f"TRD-{trades_count:04d}",
                "timestamp": now_iso,
                "type": "VENTA",
                "ticker": ticker,
                "name": pos["name"],
                "quantity": round(qty, 6),
                "price": round(price_eur, 4),
                "gross_amount": gross_amount,
                "commission": commission,
                "net_cash_flow": net_proceeds,
                "realized_pnl_eur": realized_pnl_eur,
                "realized_pnl_pct": realized_pnl_pct,
                "reason": sell_reason,
                "score": score,
            }
            history["trades"].append(trade_record)
            executed_trades.append(trade_record)
            logger.info(
                "VENTA %s | qty=%.6f @ %.2f € | bruto=%.2f € | P&L=%+.2f €",
                ticker, qty, price_eur, gross_amount, realized_pnl_eur
            )
        else:
            remaining_positions.append(pos)

    portfolio["positions"] = remaining_positions
    update_positions_valuation(portfolio, market_data, scores)

    # --- STEP 2: EVALUATE BUYS (Ranked Quantitative + News Candidates) ---
    if len(executed_trades) < max_trades_per_run:
        candidates = sorted(
            [
                (ticker, sc)
                for ticker, sc in scores.items()
                if sc >= buy_threshold
                and ticker in market_data
                and is_asset_market_open(ticker, market_data[ticker].get("category", ""), now_dt)
            ],
            key=lambda x: x[1],
            reverse=True,
        )

        for ticker, score in candidates:
            if len(executed_trades) >= max_trades_per_run:
                break

            cash = float(portfolio["cash"])
            if cash < min_order_eur + commission:
                logger.info(
                    "Efectivo insuficiente (%.2f €) para orden mínima (%.2f € + %.2f € comisión).",
                    cash, min_order_eur, commission
                )
                break

            if recently_sold(ticker, history["trades"], now_dt, rebuy_cooldown_hours):
                logger.info("Cooldown activo para %s tras venta reciente.", ticker)
                continue

            existing_pos = next(
                (p for p in portfolio["positions"] if p["ticker"] == ticker), None
            )
            if existing_pos is None and len(portfolio["positions"]) >= max_open_positions:
                continue

            total_val = float(portfolio["total_value"])
            max_allowed_eur = round(total_val * (max_weight_pct / 100.0), 2)
            current_pos_val = float(existing_pos["market_value"]) if existing_pos else 0.0
            remaining_room_eur = round(max_allowed_eur - current_pos_val, 2)

            if remaining_room_eur < min_order_eur:
                continue

            target_order_eur = round(total_val * (target_weight_pct / 100.0), 2)
            max_spendable_for_order = round(cash - commission, 2)

            order_eur = min(target_order_eur, remaining_room_eur, max_spendable_for_order)
            order_eur = round(order_eur, 2)

            if order_eur < min_order_eur:
                continue

            m = market_data[ticker]
            price_eur = float(m["price_eur"])
            if price_eur <= 0:
                continue

            qty = round(order_eur / price_eur, 6)
            gross_amount = round(qty * price_eur, 2)

            # Strict safeguard: NEVER spend more than available cash
            if gross_amount + commission > cash:
                qty = round((cash - commission - 0.01) / price_eur, 6)
                gross_amount = round(qty * price_eur, 2)

            if qty <= 0 or gross_amount < min_order_eur or gross_amount + commission > cash:
                continue

            total_debit = round(gross_amount + commission, 2)
            portfolio["cash"] = round(cash - total_debit, 2)
            portfolio["total_commissions"] = round(
                float(portfolio["total_commissions"]) + commission, 2
            )
            portfolio["total_trades"] = int(portfolio["total_trades"]) + 1

            if existing_pos is not None:
                old_qty = float(existing_pos["quantity"])
                old_cost = old_qty * float(existing_pos["avg_buy_price"])
                new_qty = round(old_qty + qty, 6)
                new_avg = round((old_cost + gross_amount) / new_qty, 4)
                existing_pos["quantity"] = new_qty
                existing_pos["avg_buy_price"] = new_avg
            else:
                portfolio["positions"].append(
                    {
                        "ticker": ticker,
                        "name": m["name"],
                        "category": m["category"],
                        "currency": m["currency"],
                        "quantity": qty,
                        "avg_buy_price": round(price_eur, 4),
                        "current_price": round(price_eur, 4),
                        "native_price": round(m["native_price"], 4),
                        "market_value": gross_amount,
                        "cost_basis": gross_amount,
                        "unrealized_pnl_eur": 0.0,
                        "unrealized_pnl_pct": 0.0,
                        "weight_pct": 0.0,
                        "opened_at": now_iso,
                        "last_signal_score": score,
                    }
                )

            sent = ticker_sentiment.get(ticker, 0.0)
            trend_txt = "precio > SMA20" if m["above_sma20"] else "rebote técnico"
            reason = (
                f"Señal alcista ({score:+.2f} >= {buy_threshold:+.2f}): {trend_txt}, "
                f"RSI {m['rsi_14']:.1f}, mom. 5d {m['momentum_5d']:+.2f}%, "
                f"sentimiento noticias {sent:+.2f}."
            )

            trades_count += 1
            trade_record = {
                "id": f"TRD-{trades_count:04d}",
                "timestamp": now_iso,
                "type": "COMPRA",
                "ticker": ticker,
                "name": m["name"],
                "quantity": qty,
                "price": round(price_eur, 4),
                "gross_amount": gross_amount,
                "commission": commission,
                "net_cash_flow": -total_debit,
                "realized_pnl_eur": None,
                "realized_pnl_pct": None,
                "reason": reason,
                "score": score,
            }
            history["trades"].append(trade_record)
            executed_trades.append(trade_record)
            logger.info(
                "COMPRA %s | qty=%.6f @ %.2f € | bruto=%.2f € | comisión=%.2f €",
                ticker, qty, price_eur, gross_amount, commission
            )

            update_positions_valuation(portfolio, market_data, scores)

    # Build compact market radar snapshot for dashboard
    snapshot_list = []
    for asset in config.get("assets", []):
        t = asset["ticker"]
        if t in market_data:
            m = market_data[t]
            snapshot_list.append(
                {
                    "ticker": t,
                    "name": m["name"],
                    "category": m["category"],
                    "price_eur": round(m["price_eur"], 2),
                    "change_1d_pct": m["change_1d_pct"],
                    "rsi_14": m["rsi_14"],
                    "momentum_5d": m["momentum_5d"],
                    "sentiment": ticker_sentiment.get(t, 0.0),
                    "score": scores.get(t, 0.0),
                    "above_sma20": m["above_sma20"],
                }
            )
    snapshot_list.sort(key=lambda x: x["score"], reverse=True)
    portfolio["market_snapshot"] = snapshot_list

    update_positions_valuation(portfolio, market_data, scores)
    return executed_trades


def run_bot(dry_run: bool = False) -> None:
    now_iso = utc_now_iso()
    config = load_json(CONFIG_PATH)
    if not config:
        raise RuntimeError(f"No se encontró configuración válida en {CONFIG_PATH}")

    portfolio = load_json(PORTFOLIO_PATH)
    if not portfolio:
        logger.info("portfolio.json no existe. Inicializando con capital inicial...")
        portfolio = init_portfolio(config, now_iso)

    history = load_json(HISTORY_PATH)
    if not history or "snapshots" not in history or "trades" not in history:
        history = init_history(float(portfolio["initial_capital"]), now_iso)

    eur_usd_rate = fetch_eur_usd_rate(float(portfolio.get("eur_usd_rate", 1.08)))
    portfolio["eur_usd_rate"] = eur_usd_rate

    market_data = fetch_market_data(config.get("assets", []), eur_usd_rate)
    news_payload, ticker_sentiment, overall_sentiment = fetch_news_and_sentiment(
        config, now_iso
    )

    if not market_data:
        logger.warning("No se pudieron obtener datos de mercado en esta ejecución.")
        portfolio["last_updated"] = now_iso
        portfolio["last_run_status"] = "PARTIAL_NETWORK_ERROR"
        portfolio["last_run_summary"] = (
            "Sin conexión a cotizaciones en esta ejecución. Se mantienen posiciones actuales."
        )
        if not dry_run:
            save_json(PORTFOLIO_PATH, portfolio)
            save_json(NEWS_PATH, news_payload)
        return

    executed_trades = execute_trading_cycle(
        portfolio=portfolio,
        history=history,
        market_data=market_data,
        ticker_sentiment=ticker_sentiment,
        config=config,
        now_iso=now_iso,
    )

    now_dt = parse_iso_utc(now_iso) or datetime.now(timezone.utc)
    markets_txt = active_markets_label(now_dt)
    portfolio["last_updated"] = now_iso
    portfolio["last_run_status"] = "OK"
    if executed_trades:
        summary_parts = [
            f"{t['type']} {t['ticker']} ({t['gross_amount']:.2f} €)"
            for t in executed_trades
        ]
        portfolio["last_run_summary"] = (
            f"Ejecutadas {len(executed_trades)} operación(es): "
            + ", ".join(summary_parts)
            + f". Mercados activos: {markets_txt}. "
            + f"Sentimiento global: {sentiment_label(overall_sentiment)} ({overall_sentiment:+.2f})."
        )
    else:
        portfolio["last_run_summary"] = (
            f"Mercado analizado ({len(market_data)} activos, {len(news_payload['items'])} noticias). "
            f"Mercados activos: {markets_txt}. "
            f"Sin operaciones bajo las reglas de riesgo actuales. "
            f"Sentimiento global: {sentiment_label(overall_sentiment)} ({overall_sentiment:+.2f})."
        )

    # Append equity curve snapshot
    history["snapshots"].append(
        {
            "timestamp": now_iso,
            "total_value": portfolio["total_value"],
            "cash": portfolio["cash"],
            "positions_value": portfolio["positions_value"],
            "benchmark_value": portfolio["initial_capital"],
            "return_pct": portfolio["total_return_pct"],
        }
    )
    max_snaps = int(config.get("max_history_snapshots", 2000))
    if len(history["snapshots"]) > max_snaps:
        history["snapshots"] = history["snapshots"][-max_snaps:]

    if dry_run:
        logger.info("[DRY-RUN] Resumen: %s", portfolio["last_run_summary"])
        logger.info(
            "[DRY-RUN] Total: %.2f € | Efectivo: %.2f € | Posiciones: %d | Comisiones: %.2f €",
            portfolio["total_value"],
            portfolio["cash"],
            len(portfolio["positions"]),
            portfolio["total_commissions"],
        )
        return

    save_json(PORTFOLIO_PATH, portfolio)
    save_json(HISTORY_PATH, history)
    save_json(NEWS_PATH, news_payload)
    logger.info("Actualización completada: %s", portfolio["last_run_summary"])


def main() -> None:
    parser = argparse.ArgumentParser(description="Aurelia Quant Autonomous Trading Bot")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Ejecuta el análisis sin sobrescribir los archivos data/*.json",
    )
    args = parser.parse_args()
    run_bot(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
