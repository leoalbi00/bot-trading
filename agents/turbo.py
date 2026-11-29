"""Modalità Turbo: budget settimanale fisso puntato in opzioni 0DTE su SPY, stop all'obiettivo, profitti messi da parte.

Regole (richieste dall'utente: "quota fissa", i profitti non si reinvestono):
- ogni settimana un budget fisso (default 60 $, circa 50 €); il resto del conto non viene mai toccato;
- ogni giorno alle 15:30 di New York si punta tutto il budget della settimana su opzioni SPY in scadenza oggi, nella
  direzione della prima mezz'ora (rendimento dalla chiusura di ieri alle 10:00: "market intraday momentum",
  Gao, Han, Li, Zhou 2018), strike circa 0,3% fuori dal denaro;
- vendita 3 minuti prima della chiusura (mai lasciare un'opzione in scadenza: l'esercizio creerebbe 100 azioni per contratto);
- quando la settimana arriva all'obiettivo (default 1.200 $, circa 1.000 €) si ferma: quei soldi restano da parte;
- il lunedì successivo riparte dal budget fisso. Perdita massima: il budget di una settimana.

Stima sul passato (backtest/turbo_week.py, settimane reali 2019-2025, opzioni prezzate con Black-Scholes): l'obiettivo
x20 è stato raggiunto in 1 settimana su 342 (0 nel periodo di verifica 2023-2025). Il Time Machine della day-trader-skill
non migliora la scelta: né puntare solo quando "vale il prezzo", né scegliere lo strike con la massima probabilità di
arrivare all'obiettivo hanno fatto meglio in entrambi i periodi. Per questo il bot lo usa solo per mostrare le probabilità
oneste di ogni puntata (odds). È una puntata ad alto rischio, non una strategia con valore atteso positivo: il suo unico
limite di sicurezza è il budget fisso.

Modulo senza I/O: il bot gli passa ordini, prezzi e catena delle opzioni e invia gli ordini.
"""
import datetime as dt
import math
from typing import Any, Dict, List, Optional

SYMBOL = "SPY"
ORDER_PREFIX = "tb-"
ENTRY_MINUTE = 360               # 15:30 di New York (minuti dalle 09:30)
ENTRY_GRACE_MIN = 10             # dopo le 15:40 non si entra più (riavvio): si aspetta il giorno dopo
EXIT_TO_CLOSE_MIN = 3            # vendita 3 minuti prima della chiusura
SIGNAL_MINUTE = 30               # prezzo delle 10:00 per la direzione
OTM_PCT = 0.3                    # strike obiettivo: 0,3% fuori dal denaro
MAX_OTM_PCT = 2.0                # oltre il 2% fuori dal denaro non si compra (premio quasi sempre azzerato)
CONTRACT_MULTIPLIER = 100        # un contratto = 100 azioni
DEFAULT_WEEKLY_USD = 60.0
DEFAULT_TARGET_USD = 1200.0


def week_start(day: dt.date) -> dt.date:
    """Lunedì della settimana di `day`."""
    return day - dt.timedelta(days=day.weekday())


def week_state(orders: List[Dict[str, Any]], today: dt.date, budget: float, target: float) -> Dict[str, Any]:
    """Cassa della settimana ricostruita dagli ordini eseguiti "tb-" (sopravvive ai riavvii).

    orders: {"side", "date", "client_order_id", "filled_qty", "filled_avg_price"} eseguiti.
    cassa = budget + incassi delle vendite - costo degli acquisti della settimana; "open" = acquisto non ancora venduto.
    """
    monday = week_start(today)
    own = [o for o in orders if str(o.get("client_order_id") or "").startswith(ORDER_PREFIX) and o["date"] >= monday]
    value = lambda o: float(o.get("filled_qty") or 0) * float(o.get("filled_avg_price") or 0) * CONTRACT_MULTIPLIER
    spent = sum(value(o) for o in own if o["side"] == "BUY")
    proceeds = sum(value(o) for o in own if o["side"] == "SELL")
    bought = sum(float(o.get("filled_qty") or 0) for o in own if o["side"] == "BUY")
    sold = sum(float(o.get("filled_qty") or 0) for o in own if o["side"] == "SELL")
    cash = budget + proceeds - spent
    bet_today = any(o["side"] == "BUY" and o["date"] == today for o in own)
    return {"week": monday, "budget": budget, "target": target, "cash": round(cash, 2), "spent": round(spent, 2),
            "proceeds": round(proceeds, 2), "bets": sum(1 for o in own if o["side"] == "BUY"),
            "open": bought > sold, "reached": cash >= target, "bet_today": bet_today}


