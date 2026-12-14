"""Battito dei motori del bot, watchdog e attività recente di tutti i portafogli."""
import time

import app
import trading_core as core


def test_health_marks_stale_engines_and_watchdog_logs_once(monkeypatch):
    app._beats.clear()
    app._watchdog_warned.clear()
    app.beat("guardian")
    app._beats["daytrade"] = time.time() - 600            # 10 minuti senza giri: oltre la soglia di 5
    h = app.health_snapshot()
    assert not h["guardian"]["stale"] and h["daytrade"]["stale"]
    logs = []
    monkeypatch.setattr(app, "log_message", logs.append)
    app.watchdog()
    app.watchdog()
    assert len(logs) == 1 and "Day-trading fermo da 10 minuti" in logs[0]


def test_activity_lists_filled_orders_of_every_portfolio(monkeypatch):
    rows = [{"id": "1", "symbol": "SPY", "side": "SELL", "source": "day-trading", "status": "filled",
             "filled_at": "2026-12-11T19:32:06+00:00", "filled_qty": 107.0, "filled_avg_price": 708.2, "client_order_id": "dt-exit-x"},
            {"id": "2", "symbol": "IVV", "side": "BUY", "source": "sicuro", "status": "filled",
             "filled_at": "2026-12-11T14:37:01+00:00", "filled_qty": 120.0, "filled_avg_price": 657.0, "client_order_id": "sf-buy-x"},
            {"id": "3", "symbol": "ABBV", "side": "BUY", "source": "bot", "status": "canceled",
             "filled_at": None, "filled_qty": 0, "filled_avg_price": None, "client_order_id": "brd-x"}]
    monkeypatch.setattr(core, "order_history", lambda since, symbol=None, log=print: rows)
    app._activity_cache.update(ts=0.0, rows=None)
    client = app.app.test_client()
    with client.session_transaction() as s:
        s["auth"] = True
    out = client.get("/api/activity").get_json()["orders"]
    assert [o["id"] for o in out] == ["1", "2"]            # solo eseguiti, dal più recente
