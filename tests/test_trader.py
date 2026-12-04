import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bot"))

import trader  # noqa: E402


def make_config():
    return {
        "fund_name": "Test Quant",
        "currency": "EUR",
        "initial_capital": 1000.0,
        "commission_per_trade": 1.0,
        "strategy": {
            "min_order_eur": 50.0,
            "target_position_weight_pct": 18.0,
            "max_position_weight_pct": 25.0,
            "max_open_positions": 5,
            "max_trades_per_run": 2,
            "stop_loss_pct": 6.0,
            "take_profit_pct": 12.0,
            "buy_score_threshold": 0.25,
            "sell_score_threshold": -0.25,
            "min_hold_hours": 12,
            "rebuy_cooldown_hours": 24,
            "weights": {
                "trend": 0.35,
                "rsi": 0.25,
                "momentum": 0.20,
                "sentiment": 0.20,
            },
        },
        "assets": [
            {"ticker": "SPY", "name": "SPDR S&P 500", "category": "ETF", "currency": "USD"},
            {"ticker": "AAPL", "name": "Apple Inc.", "category": "Tech", "currency": "USD"},
            {"ticker": "SAN.MC", "name": "Banco Santander", "category": "IBEX", "currency": "EUR"},
        ],
    }


def make_bullish_market(ticker, name, price_eur=100.0):
    return {
        "ticker": ticker,
        "name": name,
        "category": "Test",
        "currency": "EUR",
        "native_price": price_eur,
        "price_eur": price_eur,
        "change_1d_pct": 1.5,
        "sma_10": price_eur * 0.98,
        "sma_20": price_eur * 0.95,
        "sma_50": price_eur * 0.90,
        "rsi_14": 42.0,
        "momentum_5d": 4.0,
        "volatility_20d": 15.0,
        "above_sma20": True,
        "above_sma50": True,
    }