def direction(prev_close: Optional[float], price_10am: Optional[float]) -> int:
    """1 = call (prima mezz'ora in rialzo), -1 = put, 0 = nessun segnale."""
    if not prev_close or not price_10am or not all(map(math.isfinite, (prev_close, price_10am))):
        return 0
    move = price_10am / prev_close - 1
    return 1 if move > 0 else -1 if move < 0 else 0


def choose_contract(contracts: List[Dict[str, Any]], quotes: Dict[str, Dict[str, float]], spot: float, side: int,
                    cash: float) -> Optional[Dict[str, Any]]:
    """Contratto da comprare con tutta la cassa: lo strike più vicino allo 0,3% fuori dal denaro che rientra nel budget.

    contracts: {"symbol", "strike_price", "type"} in scadenza oggi; quotes: {simbolo: {"bid", "ask"}}.
    Se lo strike obiettivo costa troppo si sale di strike (più economico) fino al 2% fuori dal denaro.
    """
    if side == 0 or spot <= 0 or cash <= 0:
        return None
    kind = "call" if side > 0 else "put"
    target = spot * (1 + side * OTM_PCT / 100)
    limit = spot * (1 + side * MAX_OTM_PCT / 100)
    eligible = []
    for c in contracts:
        if str(c.get("type", "")).lower() != kind:
            continue
        strike = float(c["strike_price"])
        beyond_target = strike >= target if side > 0 else strike <= target
        within_limit = strike <= limit if side > 0 else strike >= limit
        if beyond_target and within_limit:
            eligible.append((abs(strike - target), strike, c["symbol"]))
    for _, strike, symbol in sorted(eligible):
        q = quotes.get(symbol) or {}
        ask = float(q.get("ask") or 0)
        if ask <= 0:
            continue
        qty = int(cash // (ask * CONTRACT_MULTIPLIER))
        if qty >= 1:
            return {"symbol": symbol, "strike": strike, "type": kind, "ask": ask, "bid": float(q.get("bid") or 0),
                    "qty": qty, "cost": round(qty * ask * CONTRACT_MULTIPLIER, 2)}
    return None


def odds(closes, pick: Dict[str, Any], cash: float, target: float) -> Dict[str, float]:
    """Probabilità oneste della puntata sulle chiusure del Time Machine (agents/time_machine.py).

    p_itm: l'opzione finisce in the money; p_profit: rende più di quanto costa; p_target: con questa puntata la cassa della
    settimana arriva all'obiettivo; ev_ratio: valore atteso simulato / prezzo pagato (sotto 1 = puntata in perdita media).
    """
    import numpy as np
    k, ask, qty = pick["strike"], pick["ask"], pick["qty"]
    pay = np.maximum(closes - k, 0.0) if pick["type"] == "call" else np.maximum(k - closes, 0.0)
    week_cash = cash - pick["cost"] + qty * CONTRACT_MULTIPLIER * pay
    return {"p_itm": float((pay > 0).mean()), "p_profit": float((pay > ask).mean()),
            "p_target": float((week_cash >= target).mean()), "ev_ratio": float(pay.mean() / ask) if ask > 0 else 0.0}


def entry_due(minute: Optional[int]) -> bool:
    return minute is not None and ENTRY_MINUTE <= minute <= ENTRY_MINUTE + ENTRY_GRACE_MIN
