"""Tre portafogli: Sicuro (IVV, riceve la liquidità non usata), Compravendita (swing), Rischiosissimo (day-trading)."""
from types import SimpleNamespace

import pytest

import app
import trading_core as core
from agents import sleeves

IVV = {"symbol": "IVV", "yf_symbol": "IVV", "qty": 100.0, "market_value": 60_000.0, "current_price": 600.0,
       "avg_entry_price": 590.0, "unrealized_pl": 1000.0, "unrealized_plpc": 1.7, "side": "LONG", "is_crypto": False}
NVDA = {"symbol": "NVDA", "yf_symbol": "NVDA", "qty": 100.0, "market_value": 20_000.0, "current_price": 200.0,
        "avg_entry_price": 190.0, "unrealized_pl": 1000.0, "unrealized_plpc": 5.2, "side": "LONG", "is_crypto": False}
SPY_LONG = {"symbol": "SPY", "yf_symbol": "SPY", "qty": 100.0, "market_value": 70_000.0, "current_price": 700.0,
            "avg_entry_price": 700.0, "unrealized_pl": 0.0, "unrealized_plpc": 0.0, "side": "LONG", "is_crypto": False}


def test_defaults_are_the_chosen_split_and_validated():
    cfg = core.DEFAULT_CONFIG
    assert (cfg["safe_pct"], cfg["swing_pct"], cfg["daytrade_pct"], cfg["daytrade_leverage"]) == (40.0, 40.0, 20.0, 4.0)
    assert core.tactical_pct(dict(cfg)) == 80.0                       # 20% x leva 4 = 80% del conto in giornata
    assert cfg["panic_buy"] is False
    with pytest.raises(ValueError):
        core._validate_config({"safe_pct": 60, "swing_pct": 40, "daytrade_pct": 20}, core.DEFAULT_CONFIG)


def test_safe_target_takes_all_unused_cash_and_rebalances_outside_the_band():
    assert sleeves.safe_target(100_000, 20_000) == pytest.approx(78_000)        # 100k - 2% riserva - swing
    order = sleeves.rebalance_order(0.0, 78_000, 100_000, 80_000)
    assert order["side"] == "BUY" and order["amount"] == pytest.approx(78_000)
    assert sleeves.rebalance_order(77_000, 78_000, 100_000, 3_000) is None      # scarto 1% < banda 2%
    assert sleeves.rebalance_order(60_000, 78_000, 100_000, 5_000)["amount"] == pytest.approx(3_000)   # mai a margine
    sell = sleeves.rebalance_order(90_000, 78_000, 100_000, 0)
    assert sell["side"] == "SELL" and sell["amount"] == pytest.approx(12_000)


def test_swing_sees_its_quota_and_can_spend_the_index():
    acc = {"portfolio": 100_000.0, "cash": 2_000.0, "buying_power": 150_000.0, "non_marginable_buying_power": 2_000.0}
    open_ = sleeves.swing_account(acc, 100_000, 40, 20_000, 2_000, 60_000, market_open=True)
    assert open_["portfolio"] == 40_000 and open_["buying_power"] == pytest.approx(20_000)
    closed = sleeves.swing_account(acc, 100_000, 40, 20_000, 2_000, 60_000, market_open=False)
    assert closed["buying_power"] == pytest.approx(2_000)                  # di notte IVV non si vende: solo liquidità
    assert sleeves.funding_need(10_000, 2_000, 100_000) == pytest.approx(10_000)
    assert sleeves.funding_need(1_000, 5_000, 100_000) == 0


def test_day_trade_positions_do_not_count_as_cash():
    acc = {"cash": -68_000.0}                                              # 70k di SPY comprati a margine in giornata
    assert app.sleeve_cash(acc, [SPY_LONG]) == pytest.approx(2_000)
    short = {**SPY_LONG, "qty": -100.0, "market_value": -70_000.0, "side": "SHORT"}
    assert app.sleeve_cash({"cash": 72_000.0}, [short]) == pytest.approx(2_000)


def test_swing_account_and_positions_in_the_cycle(monkeypatch):
    acc = {"portfolio": 100_000.0, "cash": 18_000.0, "buying_power": 150_000.0, "non_marginable_buying_power": 18_000.0}
    positions = [IVV, NVDA]
    assert [p["symbol"] for p in app.fetch_bot_positions(positions)] == ["NVDA"]
    seen = app.bot_account(acc, positions, core.get_config(), market_open=True)
    assert seen["portfolio"] == pytest.approx(40_000) and seen["buying_power"] == pytest.approx(20_000)


class Orders:
    def __init__(self):
        self.sent = []

    def safe(self, side, amount):
        self.sent.append((side, round(amount, 2)))
        return SimpleNamespace(id=f"s{len(self.sent)}")


@pytest.fixture
def broker(monkeypatch):
    rec = Orders()
    cfg = {**core.get_config(), "auto_execute_trades": True}
    monkeypatch.setattr(core, "get_config", lambda: cfg)
    monkeypatch.setattr(core, "submit_safe_order", rec.safe)
    monkeypatch.setattr(core, "wait_for_fill", lambda *a, **k: SimpleNamespace(filled_avg_price="600"))
    monkeypatch.setattr(core, "is_market_open", lambda log=print: True)
    return rec


def test_swing_buy_sells_just_enough_index_first(monkeypatch, broker):
    monkeypatch.setattr(app, "fetch_open_positions", lambda: [IVV, NVDA])
    monkeypatch.setattr(app, "get_account_summary", lambda: {"portfolio": 100_000.0, "cash": 3_000.0})
    assert app.fund_from_safe("TRV", 5_000)
    assert broker.sent == [("SELL", 4_010.0)]                              # 5.000 - (3.000 - 2.000 riserva) + 10
    broker.sent.clear()
    monkeypatch.setattr(core, "is_market_open", lambda log=print: False)
    assert not app.fund_from_safe("TRV", 5_000) and broker.sent == []      # borsa chiusa: niente vendita, niente acquisto


def test_idle_cash_goes_into_the_index(monkeypatch, broker):
    acc = {"portfolio": 100_000.0, "cash": 80_000.0}
    app.rebalance_safe(acc, [NVDA], core.get_config(), True, set(), market_open=True)
    assert broker.sent == [("BUY", 78_000.0)]
    assert app.bot_state["sleeves"]["safe_target"] == pytest.approx(78_000)
    broker.sent.clear()
    app.rebalance_safe(acc, [NVDA], core.get_config(), True, set(), market_open=False)
    assert broker.sent == []                                              # borsa chiusa: nessun ordine


def test_swing_quota_has_no_regime_brake_except_panic():
    cfg = core.get_config()
    off = {"macro": {"trend_up": {"stock": False}, "vix": 23.0}}
    assert core.desk_limits(off, {"drawdown_pct": 0}, cfg)["gross_pct"] == pytest.approx(95.0)
    panic = {"macro": {"trend_up": {"stock": False}, "vix": 32.0}}
    assert core.desk_limits(panic, {"drawdown_pct": 0}, cfg)["regime"] == 0
    legacy = {**cfg, "safe_pct": 0.0}
    assert core.desk_limits(off, {"drawdown_pct": 0}, legacy)["gross_pct"] == pytest.approx(95.0 * 0.35)