class TestAutonomousTrader(unittest.TestCase):
    def test_init_portfolio_defaults(self):
        cfg = make_config()
        p = trader.init_portfolio(cfg, "2026-12-04T17:00:00Z")
        self.assertEqual(p["cash"], 1000.0)
        self.assertEqual(p["total_value"], 1000.0)
        self.assertEqual(p["commission_per_trade"], 1.0)
        self.assertEqual(len(p["positions"]), 0)

    def test_buy_enforces_commission_and_cash_limits(self):
        cfg = make_config()
        now_iso = "2026-12-04T17:00:00Z"
        p = trader.init_portfolio(cfg, now_iso)
        h = trader.init_history(1000.0, now_iso)

        market = {
            "SPY": make_bullish_market("SPY", "SPDR S&P 500", 100.0),
            "AAPL": make_bullish_market("AAPL", "Apple Inc.", 200.0),
        }
        sentiment = {"SPY": 0.5, "AAPL": 0.4}

        trades = trader.execute_trading_cycle(p, h, market, sentiment, cfg, now_iso)
        self.assertEqual(len(trades), 2)
        self.assertEqual(p["total_commissions"], 2.0)
        self.assertGreaterEqual(p["cash"], 0.0)
        # Total value should be 1000 - 2 EUR commissions (since prices haven't moved yet)
        self.assertAlmostEqual(p["total_value"], 998.0, places=2)
        for tr in trades:
            self.assertEqual(tr["type"], "COMPRA")
            self.assertEqual(tr["commission"], 1.0)
            self.assertGreaterEqual(tr["gross_amount"], 50.0)

    def test_never_spends_more_than_cash_or_below_min_order(self):
        cfg = make_config()
        now_iso = "2026-12-04T17:00:00Z"
        p = trader.init_portfolio(cfg, now_iso)
        # Only 50.50 EUR cash: cannot cover 50.00 min order + 1.00 commission
        p["cash"] = 50.50
        p["total_value"] = 50.50
        h = trader.init_history(1000.0, now_iso)

        market = {"SPY": make_bullish_market("SPY", "SPDR S&P 500", 100.0)}
        trades = trader.execute_trading_cycle(p, h, market, {"SPY": 0.8}, cfg, now_iso)
        self.assertEqual(len(trades), 0)
        self.assertEqual(p["cash"], 50.50)

    def test_stop_loss_triggers_sell_with_commission(self):
        cfg = make_config()
        now_iso = "2026-12-04T17:00:00Z"
        p = trader.init_portfolio(cfg, now_iso)
        p["cash"] = 799.0
        p["positions"] = [
            {
                "ticker": "AAPL",
                "name": "Apple Inc.",
                "category": "Tech",
                "currency": "USD",
                "quantity": 2.0,
                "avg_buy_price": 100.0,
                "current_price": 100.0,
                "native_price": 108.0,
                "market_value": 200.0,
                "cost_basis": 200.0,
                "unrealized_pnl_eur": 0.0,
                "unrealized_pnl_pct": 0.0,
                "weight_pct": 20.0,
                "opened_at": "2026-12-03T10:00:00Z",
                "last_signal_score": 0.4,
            }
        ]
        h = trader.init_history(1000.0, now_iso)

        # Drop price by 8% -> triggers -6% stop-loss
        market = {"AAPL": make_bullish_market("AAPL", "Apple Inc.", 92.0)}
        trades = trader.execute_trading_cycle(p, h, market, {"AAPL": 0.0}, cfg, now_iso)

        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["type"], "VENTA")
        self.assertIn("Stop-Loss", trades[0]["reason"])
        # 2.0 * 92 = 184 gross - 1 commission = 183 net added to 799 cash = 982
        self.assertAlmostEqual(p["cash"], 982.0, places=2)
        self.assertEqual(len(p["positions"]), 0)
        self.assertEqual(p["losing_trades"], 1)

    def test_take_profit_triggers_sell_and_records_win(self):
        cfg = make_config()
        now_iso = "2026-12-04T17:00:00Z"
        p = trader.init_portfolio(cfg, now_iso)
        p["cash"] = 799.0
        p["positions"] = [
            {
                "ticker": "SAN.MC",
                "name": "Banco Santander",
                "category": "IBEX",
                "currency": "EUR",
                "quantity": 20.0,
                "avg_buy_price": 10.0,
                "current_price": 10.0,
                "native_price": 10.0,
                "market_value": 200.0,
                "cost_basis": 200.0,
                "unrealized_pnl_eur": 0.0,
                "unrealized_pnl_pct": 0.0,
                "weight_pct": 20.0,
                "opened_at": "2026-12-01T10:00:00Z",
                "last_signal_score": 0.4,
            }
        ]
        h = trader.init_history(1000.0, now_iso)

        # +15% gain -> triggers +12% take-profit
        market = {"SAN.MC": make_bullish_market("SAN.MC", "Banco Santander", 11.5)}
        trades = trader.execute_trading_cycle(p, h, market, {"SAN.MC": 0.2}, cfg, now_iso)

        self.assertEqual(len(trades), 1)
        self.assertEqual(trades[0]["type"], "VENTA")
        self.assertIn("Take-Profit", trades[0]["reason"])
        # 20 * 11.5 = 230 gross - 1 commission = 229 net; cost 200 -> realized +29
        self.assertAlmostEqual(trades[0]["realized_pnl_eur"], 29.0, places=2)
        self.assertAlmostEqual(p["cash"], 1028.0, places=2)
        self.assertEqual(p["winning_trades"], 1)

    def test_sentiment_scoring_bilingual(self):
        pos_en = trader.score_text_sentiment("NVIDIA surges to record high after strong profit beat")
        neg_es = trader.score_text_sentiment("Fuerte caída y desplome en bolsa por temor a recesión y crisis")
        neutral = trader.score_text_sentiment("Quarterly schedule published for Tuesday meeting")
        self.assertGreater(pos_en, 0.3)
        self.assertLess(neg_es, -0.3)
        self.assertEqual(neutral, 0.0)

    def test_market_hours_24_7_crypto_vs_stocks(self):
        # Sunday 15:00 UTC -> only crypto open
        sunday = trader.parse_iso_utc("2026-12-06T15:00:00Z")
        self.assertTrue(trader.is_asset_market_open("BTC-EUR", "Cripto", sunday))
        self.assertFalse(trader.is_asset_market_open("SPY", "ETF Global", sunday))
        self.assertFalse(trader.is_asset_market_open("ITX.MC", "IBEX 35", sunday))
        self.assertEqual(trader.active_markets_label(sunday), "Cripto 24/7")

        # Friday 15:00 UTC -> Crypto + EU + US open
        friday_overlap = trader.parse_iso_utc("2026-12-04T15:00:00Z")
        self.assertTrue(trader.is_asset_market_open("BTC-EUR", "Cripto", friday_overlap))
        self.assertTrue(trader.is_asset_market_open("SPY", "ETF Global", friday_overlap))
        self.assertTrue(trader.is_asset_market_open("ITX.MC", "IBEX 35", friday_overlap))


if __name__ == "__main__":
    unittest.main()
