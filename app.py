import os
import time
import hmac
import threading
import datetime
import itertools
from collections import deque
from functools import wraps
import pandas as pd
import requests
from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

import trading_core as core
import command_center as cc
from agents import portfolio_allocator as allocator
from agents import core_allocation as core_alloc
from agents import day_trader as dtr
from agents import panic_buyer as pnc
from agents import turbo as trb
from agents import time_machine as tmc
from agents import sleeves
from trading_core import alpaca_client

KEEP_ALIVE_INTERVAL = 240  # secondi tra un self-ping e l'altro: Render free spegne dopo 15 minuti senza traffico
KEEP_ALIVE_FIRST_SEC = 20  # primo ping subito dopo l'avvio: dopo un riavvio (memoria) il conto alla rovescia di Render
                           # non riparte da zero, e con il primo ping a 10 minuti il 9/12/2026 il bot è stato spento 40 ore

# Protezione login: dopo MAX_LOGIN_ATTEMPTS errori l'IP viene bloccato per LOGIN_LOCKOUT secondi
MAX_LOGIN_ATTEMPTS = 5
LOGIN_LOCKOUT = 300
MANUAL_SELL_LOCK_TIMEOUT = 15  # secondi di attesa del lock di CIO/Guardian per le vendite manuali (PANIC, Vendi subito)
DATA_CACHE_TTL = 2  # secondi: la dashboard interroga ogni secondo, Alpaca al massimo ogni 2 secondi

# Lock per impedire scansioni multiple simultanee
scan_lock = threading.Lock()
# Lock per lo stato condiviso tra thread (log e analisi IA)
state_lock = threading.Lock()
# Evento per risvegliare il loop quando il bot viene riattivato
wake_event = threading.Event()

_log_ids = itertools.count(1)

bot_state = {
    "active": True,
    "last_scan": "In attesa del primo scan...",
    "status": "Inizializzato",
    "logs": deque(maxlen=300),  # ordine cronologico: il più recente è in fondo
    "cio": {},           # mandato esecutivo del CIO
    "performance": {},   # Post-Trade Auditor: win rate, PnL, permanenza media
    "ledger_open": {},   # per posizione: data di apertura, stop, allocazione e convinzione (da Alpaca)
    "tactical": {},      # capitale tattico: day-trading su SPY e acquisti nel panico su VOO (daytrade_loop)
    "latest_ai_analysis": {
        "symbol": "INIZIALIZZO...",
        "rsi": "--",
        "sentiment": "Premi SCAN ORA per avviare",
        "ai_verdict": "IN ATTESA",
        "reasoning": "Il bot sta attendendo il primo ciclo di scansione dei mercati."
    }
}

# Battito di ogni motore: la dashboard mostra da quanto ha lavorato l'ultima volta (fermo = bloccato o spento)
_beats = {}
WATCHDOG_STALE_SEC = {"cio": 25 * 60, "radar": 10 * 60, "guardian": 5 * 60, "daytrade": 5 * 60}

def beat(name):
    _beats[name] = time.time()

def health_snapshot():
    now = time.time()
    return {k: {"ago": int(now - v), "stale": now - v > WATCHDOG_STALE_SEC.get(k, 600)} for k, v in _beats.items()}

def log_message(msg):
    now = core.now_local()
    entry = f"[{now.strftime('%H:%M:%S')}] {msg}"
    print(entry, flush=True)
    with state_lock:
        bot_state["logs"].append({"id": next(_log_ids), "ts": now.timestamp(), "text": entry})

def set_ai_analysis(**analysis):
    with state_lock:
        bot_state["latest_ai_analysis"] = analysis

def short_text(text, limit=80):
    return text[:limit] + "..." if len(text) > limit else text

_cache = {}
_cache_lock = threading.Lock()

def cached(key, fn):
    """Cache breve per i dati Alpaca richiesti dalla dashboard ogni 3 secondi."""
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < DATA_CACHE_TTL:
            return hit[1]
    value = fn()
    with _cache_lock:
        _cache[key] = (time.time(), value)
    return value

def get_account_summary():
    if not alpaca_client:
        return {"cash": 0, "portfolio": 0, "buying_power": 0, "non_marginable_buying_power": 0}
    try:
        acc = alpaca_client.get_account()
        return {
            "cash": float(acc.cash),
            "portfolio": float(acc.portfolio_value),
            "buying_power": float(acc.buying_power),
            "non_marginable_buying_power": float(acc.non_marginable_buying_power or 0),
            "last_equity": float(acc.last_equity or 0)
        }
    except Exception as e:
        log_message(f"Errore lettura account: {e}")
        return {"cash": 0, "portfolio": 0, "buying_power": 0, "non_marginable_buying_power": 0}

def get_open_positions():
    """Posizioni aperte; [] se Alpaca non risponde (usare fetch_open_positions per distinguere l'errore)."""
    positions = fetch_open_positions()
    return positions if positions is not None else []

def fetch_open_positions():
    """Posizioni aperte, oppure None se Alpaca non risponde (stato sconosciuto, diverso da "nessuna posizione")."""
    if not alpaca_client:
        return []
    try:
        positions = alpaca_client.get_all_positions()
        res = []
        for p in positions:
            asset_class = str(getattr(p, "asset_class", "")).lower()
            crypto = "crypto" in asset_class
            res.append({
                "symbol": p.symbol,
                "yf_symbol": core.to_yf_symbol(p.symbol, crypto=crypto),
                "is_crypto": crypto,
                "qty": float(p.qty),
                "market_value": float(p.market_value),
                "current_price": float(p.current_price),
                "unrealized_pl": float(p.unrealized_pl),
                "unrealized_plpc": float(p.unrealized_plpc) * 100,
                "avg_entry_price": float(p.avg_entry_price or 0),
                "side": str(getattr(getattr(p, "side", None), "value", getattr(p, "side", "long"))).upper(),
                "is_option": "option" in asset_class,
            })
        return res
    except Exception as e:
        log_message(f"Errore recupero posizioni: {e}")
        return None

def core_spy_pct(cfg=None):
    """Quota del capitale assegnata al core SPY (0 = core disattivato, SPY trattato come un titolo qualsiasi)."""
    return float((cfg or core.get_config()).get("core_spy_pct") or 0)

def fetch_bot_positions(all_positions=None):
    """Posizioni dello swing: senza il core SPY e senza SPY/VOO del capitale tattico. None se Alpaca non risponde."""
    positions = fetch_open_positions() if all_positions is None else all_positions
    if positions is None:
        return None
    positions = [p for p in positions if not p.get("is_option")]   # le opzioni sono solo della modalità Turbo
    if core_spy_pct() > 0:
        positions = core_alloc.split_positions(positions)[1]
    cfg = core.get_config()
    if core.tactical_pct(cfg) > 0 or sleeves.enabled(cfg):
        positions = [p for p in positions if not core.is_tactical_symbol(p["symbol"])]
    return positions

def sleeve_cash(acc, all_positions):
    """Liquidità come se il day-trading e la Turbo fossero chiusi: i loro acquisti sono a margine e chiusi in giornata.

    market_value è negativo per gli short: un acquisto toglie liquidità e la posizione la rimette, uno short l'opposto.
    """
    intraday = sum(float(p["market_value"]) for p in all_positions or []
                   if p.get("is_option") or core.normalize_symbol(p["symbol"]) == dtr.SYMBOL)
    return float(acc.get("cash") or 0) + intraday

def sleeve_values(acc, all_positions):
    """Numeri dei tre portafogli: capitale, swing investito, indice IVV, liquidità senza il day-trading."""
    swing = fetch_bot_positions(all_positions or []) or []
    safe = next((p for p in all_positions or [] if core.normalize_symbol(p["symbol"]) == sleeves.SAFE_SYMBOL), None)
    return {"equity": float(acc.get("portfolio") or 0), "swing_exposure": sum(abs(p["market_value"]) for p in swing),
            "safe_value": float(safe["market_value"]) if safe else 0.0, "cash": sleeve_cash(acc, all_positions),
            "swing_count": len(swing)}

def bot_account(acc, all_positions, cfg=None, market_open=True):
    """Conto visto dallo swing: con il core o il capitale tattico attivi, capitale e liquidità della sola quota restante."""
    cfg = cfg or core.get_config()
    if sleeves.enabled(cfg):
        v = sleeve_values(acc, all_positions)
        return sleeves.swing_account(acc, v["equity"], float(cfg.get("swing_pct") or 0), v["swing_exposure"], v["cash"],
                                     v["safe_value"], market_open)
    pct = core_spy_pct(cfg)
    if pct > 0:
        core_pos = core_alloc.split_positions(all_positions or [])[0]
        return core_alloc.satellite_account(acc, pct, abs(core_pos["market_value"]) if core_pos else 0.0)
    tactical = core.tactical_pct(cfg)
    if tactical > 0:
        used = sum(abs(p["market_value"]) for p in all_positions or [] if core.is_tactical_symbol(p["symbol"]))
        return core_alloc.satellite_account(acc, tactical, used)
    return acc

def rebalance_core(acc, all_positions, channels, cfg, auto_trade, pending, market_open):
    """Porta SPY al controvalore obiettivo del core (quota x regime), solo a mercato aperto e oltre la banda del 3%."""
    pct = core_spy_pct(cfg)
    if pct <= 0 or not market_open or core.normalize_symbol(core_alloc.CORE_SYMBOL) in pending:
        return None
    trend = ((channels.get("macro") or {}).get("trend_up") or {}).get("stock")
    if trend is None:
        log_message("🏛️ [Core SPY] Regime di SPY non ancora calcolato dallo sciame: ribilanciamento rimandato.")
        return None
    core_pos = core_alloc.split_positions(all_positions)[0]
    value = abs(core_pos["market_value"]) if core_pos else 0.0
    order = core_alloc.rebalance(float(acc.get("portfolio") or 0), value, pct, bool(trend))
    if not order:
        return None
    if order["side"] == "BUY":   # mai margine: solo liquidità vera
        amount = min(order["amount"], max(0.0, float(acc.get("non_marginable_buying_power") or 0)))
    else:
        amount = min(order["amount"], value)
    if amount < core_alloc.MIN_ORDER_USD:
        return None
    log_message(f"🏛️ [Core SPY] {order['side']} ${amount:,.2f} di SPY — {order['reason']}")
    if not auto_trade:
        log_message("🧭 [Advisor] Ribilanciamento del core solo suggerito, nessun ordine inviato.")
        return None
    try:
        result = core.submit_core_order(order["side"], amount)
    except Exception as e:
        log_message(f"🏛️ [Core SPY] Ordine rifiutato: {type(e).__name__}: {e}")
        return None
    core.agent_say("Core SPY", f"{order['side']} ${amount:,.0f} di SPY · {order['reason']}", "ok")
    with _cache_lock:
        _cache.clear()
    return result

def has_valid_token():
    provided = request.headers.get("X-API-Key", "")
    return hmac.compare_digest(provided.encode(), core.get_api_token().encode())

def is_logged_in():
    return session.get("auth") is True

def require_token(fn):
    """Protegge gli endpoint di controllo con header X-API-Key = BOT_API_TOKEN (env o config.json).

    Il token è visibile solo nella dashboard dopo il login, quindi fa anche da protezione CSRF.
    """
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not has_valid_token():
            return jsonify({"status": "error", "message": "Non autorizzato: chiave API mancante o errata"}), 401
        return fn(*args, **kwargs)
    return wrapper

def require_login(fn):
    """Accesso in lettura: sessione della dashboard oppure header X-API-Key valido."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not (is_logged_in() or has_valid_token()):
            return jsonify({"status": "error", "message": "Sessione scaduta: effettua di nuovo il login"}), 401
        return fn(*args, **kwargs)
    return wrapper

_failed_logins = {}
_failed_lock = threading.Lock()

def login_blocked_for(ip):
    """Secondi di blocco rimanenti per questo IP (0 se può riprovare)."""
    with _failed_lock:
        count, first = _failed_logins.get(ip, (0, 0.0))
        if count >= MAX_LOGIN_ATTEMPTS:
            remaining = LOGIN_LOCKOUT - (time.time() - first)
            if remaining > 0:
                return int(remaining) + 1
            _failed_logins.pop(ip, None)
        return 0

def register_failed_login(ip):
    with _failed_lock:
        count, first = _failed_logins.get(ip, (0, time.time()))
        if time.time() - first > LOGIN_LOCKOUT:
            count, first = 0, time.time()
        _failed_logins[ip] = (count + 1, first)

def should_abort():
    if not bot_state["active"]:
        log_message("⏸️ Bot messo in pausa: interrompo il ciclo corrente.")
        return True
    return False

def journal_operation(status, pos=None):
    """Tipo di operazione per il registro: STOP LOSS / TAKE PROFIT dai trigger difensivi, altrimenti SELL."""
    if status == "STOP_LOSS":
        return "STOP LOSS"
    if status in ("TAKE_PROFIT", "SCALE_OUT", "DE_RISK"):
        return "TAKE PROFIT"
    if status == "BREAKEVEN_STOP":
        return "STOP LOSS"
    if status == "TRAILING_STOP":
        return "TAKE PROFIT" if pos and pos["unrealized_pl"] > 0 else "STOP LOSS"
    return "SELL"

def record_sell(pos, operation, order, pct=100, reason="", source="auto", action=None, stop_price=None):
    """Registra una vendita inviata: quantità, prezzo, PnL realizzato stimato e scheda di uscita (exit_reason)."""
    qty = pos["qty"] * min(pct, 100) / 100
    pnl = (pos["current_price"] - pos["avg_entry_price"]) * qty if pos.get("avg_entry_price") else None
    exit_reason = core.guardian_record_exit(pos, action or "MANUAL", reason, pct=pct, stop_price=stop_price)
    log_message(f"📄 [Scheda di uscita] {pos['symbol']}: {exit_reason}")
    core.record_execution(pos["yf_symbol"], operation, "SELL", price=pos["current_price"], quantity=qty, realized_pnl=pnl,
                          rationale={"exit_reason": exit_reason, "detail": reason,
                                     "agents_at_exit": core.quant_rationale(pos["yf_symbol"])},
                          order_id=getattr(order, "id", None), source=source, note=reason, log=log_message)

def execute_sell(pos, label, reason, auto_trade, pending, market_open, pct=100, operation="SELL", action=None, stop_price=None):
    """Vendita totale o parziale di una posizione (o segnalazione in modalità Advisor). Restituisce l'ordine o None.

    action: causa per la scheda di uscita (STOP_LOSS, SCALE_OUT, TRAILING_STOP, THESIS_DECAY, ...); stop_price: livello toccato.
    """
    sym = pos["symbol"]
    part = "" if pct >= 100 else f" ({pct:.0f}%)"
    if not auto_trade:
        log_message(f"🧭 [Advisor] Suggerita VENDITA{part} ({label}) di {sym}: ordine non inviato.")
        return None
    if not alpaca_client:
        return None
    try:
        order = core.close_position_pct(sym, pct)
    except Exception as e:
        log_message(f"Errore Vendita {sym}: {e}")
        return None
    # Da qui l'ordine è già su Alpaca: un errore del registro non deve farlo risultare fallito
    pending.add(core.normalize_symbol(sym))
    note = "" if market_open or pos["is_crypto"] else " (mercato chiuso: eseguito all'apertura)"
    log_message(f"🚨 [Execution Desk] VENDITA{part} ({label}) INVIATA: {sym} (ID: {order.id}){note}")
    try:
        core.agent_say("Execution Desk", f"SELL{part} {sym} ({label}) inviato ad Alpaca", "veto")
        record_sell(pos, operation, order, pct=pct, reason=f"{label}: {reason}", action=action, stop_price=stop_price)
    except Exception as e:
        log_message(f"[!] Vendita {sym} inviata (ID: {order.id}) ma registro non aggiornato: {type(e).__name__}: {e}")
    return order

def execute_buy(sym, amount, auto_trade, pending, label="ACQUISTO", stop_pct=None, allocation_pct=None, conviction=None,
                operation="BUY", rationale=None, price=None):
    """Acquisto a importo (notional) con stop ATR, allocazione e convinzione salvati nell'ordine."""
    if not auto_trade:
        log_message(f"🧭 [Advisor] Suggerito {label} di ${amount:,.2f} di {sym}: ordine non inviato.")
        return None
    if not alpaca_client:
        return None
    if not fund_from_safe(sym, amount):
        return None
    try:
        order = core.submit_notional_buy(sym, amount, stop_pct=stop_pct, allocation_pct=allocation_pct, conviction=conviction)
    except Exception as e:
        log_message(f"Errore Ordine Acquisto {sym}: {e}")
        return None
    # Da qui l'ordine è già su Alpaca: un errore di scheda/journal non deve farlo risultare fallito
    pending.add(core.normalize_symbol(sym))
    log_message(f"✅ [Execution Desk] {label} INVIATO: ${amount:,.2f} di {sym} (stop {stop_pct}%, ID: {order.id})")
    try:
        core.agent_say("Execution Desk", f"BUY {sym} ${amount:,.2f} inviato ad Alpaca (stop {stop_pct}%)", "ok")
        q = (rationale or {}).get("agents") or core.quant_rationale(sym)
        thesis = core.buy_thesis_for(sym, price, q)
        rationale = {**(rationale or {}), "buy_thesis": thesis}
        core.guardian_register_entry(sym, thesis, q=q, price=price,
                                     vix=(core.latest_channels().get("macro") or {}).get("vix"))
        log_message(f"📄 [Scheda di ingresso] {thesis}")
        core.record_execution(sym, operation, "BUY", price=price, quantity=amount / price if price else None, notional=amount,
                              rationale=rationale, order_id=order.id, note=label, log=log_message)
    except Exception as e:
        log_message(f"[!] Acquisto {sym} inviato (ID: {order.id}) ma scheda/registro non aggiornati: {type(e).__name__}: {e}")
    return order

def fund_from_safe(sym, amount):
    """Tre portafogli: prima di un acquisto dello swing vende la parte di IVV che la liquidità non copre. True se coperto."""
    cfg = core.get_config()
    if not sleeves.enabled(cfg):
        return True
    all_positions = fetch_open_positions()
    if all_positions is None:
        log_message(f"💰 [Sicuro] Posizioni non leggibili: acquisto di {sym} rimandato.")
        return False
    v = sleeve_values(get_account_summary(), all_positions)
    need = sleeves.funding_need(amount, v["cash"], v["equity"])
    if need <= 0:
        return True
    if need > v["safe_value"] + sleeves.MIN_ORDER_USD or not core.is_market_open(log=lambda m: None):
        log_message(f"💰 [Sicuro] Liquidità insufficiente per {sym} (${amount:,.0f}): servono ${need:,.0f} di IVV, "
                    f"disponibili ${v['safe_value']:,.0f}{'' if core.is_market_open(log=lambda m: None) else ' (borsa chiusa)'}.")
        return False
    need = min(need + sleeves.MIN_ORDER_USD, v["safe_value"])
    log_message(f"💰 [Sicuro] Vendo ${need:,.2f} di IVV per finanziare l'acquisto di {sym} (${amount:,.2f}).")
    try:
        order = core.submit_safe_order("SELL", need)
    except Exception as e:
        log_message(f"💰 [Sicuro] Vendita di IVV rifiutata: {type(e).__name__}: {e}")
        return False
    if not core.wait_for_fill(order.id, timeout=20, log=log_message):
        log_message(f"💰 [Sicuro] Vendita di IVV non eseguita in 20 secondi: acquisto di {sym} rimandato.")
        return False
    with _cache_lock:
        _cache.clear()
    return True

def rebalance_safe(acc_total, all_positions, cfg, auto_trade, pending, market_open):
    """Tre portafogli: investe in IVV tutta la liquidità non usata (o ne vende l'eccesso), oltre la banda del 2%."""
    if not sleeves.enabled(cfg):
        return None
    v = sleeve_values(acc_total, all_positions)
    other = sum(abs(p["market_value"]) for p in all_positions or [] if core.normalize_symbol(p["symbol"]) == pnc.SYMBOL)
    target = sleeves.safe_target(v["equity"], v["swing_exposure"], other)
    with state_lock:
        bot_state["sleeves"] = {"equity": v["equity"], "safe_value": v["safe_value"], "safe_target": target,
                                "swing_exposure": v["swing_exposure"], "swing_count": v["swing_count"],
                                "swing_quota": v["equity"] * float(cfg.get("swing_pct") or 0) / 100,
                                "safe_pct": float(cfg.get("safe_pct") or 0), "swing_pct": float(cfg.get("swing_pct") or 0),
                                "daytrade_pct": float(cfg.get("daytrade_pct") or 0),
                                "leverage": float(cfg.get("daytrade_leverage") or 1), "cash": v["cash"],
                                "invested_pct": (v["safe_value"] + v["swing_exposure"] + other) / v["equity"] * 100 if v["equity"] else 0}
    if not market_open or core.normalize_symbol(sleeves.SAFE_SYMBOL) in pending:
        return None
    order = sleeves.rebalance_order(v["safe_value"], target, v["equity"], v["cash"])
    if not order:
        return None
    log_message(f"💰 [Sicuro] {order['side']} ${order['amount']:,.2f} di IVV — {order['reason']}")
    if not auto_trade:
        log_message("🧭 [Advisor] Ribilanciamento dell'indice solo suggerito, nessun ordine inviato.")
        return None
    try:
        result = core.submit_safe_order(order["side"], order["amount"])
    except Exception as e:
        log_message(f"💰 [Sicuro] Ordine rifiutato: {type(e).__name__}: {e}")
        return None
    core.agent_say("Sicuro", f"{order['side']} ${order['amount']:,.0f} di IVV · {order['reason']}", "ok")
    with _cache_lock:
        _cache.clear()
    return result

def rotate_capital(pos, sell_pct, target, amount, cfg, auto_trade, pending, stop_pct=None, allocation_pct=None, conviction=None,
                   rationale=None, price=None):
    """Rotazione asimmetrica: vende il sell_pct% di pos e reinveste su target entro il limite di esposizione.

    Restituisce True solo se l'acquisto del target è stato inviato (la scheda diventa EXECUTED solo in quel caso).
    """
    if not auto_trade:
        log_message(f"🧭 [Advisor] Rotazione suggerita: vendi {sell_pct:.0f}% di {pos['symbol']} → ${amount:,.2f} di {target}.")
        return False
    order = execute_sell(pos, "ROTAZIONE", f"tesi degradata, capitale riallocato sul SUPER_CONVICTION {target}", auto_trade,
                         pending, True, pct=sell_pct, operation="ASSET SWAP", action="ROTATION")
    if not order:
        return False
    filled = core.wait_for_fill(order.id, timeout=30, log=log_message)
    if not filled:
        log_message(f"🔄 Vendita di {pos['symbol']} non ancora eseguita: l'acquisto di {target} è rimandato.")
        return False
    all_after = fetch_open_positions()
    positions_after = fetch_bot_positions(all_after)
    if positions_after is None:
        log_message(f"🔄 Posizioni non leggibili da Alpaca dopo la vendita: acquisto di {target} rimandato.")
        return False
    exposure_after = sum(abs(p["market_value"]) for p in positions_after)
    funds, _ = core.buy_budget(bot_account(get_account_summary(), all_after, cfg), exposure_after, cfg,
                               crypto=core.is_crypto(target), pct=100)
    final_amount = min(amount, funds)
    if final_amount < core.MIN_ORDER_USD:
        log_message(f"🔄 Nessun reinvestimento in {target}: fondi entro il limite di esposizione ${funds:,.2f}.")
        return False
    return bool(execute_buy(target, final_amount, auto_trade, pending, label=f"ACQUISTO DA ROTAZIONE {allocation_pct}%",
                            stop_pct=stop_pct, allocation_pct=allocation_pct, conviction=conviction,
                            operation="ASSET SWAP", rationale=rationale, price=price))

def position_open_risk(pos, trailing, stops):
    """Perdita aperta dal prezzo attuale allo stop effettivo della posizione (breakeven e trailing inclusi)."""
    key = core.normalize_symbol(pos["symbol"])
    stop = (trailing.get(key) or {}).get("effective_stop_pct")
    if stop is None:
        stop = stops.get(key)
    return allocator.open_risk_usd(pos["market_value"], pos["unrealized_plpc"], core.clamp_stop_pct(None) if stop is None else stop)

def deploy_liquidity(inbox, first, holdings, account, cfg, channels, blocked, auto_trade, pending, source):
    """Dopo il primo mandato del ciclo investe le altre schede valide finché c'è budget di rischio."""
    core.account_after_buy(account, holdings, first, first["dynamic_stop_loss_pct"])
    bought = {core.normalize_symbol(first["buy_symbol"])}
    for _ in range(core.MAX_BUYS_PER_CYCLE - 1):
        rest = [p for p in inbox if core.normalize_symbol(p["symbol"]) not in bought]
        if not rest:
            return
        final = core.validate_desk_decision(core.quant_desk_cio(rest, holdings, account), rest, holdings, account, cfg, channels,
                                            sold_keys=blocked)
        if final["action"] != "BUY":
            log_message(f"💼 [CIO] Reinvestimento fermo: {final['reason']}")
            return
        pitch = next(p for p in rest if core.normalize_symbol(p["symbol"]) == core.normalize_symbol(final["buy_symbol"]))
        package = pitch.get("package") or {}
        details = {"source": source, "conviction": final.get("conviction_score"), "allocation_pct": final.get("allocation_pct"),
                   "reason": final["reason"]}
        rationale = {"agents": core.quant_rationale(final["buy_symbol"]), "desk_cio": details, "risk_package": package}
        order = execute_buy(final["buy_symbol"], final["buy_amount"], auto_trade, pending,
                            label=f"ACQUISTO CIO {final['allocation_pct']}%", stop_pct=final["dynamic_stop_loss_pct"],
                            allocation_pct=final["allocation_pct"], conviction=final["conviction_score"], rationale=rationale,
                            price=package.get("entry_price"))
        core.record_cio_outcome(final["buy_symbol"], bool(order), describe_decision(final),
                                details={**details, "amount": final["buy_amount"], "stop_pct": final["dynamic_stop_loss_pct"],
                                         "entry_price": package.get("entry_price")})
        if not order:
            return
        bought.add(core.normalize_symbol(final["buy_symbol"]))
        core.account_after_buy(account, holdings, final, final["dynamic_stop_loss_pct"])

def describe_decision(d):
    if d["action"] == "ROTATE":
        return f"ROTATE {d.get('sell_pct') or 100:.0f}% {d['sell_symbol']} → {d['buy_symbol']}"
    if d["action"] == "BUY":
        return f"BUY {d['buy_symbol']}"
    if d["action"] == "SELL":
        return f"SELL {d.get('sell_pct') or 100:.0f}% {d['sell_symbol']}"
    return "HOLD"

def run_trading_cycle(manual=False, boot=False, trigger="programmato"):
    """Tier 4-5: difesa del portafoglio, decisione del CIO sulle schede APPROVED_BY_RISK ed esecuzione.

    Con boot=True (primo ciclo dopo avvio/deploy) non esegue acquisti né rotazioni.
    Restituisce True se il ciclo è stato eseguito, False se il lock era occupato.
    """
    if not scan_lock.acquire(blocking=False):
        log_message("⚠️ Ciclo del CIO già in corso.")
        return False

    try:
        bot_state["status"] = "Scansione & Valutazione in corso..."
        bot_state["last_scan"] = core.now_local().strftime("%Y-%m-%d %H:%M:%S")
        log_message(f"=== CICLO CIO · Tier 4-5 ({'manuale' if manual else trigger}) ===")
        if boot:
            log_message("🌅 Ciclo di avvio: solo vendite difensive, nessun acquisto dopo il deploy.")

        cfg = core.get_config()
        auto_trade = cfg["auto_execute_trades"]
        if not auto_trade:
            log_message("🧭 Modalità Advisor: le decisioni vengono solo registrate, nessun ordine inviato.")
        pending = core.get_pending_order_symbols(log=log_message)
        orders_allowed = pending is not None
        if not orders_allowed:
            log_message("⚠️ Stato ordini pendenti sconosciuto: nessun ordine in questo ciclo.")
            pending = set()
        market_open = core.is_market_open(log=log_message)
        all_positions = fetch_open_positions()
        if all_positions is None:
            # "Alpaca non risponde" non è "nessuna posizione": con esposizione e slot sconosciuti non si compra
            log_message("⚠️ Posizioni non leggibili da Alpaca: nessun ordine in questo ciclo.")
            all_positions, orders_allowed = [], False
        positions = fetch_bot_positions(all_positions)   # senza il core SPY: stop, rischio e uscite solo del bot
        acc_total = get_account_summary()
        acc = bot_account(acc_total, all_positions, cfg, market_open=market_open)
        state = core.load_state()

        # Post-Trade Auditor: storico e posizioni ricostruiti da Alpaca
        ledger = core.sync_ledger(log=log_message) or {"trades": core.read_json_file(core.TRADE_HISTORY_PATH, []), "open": {}}
        perf = core.performance_stats(ledger["trades"])
        with state_lock:
            bot_state["ledger_open"] = {k: {kk: (vv.isoformat() if hasattr(vv, "isoformat") else vv) for kk, vv in v.items()}
                                        for k, v in ledger["open"].items()}
            bot_state["ledger_synced"] = True   # date di apertura note: il loop del Guardian può decidere le uscite
            bot_state["performance"] = perf

        # Difesa del portafoglio: hard stop, Target 3R, trailing ATR, trend, uscite anticipate (mai time-stop né stallo)
        held_yf = [p["yf_symbol"] for p in positions]
        analysis = core.market_analyst(held_yf, log=log_message) if positions else {}
        drawdown = core.drawdown_controller(acc_total, state, log=log_message)   # perdita del giorno sull'intero conto
        if positions:
            core.refresh_held_evaluations(held_yf, log=log_message,   # letture fresche degli agenti per le uscite anticipate
                                          exposure_usd=sum(abs(p["market_value"]) for p in positions),
                                          positions_count=len(positions))
        vol, stops, trailing = (core.volatility_agent(held_yf, positions, cfg, log=log_message, ledger=ledger,
                                                      market_open=market_open) if positions else ({}, {}, {}))
        # Stop effettivo dell'Agente #6 (breakeven / trailing): poi lo aggiorna il loop del Guardian ogni 20 secondi
        with state_lock:
            for key, g in trailing.items():
                bot_state["ledger_open"].setdefault(key, {}).update(
                    effective_stop_pct=g.get("effective_stop_pct"), hard_stop_pct=g.get("stop_pct"),
                    target_pct=g.get("target_pct"), atr_pct=g.get("atr_pct"), stop_basis=g.get("stop_basis"))
        risk = core.risk_manager(positions, analysis, acc, cfg, log=log_message, stops=stops, trailing=trailing, ledger=ledger,
                                 market_open=market_open)
        sold = set()
        for r in risk["positions"]:
            if r["status"] not in GUARDIAN_EXITS:
                continue
            pos = r["pos"]
            key = core.normalize_symbol(pos["symbol"])
            if not orders_allowed or key in pending:
                log_message(f"💼 [CIO] {pos['symbol']}: vendita ({r['status']}) rimandata, ordine già pendente.")
                continue
            log_message(f"💼 [CIO] SELL difensivo {pos['symbol']} ({r['status']}): {r['reason']}")
            order = execute_sell(pos, r["status"].replace("_", " "), r["reason"], auto_trade, pending, market_open,
                                 pct=r["sell_pct"], operation=journal_operation(r["status"], pos), action=r["status"],
                                 stop_price=(trailing.get(key) or {}).get("trigger"))
            if (order or not auto_trade) and r["status"] != "SCALE_OUT":   # dopo lo scaling out il runner resta
                sold.add(key)
            if order:
                request_cio(f"liquidità liberata da {pos['symbol']}")
        core.save_state(state)

        # Tier 4: CIO sulle sole schede approvate dal Comitato Rischi
        channels = core.latest_channels()
        if orders_allowed and not boot:
            rebalance_core(acc_total, all_positions, channels, cfg, auto_trade, pending, market_open)
        held_keys = {core.normalize_symbol(p["yf_symbol"]) for p in positions}
        inbox = [p for p in core.cio_inbox() if core.normalize_symbol(p["symbol"]) not in held_keys | pending]
        # Centro di Comando: CIO in pausa, blocchi del Comandante e sensibilità degli agenti
        inbox, excluded = cc.filter_inbox(inbox)
        for note in excluded:
            log_message(f"🎛️ [Comando] {note}")
        core.agent_say("CIO", f"Ciclo ({'manuale' if manual else trigger}): {len(inbox)} schede APPROVED_BY_RISK da valutare")
        log_message("📥 [CIO] Schede APPROVED_BY_RISK: " + (", ".join(
            f"{p['symbol']} (score {p['score']}, scade tra {max(0, int((p['expires_epoch'] - time.time()) / 60))} min)"
            for p in inbox) if inbox else "nessuna"))
        exposure = risk["exposure"]
        funds_stock, _ = core.buy_budget(acc, exposure, cfg, crypto=False, pct=100)
        funds_crypto, _ = core.buy_budget(acc, exposure, cfg, crypto=True, pct=100)
        account_ctx = {"equity": risk["equity"], "exposure": exposure, "funds": funds_stock, "funds_crypto": funds_crypto,
                       "pending_positions": len(core.pending_new_positions(pending, held_keys)),
                       # drawdown dal massimo sull'intero conto: il massimo storico è salvato sul capitale totale
                       "drawdown_pct": core.equity_drawdown_pct(float(acc_total.get("portfolio") or 0), state)}
        core.save_state(state)
        holdings = []
        for r in risk["positions"]:
            if core.normalize_symbol(r["pos"]["symbol"]) in sold:
                continue
            # Rotazione Intelligente: vendibili solo le tesi concretamente degradate (OFI negativo, News Score sceso)
            degraded, note = core.thesis_degraded(r["pos"]["yf_symbol"])
            holdings.append({"symbol": r["pos"]["symbol"], "yf_symbol": r["pos"]["yf_symbol"],
                             "market_value": r["pos"]["market_value"],
                             "weight_pct": r["pos"]["market_value"] / risk["equity"] * 100 if risk["equity"] else 0,
                             "pnl_pct": r["pos"]["unrealized_plpc"], "score": r["score"], "status": r["status"],
                             "degraded": degraded, "thesis_note": note, "open_risk": position_open_risk(r["pos"], trailing, stops)})

        if inbox:
            decision, source = core.ask_desk_cio(core.build_desk_cio_prompt(inbox, holdings, account_ctx, channels, cfg), log=log_message)
            if not decision or decision["action"] == "HOLD":
                # Le schede hanno già superato tutti i filtri: un HOLD dell'IA non deve lasciare ferma la liquidità
                log_message(f"🧮 {'IA in HOLD' if decision else 'Nessuna IA disponibile'}: decide il CIO quantitativo.")
                decision, source = core.quant_desk_cio(inbox, holdings, account_ctx), "Quant"
            log_message(f"💼 [CIO] Mandato proposto ({source}): {describe_decision(decision)}, convinzione "
                        f"{decision.get('conviction_score')}, allocazione {decision.get('allocation_pct')}% — "
                        f"{core.summarize_reason(decision['reason'], 240)}")
        else:
            decision, source = {"action": "HOLD", "buy_symbol": "", "sell_symbol": "",
                                "reason": "Nessuna scheda approvata dal Comitato Rischi da valutare."}, "—"

        final = core.validate_desk_decision(decision, inbox, holdings, account_ctx, cfg, channels, sold_keys=sold | pending)
        if describe_decision(final) != describe_decision(decision) or final.get("notes"):
            log_message(f"💼 [CIO] Mandato esecutivo: {describe_decision(final)}"
                        + (f" — {'; '.join(final.get('notes', []))}" if final.get("notes") else "")
                        + (f" — {final['reason']}" if final["action"] == "HOLD" and decision["action"] != "HOLD" else ""))

        core.agent_say("CIO", f"Mandato: {describe_decision(final)}"
                       + (f" · convinzione {final.get('conviction_score')} · allocazione {final.get('allocation_pct')}%"
                          if final["action"] in ("BUY", "ROTATE") else "")
                       + f" — {core.summarize_reason(final['reason'] or decision['reason'], 140)}",
                       "ok" if final["action"] in ("BUY", "ROTATE") else "info")

        # Tier 5: Execution Desk
        if drawdown["blocked"] and final["action"] in ("BUY", "ROTATE"):
            log_message(f"🚫 [Drawdown] {describe_decision(final)} annullato: acquisti bloccati "
                        f"(perdita giornaliera {drawdown['drawdown_pct']:+.2f}%).")
            final = {"action": "HOLD", "buy_symbol": "", "sell_symbol": "", "notes": [],
                     "reason": f"Acquisti bloccati dal Drawdown Controller ({drawdown['drawdown_pct']:+.2f}%)"}
        suspended = boot and final["action"] in ("BUY", "ROTATE")
        executed = False
        entry_rationale, entry_price = None, None
        if final["action"] in ("BUY", "ROTATE"):
            pitch = next((p for p in inbox if core.normalize_symbol(p["symbol"]) == core.normalize_symbol(final["buy_symbol"])), {})
            package = pitch.get("package") or {}
            entry_price = package.get("entry_price")
            entry_rationale = {
                "agents": core.quant_rationale(final["buy_symbol"]),
                "desk_cio": {"source": source, "conviction": final.get("conviction_score"),
                             "allocation_pct": final.get("allocation_pct"), "reason": final["reason"] or decision["reason"]},
                "risk_package": package,
            }
        if suspended:
            log_message(f"🌅 [Avvio] {describe_decision(final)} non eseguito: acquisti sospesi nel ciclo di avvio.")
        elif orders_allowed and final["action"] == "BUY":
            executed = bool(execute_buy(final["buy_symbol"], final["buy_amount"], auto_trade, pending,
                                        label=f"ACQUISTO CIO {final['allocation_pct']}%",
                                        stop_pct=final["dynamic_stop_loss_pct"], allocation_pct=final["allocation_pct"],
                                        conviction=final["conviction_score"], rationale=entry_rationale, price=entry_price))
        elif orders_allowed and final["action"] == "ROTATE":
            # validate_desk_decision non restituisce mai SELL: le uscite sono solo quelle del Guardian
            pos = next(p for p in positions if core.normalize_symbol(p["yf_symbol"]) == core.normalize_symbol(final["sell_symbol"]))
            executed = rotate_capital(pos, final["sell_pct"], final["buy_symbol"], final["buy_amount"], cfg, auto_trade,
                                      pending, stop_pct=final["dynamic_stop_loss_pct"], allocation_pct=final["allocation_pct"],
                                      conviction=final["conviction_score"], rationale=entry_rationale, price=entry_price)
        if inbox:
            core.record_cio_outcome(final.get("buy_symbol") or None, executed, describe_decision(final),
                                    details={**((entry_rationale or {}).get("desk_cio") or {}),
                                             "amount": final.get("buy_amount"), "stop_pct": final.get("dynamic_stop_loss_pct"),
                                             "entry_price": entry_price})
        if executed and final["action"] == "BUY":
            deploy_liquidity(inbox, final, holdings, account_ctx, cfg, channels, sold | pending, auto_trade, pending, source)
        # Tre portafogli: dopo acquisti e vendite dello swing la liquidità non usata torna nell'indice (100% investito)
        if orders_allowed and not boot:
            fresh = fetch_open_positions()
            if fresh is not None:
                rebalance_safe(get_account_summary(), fresh, cfg, auto_trade,
                               core.get_pending_order_symbols(log=log_message) or pending, market_open)
        if suspended:
            # La scheda resta APPROVED_BY_RISK: il CIO la rivaluta appena finito il ciclo di avvio, prima che scada
            request_cio(f"scheda {final['buy_symbol']} sospesa nel ciclo di avvio")

        macro = (channels.get("macro") or {})
        with state_lock:
            bot_state["cio"] = {
                "action": final["action"], "buy_symbol": final.get("buy_symbol", ""), "sell_symbol": final.get("sell_symbol", ""),
                "sell_pct": final.get("sell_pct"), "conviction": final.get("conviction_score"),
                "allocation_pct": final.get("allocation_pct"), "amount": final.get("buy_amount"),
                "stop_pct": final.get("dynamic_stop_loss_pct"), "notes": final.get("notes", []),
                "source": source, "reason": final["reason"] or decision["reason"], "proposal": describe_decision(decision),
                "suspended": suspended, "scout_approved": final["action"] in ("BUY", "ROTATE"),
                "timestamp": core.now_local().strftime("%H:%M:%S"), "trigger": "manuale" if manual else trigger,
                "macro": macro.get("regime") or {}, "vix": macro.get("vix"),
            }
        set_ai_analysis(symbol=final.get("buy_symbol") or final.get("sell_symbol") or "PORTAFOGLIO", rsi="--",
                        sentiment=f"Esposizione ${exposure:,.0f} / capitale ${risk['equity']:,.0f}",
                        ai_verdict=f"{describe_decision(final)} ({source})", reasoning=final["reason"] or decision["reason"])

        bot_state["status"] = "Attivo (In attesa ciclo)" if bot_state["active"] else "In pausa"
        log_message("=== CICLO CIO COMPLETATO ===")
        return True

    finally:
        if bot_state["status"].startswith("Scansione"):
            bot_state["status"] = "In pausa" if not bot_state["active"] else "Attivo (In attesa ciclo)"
        scan_lock.release()

# Risveglio event-driven del CIO (schede approvate o stop toccato)
cio_wake = threading.Event()
cio_trigger = {"reason": "", "urgent": False}
_trigger_lock = threading.Lock()

def request_cio(reason, urgent=False):
    with _trigger_lock:
        if not cio_wake.is_set() or urgent:
            cio_trigger.update(reason=reason, urgent=urgent or cio_trigger.get("urgent", False))
        cio_wake.set()

def background_loop():
    """CIO: ciclo programmato ogni scan_interval_min, oppure subito su richiesta (schede approvate, stop).

    Il risveglio da nuove schede rispetta un intervallo minimo (CIO_MIN_GAP_SEC); gli stop sono urgenti.
    """
    time.sleep(core.STARTUP_GRACE_SECONDS)
    try:
        core.startup_system_sync(log=log_message)
    except Exception as e:
        log_message(f"🔄 [Sync] Errore sincronizzazione di avvio: {e}")
    last_run = 0.0
    boot = True  # il primo ciclo dopo l'avvio non apre posizioni
    while True:
        beat("cio")
        if wake_event.is_set():  # bot riattivato dalla dashboard
            wake_event.clear()
            last_run = 0.0
        now = time.time()
        interval = core.get_config()["scan_interval_min"] * 60
        trigger = None
        if bot_state["active"]:
            if now - last_run >= interval:
                trigger = "programmato"
            elif cio_wake.is_set() and (cio_trigger["urgent"] or now - last_run >= core.CIO_MIN_GAP_SEC):
                trigger = cio_trigger["reason"] or "evento"
        if trigger:
            with _trigger_lock:
                cio_wake.clear()
                cio_trigger.update(reason="", urgent=False)
            last_run = now
            try:
                # Il ciclo di avvio (niente acquisti) conta come fatto solo se è stato eseguito davvero:
                # se il lock era occupato (es. Rischio Zero dalla dashboard) si riprova al giro successivo
                if run_trading_cycle(boot=boot, trigger=trigger):
                    boot = False
                else:
                    last_run = 0.0
            except Exception as e:
                boot = False
                log_message(f"Errore ciclo CIO: {e}")
        # Attesa: se c'è un evento in coda ma non è ancora passato l'intervallo minimo, pausa breve
        if cio_wake.is_set():
            time.sleep(5)
        else:
            cio_wake.wait(15)

def radar_loop():
    """Tier 1-3: sciame di micro-scout + Chief of Staff + Comitato Rischi, un paniere alla volta in rotazione.

    Non invia ordini. Controlla anche gli stop delle posizioni e, se toccati, sveglia subito il CIO.
    """
    time.sleep(core.STARTUP_GRACE_SECONDS + 20)  # dopo la sincronizzazione di avvio
    while True:
        beat("radar")
        started = time.time()
        if bot_state["active"]:
            try:
                positions = fetch_bot_positions()
                if positions is None:
                    raise RuntimeError("posizioni non leggibili da Alpaca: giro dello sciame saltato")
                held = {core.normalize_symbol(p["yf_symbol"]) for p in positions}
                pending = core.get_pending_order_symbols(log=lambda m: None) or set()
                # Agenti #1 #2 #4 in pausa dal Centro di Comando: niente nuove schede (gli stop restano controllati)
                if not cc.swarm_paused():
                    core.run_scout_swarm(held_keys=held, pending=pending, log=log_message, rotate=True,
                                         exposure_usd=sum(abs(p["market_value"]) for p in positions),
                                         positions_count=len(positions),
                                         on_approved=lambda: request_cio("schede approvate dal Comitato Rischi"))
                    core.release_memory()   # i dati del blocco appena scansionato non servono più
                    # Mercato USA chiuso: pulse silenzioso dei panieri azionari (si autolimita a 1 volta ogni 15 min)
                    core.run_closed_market_pulse(log=log_message)
                # Controllo rapido degli stop dinamici ATR di ogni posizione
                stops = bot_state.get("ledger_open", {})
                for p in positions:
                    info = stops.get(core.normalize_symbol(p["symbol"])) or {}
                    stop = core.position_stop(p, info)["stop_pct"]   # hard stop 3 x ATR reale (fascia -1.5% / -9%)
                    # Agente #6: stop rialzato a breakeven o dal trailing ATR (aggiornato dal loop del Guardian)
                    if info.get("effective_stop_pct") is not None:
                        stop = max(stop, info["effective_stop_pct"])
                    if p["unrealized_plpc"] <= stop and core.normalize_symbol(p["symbol"]) not in pending:
                        log_message(f"🛑 [Radar] {p['symbol']} a {p['unrealized_plpc']:.2f}% ha toccato lo stop {stop:+.2f}%: sveglio il CIO.")
                        request_cio(f"stop toccato su {p['symbol']}", urgent=True)
            except Exception as e:
                log_message(f"📡 Errore sciame: {e}")
        # Scansione continua: un paniere ogni RADAR_INTERVAL_SEC / numero di panieri (~20s)
        tick = core.RADAR_INTERVAL_SEC / len(core.DESK_BASKETS)
        time.sleep(max(5, tick - (time.time() - started)))

# Uniche uscite ammesse: nessun time-stop, nessuna chiusura per stallo o per età della posizione
GUARDIAN_EXITS = ("STOP_LOSS", "SCALE_OUT", "TRAILING_STOP", "BREAKEVEN_STOP", "TREND_BREAK", "THESIS_DECAY", "OFI_REVERSAL",
                  "NEWS_SHOCK")
_guardian_state = {"stops": {}, "advised": set(), "refresh": 0.0}

def guardian_tick():
    """Un giro dell'Agente #6: stop effettivo di ogni posizione e uscite eseguite subito, senza attendere il CIO."""
    positions = fetch_bot_positions()   # il core SPY non ha stop: lo gestisce solo il ribilanciamento
    if positions is None:
        return                      # Alpaca non risponde: nessuna archiviazione né uscita su dati incerti
    live = {core.normalize_symbol(p["symbol"]) for p in positions}
    _guardian_state["stops"] = {k: v for k, v in _guardian_state["stops"].items() if k in live}
    _guardian_state["advised"] = {k for k in _guardian_state["advised"] if k[0] in live}
    # Lettura riuscita (anche vuota): le posizioni chiuse, compresa l'ultima, passano tra le chiusure recenti
    core.guardian_prune(live)
    if not positions:
        return
    cfg = core.get_config()
    market_open = core.is_market_open(log=lambda m: None)
    held_yf = [p["yf_symbol"] for p in positions]
    if time.time() - _guardian_state["refresh"] >= core.GUARDIAN_REFRESH_SEC:
        _guardian_state["refresh"] = time.time()
        core.refresh_held_evaluations(held_yf, log=log_message,     # Agenti #1 #2 #4 #5 freschi per le uscite anticipate
                                      exposure_usd=sum(abs(p["market_value"]) for p in positions),
                                      positions_count=len(positions))
    with state_lock:
        open_info = {k: dict(v) for k, v in bot_state["ledger_open"].items()}
    evals = core.guardian_watch(positions, open_info, cfg, market_open)
    with state_lock:
        for key, g in evals.items():
            entry = bot_state["ledger_open"].setdefault(key, {})
            entry["effective_stop_pct"] = g["effective_stop_pct"]
            entry["hold_rationale"] = g.get("hold_rationale")
            # Stop e Target 1 dinamici sulla volatilità reale, per la dashboard
            entry.update(hard_stop_pct=g.get("stop_pct"), target_pct=g.get("target_pct"), atr_pct=g.get("atr_pct"),
                         stop_basis=g.get("stop_basis"))
    for p in positions:
        key, g = core.normalize_symbol(p["symbol"]), evals[core.normalize_symbol(p["symbol"])]
        if _guardian_state["stops"].get(key) != g["effective_stop_pct"]:
            _guardian_state["stops"][key] = g["effective_stop_pct"]
            if g["effective_stop_pct"] != g["stop_pct"]:
                log_message(f"🧿 [Agente #6 Guardian] {p['symbol']} stop effettivo {g['effective_stop_pct']:+.2f}% "
                            f"({g['stop_source']}) · PnL {g['pnl_pct']:+.2f}%")

    hits = [(p, evals[core.normalize_symbol(p["symbol"])]) for p in positions
            if evals[core.normalize_symbol(p["symbol"])]["hit"] and evals[core.normalize_symbol(p["symbol"])]["action"] in GUARDIAN_EXITS]
    if not hits:
        return
    # Stesso lock del ciclo del CIO: mai due vendite della stessa posizione in parallelo
    if not scan_lock.acquire(blocking=False):
        log_message(f"🧿 [Agente #6 Guardian] Uscite rilevate ({', '.join(p['symbol'] for p, _ in hits)}): "
                    f"ciclo del CIO in corso, riprovo al prossimo giro ({core.GUARDIAN_INTERVAL_SEC}s).")
        return
    try:
        pending = core.get_pending_order_symbols(log=log_message)
        if pending is None:
            log_message("🧿 [Agente #6 Guardian] Stato ordini pendenti sconosciuto: uscite rimandate al prossimo giro.")
            return
        auto_trade = cfg["auto_execute_trades"]
        for pos, g in hits:
            key = core.normalize_symbol(pos["symbol"])
            if key in pending:
                continue
            if not auto_trade:
                if (key, g["action"]) in _guardian_state["advised"]:
                    continue        # Advisor: il suggerimento si ripete una volta sola
                _guardian_state["advised"].add((key, g["action"]))
            log_message(f"🧿 [Agente #6 Guardian] SELL {pos['symbol']} ({g['action']}): {g['reason']}")
            core.agent_say("Agente #6 Guardian", f"{pos['symbol']} → {g['action']}: {g['reason']}", "veto")
            order = execute_sell(pos, g["action"].replace("_", " "), g["reason"], auto_trade, pending, market_open,
                                 pct=g["sell_pct"], operation=journal_operation(g["action"], pos), action=g["action"],
                                 stop_price=g.get("trigger"))
            if order:
                with _cache_lock:
                    _cache.clear()
                request_cio(f"liquidità liberata da {pos['symbol']}")
    finally:
        scan_lock.release()

def guardian_loop():
    """Agente #6 (Portfolio Guardian): loop indipendente ogni 20 secondi su tutte le posizioni aperte.

    Hard stop, Target 3R (scaling out 50%), runner con trailing ATR, Trend Break, Thesis Decay, Orderbook Reversal e News Shock
    vengono eseguiti appena scattano, senza attendere il CIO; hold_rationale viene aggiornato a ogni giro.
    Parte solo dopo il primo ciclo del CIO (date di apertura e stop sincronizzati da Alpaca).
    """
    time.sleep(core.STARTUP_GRACE_SECONDS + 15)
    while True:
        started = time.time()
        beat("guardian")
        if bot_state["active"] and bot_state.get("ledger_synced") and not cc.is_paused("06"):
            try:
                guardian_tick()
            except Exception as e:
                log_message(f"🧿 [Agente #6 Guardian] Errore: {type(e).__name__}: {e}")
        time.sleep(max(1, core.GUARDIAN_INTERVAL_SEC - (time.time() - started)))

_watchdog_warned = {}

def watchdog():
    """Segnala nei log un motore fermo (bloccato su una chiamata o morto), al massimo una volta ogni 30 minuti."""
    names = {"cio": "CIO", "radar": "Sciame", "guardian": "Guardian", "daytrade": "Day-trading"}
    for key, h in health_snapshot().items():
        if h["stale"] and time.time() - _watchdog_warned.get(key, 0) > 1800:
            _watchdog_warned[key] = time.time()
            log_message(f"🩺 [Watchdog] {names.get(key, key)} fermo da {h['ago'] // 60} minuti: possibile blocco.")

def chop_loop():
    """Agente #7 (CHOP Watchdog): auto-healing e audit dello sciame ogni 30 secondi."""
    time.sleep(core.STARTUP_GRACE_SECONDS + 30)
    while True:
        try:
            watchdog()
        except Exception as e:
            log_message(f"🩺 [Watchdog] Errore: {type(e).__name__}: {e}")
        if cc.is_paused("07"):
            time.sleep(5)
            continue
        try:
            line = core.chop_audit(log=log_message)
            if line:
                core.agent_say("CHOP", line.replace("🐝 [CHOP SWARM AUDIT] ", ""), "muted")
        except Exception as e:
            log_message(f"🐝 [CHOP] Errore audit: {e}")
        time.sleep(5)

# ---------------------------------------------------------------------------
# Capitale tattico: day-trading su SPY (agents/day_trader.py) e acquisti nel panico su VOO (agents/panic_buyer.py)
# ---------------------------------------------------------------------------
DAYTRADE_INTERVAL_SEC = 20
PANIC_ENTRY_MINUTE = 5           # tranche del panico alle 09:35 di New York (VIX della chiusura precedente)
PANIC_EXIT_TO_CLOSE_MIN = 10     # uscite del panico 10 minuti prima della chiusura (VIX e prezzo quasi di chiusura)
STALE_BARS_MIN = 5               # barre più vecchie di 5 minuti rispetto al controllo: dati fermi, nessuna decisione
_dt_state = {"date": None, "done": set(), "panic_entry": None, "panic_exit": None}
_dt_lock = threading.Lock()

def _hhmm(minute):
    return f"{9 + (30 + minute) // 60:02d}:{(30 + minute) % 60:02d}" if minute is not None else "—"

def _tactical_status(**changes):
    with state_lock:
        bot_state["tactical"] = {**bot_state.get("tactical", {}), **changes}

def _find(positions, symbol):
    return next((p for p in positions if core.normalize_symbol(p["symbol"]) == symbol), None)

def _dt_side(pos):
    if not pos or not pos["qty"]:
        return 0
    return -1 if pos["qty"] < 0 or pos.get("side") == "SHORT" else 1

def _dt_order(side, qty, tag, reason, auto_trade):
    """Invia un ordine di day-trading e attende l'esecuzione. True se eseguito (o simulato in modalità Advisor)."""
    log_message(f"📈 [Day-trading] {side} {qty} SPY — {reason}")
    if not auto_trade:
        log_message("🧭 [Advisor] Ordine di day-trading solo suggerito, nessun ordine inviato.")
        return False
    try:
        order = core.submit_daytrade_order(side, qty, tag)
    except Exception as e:
        log_message(f"📈 [Day-trading] Ordine rifiutato: {type(e).__name__}: {e}")
        return False
    filled = core.wait_for_fill(order.id, timeout=20, log=log_message)
    with _cache_lock:
        _cache.clear()
    if filled:
        core.agent_say("Day-trading", f"{side} {qty} SPY a ${float(filled.filled_avg_price):,.2f} · {reason}", "ok")
    return bool(filled)

def dt_flatten(pos, reason, auto_trade):
    """Chiude la posizione di day-trading. True se chiusa."""
    qty = abs(pos["qty"])
    if qty != int(qty):          # frazioni (non dovrebbero esistere): chiusura completa della posizione
        log_message(f"📈 [Day-trading] Chiudo {pos['symbol']} ({qty}) — {reason}")
        if not auto_trade:
            return False
        try:
            core.close_position(pos["symbol"])
            return True
        except Exception as e:
            log_message(f"📈 [Day-trading] Chiusura rifiutata: {type(e).__name__}: {e}")
            return False
    return _dt_order("SELL" if _dt_side(pos) > 0 else "BUY", int(qty), "exit", reason, auto_trade)

def dt_check(t, today, spy, cfg, pct, auto_trade, active):
    """Controllo del minuto t: stop della posizione aperta, poi eventuale ingresso (regole di agents/day_trader.py)."""
    bars, source = core.spy_minute_bars(log=log_message)
    if bars is None or bars.empty:
        log_message(f"📈 [Day-trading] Controllo delle {_hhmm(t)} saltato: barre di SPY non disponibili.")
        return
    last = bars.index.max()
    last = last.tz_convert(dtr.ET) if last.tzinfo else last
    last_minute = (last.hour - 9) * 60 + last.minute - 30
    if last.date() != today or last_minute < t - STALE_BARS_MIN:
        log_message(f"📈 [Day-trading] Controllo delle {_hhmm(t)} saltato: ultima barra di SPY delle "
                    f"{last.strftime('%H:%M')} ({source}), dati fermi.")
        return
    frames = dtr.session_frames(bars)
    bands = dtr.noise_bands(frames)
    snap = dtr.snapshot_at(frames, bands, pd.Timestamp(today), t)
    side = _dt_side(spy)
    exit_now, enter = dtr.decide(side, snap["price"], snap["upper"], snap["lower"], snap["vwap"],
                                 allow_short=cfg.get("daytrade_short", True))
    frac = dtr.exposure_fraction(pct, snap["vol"])
    fmt = lambda v: f"{v:,.2f}" if v == v else "n/d"
    detail = (f"SPY {fmt(snap['price'])} · banda {fmt(snap['lower'])}–{fmt(snap['upper'])} · VWAP {fmt(snap['vwap'])}")
    action = "nessun segnale: prezzo dentro l'area di rumore"
    if side and not exit_now:
        action = f"{'long' if side > 0 else 'short'} confermato: stop non toccato"
    if exit_now:
        action = "stop: " + ("prezzo sotto banda/VWAP" if side > 0 else "prezzo sopra banda/VWAP")
        if not dt_flatten(spy, f"{action} ({detail})", auto_trade) and auto_trade:
            enter = 0                # posizione non chiusa: nessun nuovo ingresso sopra quella vecchia
            action += " · uscita non eseguita, riprovo al prossimo controllo"
            _dt_state["done"].discard(t)
    if enter:
        if not active:
            action += " · nuovo ingresso non eseguito: bot in pausa"
        else:
            acc = get_account_summary()
            equity = float(acc.get("last_equity") or acc.get("portfolio") or 0)
            # Tre portafogli: il day-trading usa il margine intraday (di notte il capitale è nell'indice)
            cap_key = "buying_power" if sleeves.enabled(cfg) else "non_marginable_buying_power"
            shares = dtr.shares_for(equity, frac, snap["price"], float(acc.get(cap_key) or 0))
            label = "LONG" if enter > 0 else "SHORT"
            if shares <= 0:
                action = f"segnale {label} senza liquidità disponibile"
            else:
                action = f"ingresso {label} {shares} azioni ({frac * 100:.0f}% del capitale)"
                _dt_order("BUY" if enter > 0 else "SELL", shares, "long" if enter > 0 else "short",
                          f"{'sopra' if enter > 0 else 'sotto'} l'area di rumore ({detail})", auto_trade)
    log_message(f"📈 [Day-trading] Controllo delle {_hhmm(t)}: {action} — {detail} · fonte {source}")
    _tactical_status(last_check={"time": _hhmm(t), "price": snap["price"], "upper": snap["upper"], "lower": snap["lower"],
                                 "vwap": snap["vwap"], "action": action, "fraction_pct": round(frac * 100, 1),
                                 "source": source})

def panic_entry(today, voo, cfg, auto_trade):
    prev, last = core.vix_levels()
    orders = core.panic_orders(log=log_message)
    if orders is None:
        return False
    ep = pnc.episode(orders, holding=bool(voo and voo["qty"] > 0))
    acc = get_account_summary()
    d = pnc.entry_amount(prev, ep, today, float(acc.get("portfolio") or 0),
                         float(acc.get("non_marginable_buying_power") or 0), holidays=core.NYSE_HOLIDAYS)
    _tactical_status(panic={"vix_prev": prev, "vix": last, "tranches": ep["tranches"], "first": str(ep["first"] or ""),
                            "note": d["reason"]})
    if d["amount"] > 0:
        log_message(f"🛟 [Panico] BUY ${d['amount']:,.2f} di {pnc.SYMBOL} — {d['reason']}")
        if not auto_trade:
            log_message("🧭 [Advisor] Tranche del panico solo suggerita, nessun ordine inviato.")
        else:
            try:
                core.submit_panic_order("BUY", amount_usd=d["amount"])
                core.agent_say("Panico", f"Tranche ${d['amount']:,.0f} di {pnc.SYMBOL} · {d['reason']}", "ok")
            except Exception as e:
                log_message(f"🛟 [Panico] Ordine rifiutato: {type(e).__name__}: {e}")
    return True

def panic_exit(today, voo, auto_trade):
    prev, last = core.vix_levels()
    orders = core.panic_orders(log=log_message)
    if orders is None:
        return False
    ep = pnc.episode(orders, holding=True)
    if ep["first"] is None:
        return True                  # VOO non comprato dal modulo: non lo tocca
    reason = pnc.exit_reason(last, ep, today, voo["current_price"], voo["avg_entry_price"], holidays=core.NYSE_HOLIDAYS)
    _tactical_status(panic={**(bot_state.get("tactical", {}).get("panic") or {}), "vix": last, "tranches": ep["tranches"],
                            "first": str(ep["first"]), "note": reason or "posizione mantenuta: nessuna condizione di uscita"})
    if reason:
        log_message(f"🛟 [Panico] SELL {voo['qty']} {pnc.SYMBOL} — {reason}")
        if auto_trade:
            try:
                core.submit_panic_order("SELL", qty=voo["qty"])
                core.agent_say("Panico", f"Uscita da {pnc.SYMBOL} · {reason}", "ok")
            except Exception as e:
                log_message(f"🛟 [Panico] Ordine rifiutato: {type(e).__name__}: {e}")
    return True

_turbo_state = {"entry_day": None, "status_day": None}

def _turbo_refresh(today, budget, target, note=None):
    """Cassa della settimana dagli ordini "tb-" di Alpaca, per log e dashboard. None se Alpaca non risponde."""
    orders = core.turbo_orders(today, log=log_message)
    if orders is None:
        return None
    st = trb.week_state(orders, today, budget, target)
    _tactical_status(turbo={"cash": st["cash"], "budget": budget, "target": target, "bets": st["bets"],
                            "reached": st["reached"], "open": st["open"], "week": str(st["week"]),
                            "note": note or ("obiettivo raggiunto: profitti messi da parte, si riparte lunedì" if st["reached"]
                                             else "puntata alle 15:30 di New York (21:30 in Italia)")})
    return st

def turbo_odds(today, spot, side, pick, cash, target):
    """Probabilità oneste della puntata dal Time Machine (ultime 60 sedute, 10.000 repliche, seme 19). Mai bloccante."""
    try:
        bars = core.spy_5min_bars(log=log_message)
        if bars is None or bars.empty:
            return ""
        sess5 = tmc.five_minute_sessions(bars)
        pool = tmc.build_pool(sess5, pd.Timestamp(today))
        sim = tmc.simulate(pool, spot, trb.ENTRY_MINUTE // 5 - 1)
        o = trb.odds(sim["closes"], pick, cash, target)
    except Exception as e:
        log_message(f"🕰️ [Time Machine] Probabilità non calcolate: {type(e).__name__}: {e}")
        return ""
    _tactical_status(turbo={**(bot_state.get("tactical", {}).get("turbo") or {}), "odds": o})
    return (f"in the money {o['p_itm'] * 100:.0f}%, in utile {o['p_profit'] * 100:.0f}%, obiettivo della settimana "
            f"{o['p_target'] * 100:.1f}%, valore atteso {o['ev_ratio']:.2f}x il prezzo ({sim['sessions']} sedute)")

def turbo_tick(sess, cfg):
    """Modalità Turbo: puntata del budget della settimana alle 15:30, vendita 3 minuti prima della chiusura."""
    today, minute, to_close = sess["date"], sess["minute"], sess["to_close"]
    budget, target = float(cfg.get("turbo_weekly_usd") or 0), float(cfg.get("turbo_target_usd") or trb.DEFAULT_TARGET_USD)
    auto_trade, active = cfg["auto_execute_trades"], bot_state["active"]
    exiting = to_close is not None and to_close <= trb.EXIT_TO_CLOSE_MIN
    entering = trb.entry_due(minute) and _turbo_state["entry_day"] != today
    if _turbo_state["status_day"] != today and not exiting:
        if _turbo_refresh(today, budget, target) is not None:
            _turbo_state["status_day"] = today
    if not exiting and not entering:
        return
    positions = fetch_open_positions()
    if positions is None:
        return
    options = [p for p in positions if p.get("is_option") and p["symbol"].startswith(trb.SYMBOL)]
    if exiting:
        pending = core.get_pending_order_symbols(log=log_message)
        if pending is None:
            return
        for p in options:
            if core.normalize_symbol(p["symbol"]) in pending:
                continue
            qty = int(abs(p["qty"]))
            log_message(f"🎲 [Turbo] Vendo {qty} {p['symbol']} prima della chiusura — risultato {p['unrealized_pl']:+,.2f} $")
            if auto_trade and qty > 0:
                try:
                    core.submit_turbo_order("SELL", p["symbol"], qty)
                    core.agent_say("Turbo", f"Venduto {p['symbol']} · risultato {p['unrealized_pl']:+,.0f} $", "ok")
                except Exception as e:
                    log_message(f"🎲 [Turbo] Vendita rifiutata: {type(e).__name__}: {e}")
        _turbo_state["status_day"] = None        # cassa aggiornata al giro successivo
        return
    _turbo_state["entry_day"] = today            # un tentativo al giorno, anche se non si punta
    st = _turbo_refresh(today, budget, target)
    if st is None:
        _turbo_state["entry_day"] = None         # Alpaca non risponde: si riprova entro la finestra delle 15:30
        return
    if st["reached"]:
        log_message(f"🎲 [Turbo] Obiettivo della settimana raggiunto ({st['cash']:,.2f} $ ≥ {target:,.0f} $): "
                    "profitti messi da parte, nessuna puntata fino a lunedì.")
        return
    if st["open"] or options or st["bet_today"]:
        return
    if not active:
        log_message("🎲 [Turbo] Bot in pausa: nessuna puntata oggi.")
        return
    bars, source = core.spy_minute_bars(log=log_message)
    if bars is None or bars.empty:
        log_message("🎲 [Turbo] Barre di SPY non disponibili: nessuna puntata oggi.")
        return
    frames = dtr.session_frames(bars)
    day = pd.Timestamp(today)
    if day not in frames["close"].index:
        log_message("🎲 [Turbo] Barre di oggi non disponibili: nessuna puntata oggi.")
        return
    prev_close = dtr.noise_bands(frames)["prev_close"].get(day)
    price_10 = float(frames["close"].loc[day, trb.SIGNAL_MINUTE])
    spot = float(bars["close"].iloc[-1])
    side = trb.direction(prev_close, price_10)
    if side == 0:
        log_message("🎲 [Turbo] Prima mezz'ora piatta: nessuna direzione, nessuna puntata oggi.")
        return
    try:
        contracts = core.option_chain(today, side, spot)
        quotes = core.option_quotes([c["symbol"] for c in contracts])
    except Exception as e:
        log_message(f"🎲 [Turbo] Catena delle opzioni non disponibile: {type(e).__name__}: {e}")
        return
    pick = trb.choose_contract(contracts, quotes, spot, side, st["cash"])
    move = (price_10 / prev_close - 1) * 100
    if not pick:
        log_message(f"🎲 [Turbo] Nessun contratto {'call' if side > 0 else 'put'} entro {st['cash']:,.2f} $ "
                    f"(SPY {spot:,.2f}): nessuna puntata oggi.")
        return
    reason = (f"prima mezz'ora {move:+.2f}% → {pick['type']} strike {pick['strike']:g}, {pick['qty']} contratti a "
              f"{pick['ask']:.2f} = {pick['cost']:,.2f} $ (cassa della settimana {st['cash']:,.2f} $)")
    odds_text = turbo_odds(today, spot, side, pick, st["cash"], target)
    if odds_text:
        reason += f" · Time Machine: {odds_text}"
    log_message(f"🎲 [Turbo] Puntata: {reason}")
    _tactical_status(turbo={**(bot_state.get("tactical", {}).get("turbo") or {}), "note": f"puntata di oggi: {reason}"})
    if not auto_trade:
        log_message("🧭 [Advisor] Puntata Turbo solo suggerita, nessun ordine inviato.")
        return
    try:
        order = core.submit_turbo_order("BUY", pick["symbol"], pick["qty"], pick["ask"])
    except Exception as e:
        log_message(f"🎲 [Turbo] Ordine rifiutato (opzioni abilitate sul conto?): {type(e).__name__}: {e}")
        return
    filled = core.wait_for_fill(order.id, timeout=20, log=log_message)
    if not filled:
        try:
            core.cancel_order(order.id)
        except Exception:
            pass
        log_message("🎲 [Turbo] Ordine non eseguito al prezzo lettera in 20 secondi: annullato.")
        return
    core.agent_say("Turbo", f"Puntata {pick['qty']} {pick['symbol']} · {pick['cost']:,.0f} $", "ok")
    with _cache_lock:
        _cache.clear()

def daytrade_tick():
    """Un giro del capitale tattico: panico all'apertura e in chiusura, controlli ogni 30 minuti, flat prima della chiusura.

    Esegue anche la modalità Turbo (indipendente dalla quota del capitale tattico)."""
    cfg = core.get_config()
    pct = core.tactical_pct(cfg)
    turbo_on = float(cfg.get("turbo_weekly_usd") or 0) > 0
    if pct <= 0:
        _tactical_status(enabled=False, state="disattivato")
        if not turbo_on:
            return
    sess = core.market_session()
    if sess["open"] is None:
        return                       # orologio di Alpaca non disponibile: si riprova al prossimo giro
    if not sess["open"]:
        if pct > 0:
            _tactical_status(enabled=True, pct=pct, state="mercato chiuso", next_check="10:00")
        return
    if turbo_on:
        try:
            turbo_tick(sess, cfg)
        except Exception as e:
            log_message(f"🎲 [Turbo] Errore: {type(e).__name__}: {e}")
    if pct <= 0:
        return
    today = sess["date"]
    if _dt_state["date"] != today:
        _dt_state.update(date=today, done=set())
        log_message(f"📈 [Day-trading] Borsa aperta: controlli ogni 30 minuti dalle 16:00 alle 21:30 italiane "
                    f"(fino al {pct:.0f}% del conto in giornata).")
    all_positions = fetch_open_positions()
    pending = core.get_pending_order_symbols(log=log_message)
    if all_positions is None or pending is None:
        return                       # stato del conto sconosciuto: nessuna decisione
    spy, voo = _find(all_positions, dtr.SYMBOL), _find(all_positions, pnc.SYMBOL)
    auto_trade, active = cfg["auto_execute_trades"], bot_state["active"]
    minute, to_close = sess["minute"], sess["to_close"]

    if cfg.get("panic_buy", True):
        if voo and to_close <= PANIC_EXIT_TO_CLOSE_MIN and _dt_state["panic_exit"] != today \
                and pnc.SYMBOL not in pending:
            if panic_exit(today, voo, auto_trade):
                _dt_state["panic_exit"] = today
        if active and minute >= PANIC_ENTRY_MINUTE and _dt_state["panic_entry"] != today and pnc.SYMBOL not in pending:
            if panic_entry(today, voo, cfg, auto_trade):
                _dt_state["panic_entry"] = today

    if dtr.SYMBOL in pending:
        return
    if spy and (to_close <= dtr.FLAT_BEFORE_CLOSE_MIN or minute < dtr.CHECK_STEP_MIN):
        # chiusura di fine giornata; prima del primo controllo: posizione rimasta da ieri (riavvio a cavallo della chiusura)
        dt_flatten(spy, "chiusura di fine giornata: nessuna posizione overnight" if to_close <= dtr.FLAT_BEFORE_CLOSE_MIN
                   else "posizione rimasta dalla seduta precedente", auto_trade)
        return
    upcoming = [c for c in dtr.check_minutes() if c >= minute]
    _tactical_status(enabled=True, pct=pct, short=cfg.get("daytrade_short", True),
                     state=("long" if _dt_side(spy) > 0 else "short" if _dt_side(spy) < 0 else "flat"),
                     position={"qty": spy["qty"], "entry": spy["avg_entry_price"], "pnl": spy["unrealized_pl"],
                               "pnl_pct": spy["unrealized_plpc"]} if spy else None,
                     next_check=_hhmm(upcoming[0]) if upcoming else "chiusura")
    if to_close <= dtr.FLAT_BEFORE_CLOSE_MIN:
        return
    t = dtr.check_due(minute, _dt_state["done"])
    if t is None:
        return
    _dt_state["done"].add(t)
    dt_check(t, today, spy, cfg, pct, auto_trade, active)

def daytrade_loop():
    """Capitale tattico: giro ogni 20 secondi, indipendente da CIO e sciame (simboli separati: SPY e VOO)."""
    time.sleep(core.STARTUP_GRACE_SECONDS + 5)
    while True:
        started = time.time()
        beat("daytrade")
        try:
            with _dt_lock:
                daytrade_tick()
        except Exception as e:
            log_message(f"📈 [Day-trading] Errore: {type(e).__name__}: {e}")
        time.sleep(max(1, DAYTRADE_INTERVAL_SEC - (time.time() - started)))

def keep_alive_url():
    base = os.getenv("RENDER_EXTERNAL_URL")
    if base:
        return base.rstrip("/") + "/ping"
    return f"http://127.0.0.1:{os.getenv('PORT', '5000')}/ping"

_keep_alive = {"ok": 0}

def keep_alive_loop():
    """Anti-Sleep: self-ping periodico per evitare lo spegnimento per inattività (es. Render free)."""
    time.sleep(KEEP_ALIVE_FIRST_SEC)
    while True:
        if not core.get_config()["keep_alive_enabled"]:
            continue
        url = keep_alive_url()
        try:
            r = requests.get(url, timeout=5)
            if r.ok:
                _keep_alive["ok"] += 1
                if _keep_alive["ok"] % 15 == 1:      # nei log una riga all'ora, non ogni 4 minuti
                    log_message("[Keep-Alive] Self-ping completato")
            else:
                log_message(f"[Keep-Alive] Self-ping fallito: HTTP {r.status_code} ({url})")
        except Exception as e:
            log_message(f"[Keep-Alive] Errore self-ping verso {url}: {e}")
        time.sleep(KEEP_ALIVE_INTERVAL)

app = Flask(__name__)
# Render (e simili) stanno dietro un proxy: serve per IP reale e schema https
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
app.config.update(
    SECRET_KEY=core.get_secret_key(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.getenv("RENDER_EXTERNAL_URL")),
    PERMANENT_SESSION_LIFETIME=datetime.timedelta(days=7),
)
core.get_dashboard_password()  # genera (e stampa nei log) la password al primo avvio se non configurata

# NB: lo stato è in memoria nel processo. Avviare con UN solo worker
# (vedi Procfile), altrimenti ogni worker eseguirebbe il proprio loop di trading.
_threads_lock = threading.Lock()
_threads_pid = None

def start_background_threads():
    """Avvia i thread di trading e Keep-Alive una sola volta per processo.

    Con gunicorn --preload l'app viene importata nel master prima del fork e i thread
    avviati lì non esistono nel worker che serve la dashboard: per questo sotto gunicorn
    vengono avviati nel worker (gunicorn.conf.py o, in alternativa, alla prima richiesta).
    """
    global _threads_pid
    with _threads_lock:
        if _threads_pid == os.getpid():
            return
        _threads_pid = os.getpid()
    threading.Thread(target=background_loop, daemon=True).start()
    threading.Thread(target=keep_alive_loop, daemon=True).start()
    threading.Thread(target=radar_loop, daemon=True).start()
    threading.Thread(target=chop_loop, daemon=True).start()
    threading.Thread(target=guardian_loop, daemon=True).start()
    threading.Thread(target=daytrade_loop, daemon=True).start()
    log_message(f"🧵 Thread di trading, radar Esploratore, Guardian ({core.GUARDIAN_INTERVAL_SEC}s) e Keep-Alive avviati "
                f"(PID {os.getpid()})")
    cfg = core.get_config()
    mode = "Auto-Trading attivo" if cfg["auto_execute_trades"] else "Advisor (nessun ordine)"
    locked = core.env_overrides()
    source = (f"fissata da {core.ENV_OVERRIDES['auto_execute_trades']}" if "auto_execute_trades" in locked
              else "default/config.json (BOT_AUTO_EXECUTE non impostata)")
    log_message(f"⚙️ Modalità di avvio: {mode} — {source}")
    if locked:
        log_message(f"⚙️ Impostazioni fissate da variabili d'ambiente: "
                    f"{', '.join(f'{core.ENV_OVERRIDES[k]}={v}' for k, v in locked.items())}")
    log_message(f"⚙️ Configurazione (priorità crescente): {' → '.join(core.config_sources())}")
    log_message(f"⏳ Grace period di {core.STARTUP_GRACE_SECONDS}s, poi sincronizzazione con Alpaca e ciclo di avvio.")

@app.before_request
def ensure_background_threads():
    start_background_threads()

# gunicorn imposta SERVER_SOFTWARE prima di importare l'app (anche con --preload)
if "gunicorn" not in os.getenv("SERVER_SOFTWARE", ""):
    start_background_threads()

@app.route("/login", methods=["GET", "POST"])
def login():
    if is_logged_in():
        return redirect(url_for("index"))
    error = None
    if request.method == "POST":
        ip = request.remote_addr or "?"
        blocked = login_blocked_for(ip)
        if blocked:
            error = f"Troppi tentativi errati. Riprova tra {blocked} secondi."
        elif hmac.compare_digest(request.form.get("password", "").encode(), core.get_dashboard_password().encode()):
            with _failed_lock:
                _failed_logins.pop(ip, None)
            session.clear()
            session.permanent = True
            session["auth"] = True
            log_message(f"🔐 Login dashboard riuscito da {ip}")
            return redirect(url_for("index"))
        else:
            register_failed_login(ip)
            log_message(f"🔐 Tentativo di login fallito da {ip}")
            error = "Password errata."
    return render_template("login.html", error=error), (401 if error else 200)

@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/")
def index():
    if not is_logged_in():
        return redirect(url_for("login"))
    # Il token è inserito solo nella pagina riservata, dopo il login
    return render_template("index.html", api_token=core.get_api_token())

@app.route("/ping")
def ping():
    return jsonify({"status": "alive", "timestamp": core.now_local().isoformat()}), 200

def account_with_pnl():
    acc = dict(get_account_summary())
    acc.update(core.pnl_summary(acc.get("portfolio", 0) or 0, acc.get("last_equity", 0) or 0))
    positions = cached("positions", get_open_positions)
    acc["exposure"] = round(sum(abs(p["market_value"]) for p in positions), 2)
    return acc

def positions_with_allocation():
    """Posizioni con allocazione del CIO, convinzione, stop e schede del Guardian (buy_thesis, hold_rationale, exit_reason)."""
    out = []
    guardian = core.guardian_snapshot()["positions"]
    for p in cached("positions", get_open_positions):
        key = core.normalize_symbol(p["symbol"])
        info = bot_state.get("ledger_open", {}).get(key, {})
        g = guardian.get(key) or {}
        out.append({**p, "allocation_pct": info.get("allocation_pct"), "conviction": info.get("conviction"),
                    # stop/target dinamici ATR calcolati dal Guardian (ogni 20 s)
                    "stop_pct": info.get("hard_stop_pct"), "target_pct": info.get("target_pct"),
                    "atr_pct": info.get("atr_pct"), "stop_basis": info.get("stop_basis"),
                    "effective_stop_pct": info.get("effective_stop_pct"), "opened_at": info.get("opened_at"),
                    "buy_thesis": g.get("buy_thesis"), "hold_rationale": g.get("hold_rationale"),
                    "exit_reason": g.get("exit_reason"), "trade_class": g.get("trade_class"), "horizon": g.get("horizon"),
                    "scaled_out": bool(g.get("scaled"))})
    return out

@app.route("/api/data")
@require_login
def api_data():
    if is_logged_in():
        core.mark_user_seen()   # dashboard aperta: le operazioni eseguite ora non sono "offline"
    # Risposta incrementale: il client indica l'ultimo id di log e di dialogo già ricevuti
    since_log = request.args.get("since_log", default=0, type=int)
    since_dialogue = request.args.get("since_dialogue", default=0, type=int)
    with state_lock:
        bot = {
            "active": bot_state["active"],
            "last_scan": bot_state["last_scan"],
            "status": bot_state["status"],
            "logs": [l for l in bot_state["logs"] if l["id"] > since_log],
            "latest_ai_analysis": dict(bot_state["latest_ai_analysis"]),
            "cio": dict(bot_state["cio"]),
            "performance": dict(bot_state["performance"]),
            "tactical": dict(bot_state.get("tactical") or {}),
            "sleeves": dict(bot_state.get("sleeves") or {}),
            "max_positions": allocator.MAX_POSITIONS,
            "health": health_snapshot(),
        }
    return jsonify({
        "account": cached("account_pnl", account_with_pnl),
        "positions": positions_with_allocation(),
        "closed_positions": list(reversed(core.guardian_snapshot()["closed"][-10:])),
        "bot": bot,
        "radar": core.radar_snapshot(),
        "agent_dialogue": core.dialogue_since(since_dialogue),
        # id più recenti disponibili: se sono inferiori a quelli del client il server è stato riavviato
        "log_head": bot_state["logs"][-1]["id"] if bot_state["logs"] else 0,
        "dialogue_head": core.dialogue_head(),
        "sources": {
            "yfinance": "Yahoo Finance API (News & Historical)",
            "alpaca": "Alpaca Trading API v2",
            "ai": "Groq (CIO) / Gemini di riserva + motore quantitativo",
            "ta": "Indicatori Tecnici RSI(14) e SMA"
        }
    })

def _cancel_open_orders(alpaca_symbol):
    """Annulla gli ordini aperti di un solo simbolo (altrimenti le quote restano bloccate)."""
    from alpaca.trading.enums import QueryOrderStatus
    from alpaca.trading.requests import GetOrdersRequest
    key = core.normalize_symbol(alpaca_symbol)
    for o in alpaca_client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN)):
        if core.normalize_symbol(o.symbol) == key:
            alpaca_client.cancel_order_by_id(o.id)

def _find_position(symbol):
    key = core.normalize_symbol(symbol)
    return next((p for p in get_open_positions() if core.normalize_symbol(p["symbol"]) == key), None)

@app.route("/api/positions/<symbol>")
@require_login
def api_position_detail(symbol):
    """Scheda di una posizione aperta: apertura, prezzi, PnL, rationale dei 5 agenti, stop e take profit."""
    pos = _find_position(symbol)
    if not pos:
        return jsonify({"status": "error", "message": f"Nessuna posizione aperta su {symbol}"}), 404
    info = bot_state.get("ledger_open", {}).get(core.normalize_symbol(pos["symbol"]), {})
    entry = core.last_entry_execution(pos["yf_symbol"])
    rationale = (entry or {}).get("rationale") or {}
    rationale_source = "al momento dell'acquisto" if rationale.get("agents") else None
    if not rationale.get("agents"):
        live = core.quant_rationale(pos["yf_symbol"], max_age_sec=None)
        if live:
            rationale = {**rationale, "agents": live}
            rationale_source = "ultima valutazione disponibile (acquisto non registrato nel journal)"
    avg = pos["avg_entry_price"]
    dyn = core.position_stop(pos, info)   # Stop e Target 1 sulla volatilità reale (ATR 14)
    stop_pct = dyn["stop_pct"]
    take_profit = round(avg * (1 + dyn["target_pct"] / 100), 6) if avg else None
    g = core.guardian_snapshot()["positions"].get(core.normalize_symbol(pos["symbol"])) or {}
    return jsonify({
        "position": pos,
        "opened_at": info.get("opened_at") or (entry or {}).get("timestamp"),
        "allocation_pct": info.get("allocation_pct"), "conviction": info.get("conviction"),
        "stop_loss": {"pct": stop_pct, "price": round(avg * (1 + stop_pct / 100), 6) if avg else None,
                      "source": f"hard stop {dyn['stop_basis']}" + (f" (ATR {dyn['atr_pct']:.2f}%)" if dyn["atr_pct"] else "")
                                + ", fascia 1.2-3.5%",
                      "atr_pct": dyn["atr_pct"], "effective_pct": info.get("effective_stop_pct")},
        "take_profit": {"price": take_profit, "label": "Target 1 (3R = 3 x stop): scaling out 50%, poi trailing senza tetto",
                        "pct": dyn["target_pct"]},
        "guardian": {"buy_thesis": g.get("buy_thesis"), "hold_rationale": g.get("hold_rationale"),
                     "exit_reason": g.get("exit_reason"), "trade_class": g.get("trade_class"), "horizon": g.get("horizon"),
                     "scale_out": g.get("scale_out"), "hold_updated_at": g.get("hold_updated_at")},
        "rationale": rationale or None, "rationale_source": rationale_source,
        "entry_execution": entry,
    })

@app.route("/api/positions/<symbol>/close", methods=["POST"])
@require_token
def api_position_close(symbol):
    """🔴 VENDI SUBITO: chiusura manuale immediata di una singola posizione."""
    if not alpaca_client:
        return jsonify({"status": "error", "message": "Credenziali Alpaca non configurate."}), 503
    # Stesso lock del CIO e del Guardian: mai due vendite della stessa posizione in parallelo.
    # Attesa breve (non non-bloccante): l'utente ha chiesto di vendere subito.
    if not scan_lock.acquire(timeout=MANUAL_SELL_LOCK_TIMEOUT):
        return jsonify({"status": "warning", "message": "Ciclo del CIO o del Guardian in corso: riprova tra qualche secondo."}), 409
    try:
        pos = _find_position(symbol)    # riletta sotto lock: il Guardian potrebbe averla appena chiusa
        if not pos:
            return jsonify({"status": "error", "message": f"Nessuna posizione aperta su {symbol}"}), 404
        try:
            _cancel_open_orders(pos["symbol"])
        except Exception as e:
            log_message(f"Errore annullamento ordini aperti di {pos['symbol']}: {e}")
        try:
            order = core.close_position(pos["symbol"])
        except Exception as e:
            log_message(f"Errore vendita manuale {pos['symbol']}: {e}")
            return jsonify({"status": "error", "message": f"Vendita di {pos['symbol']} non riuscita: {e}"}), 502
        log_message(f"🔴 VENDI SUBITO dalla dashboard: {pos['qty']} x {pos['symbol']} (ID: {getattr(order, 'id', '?')})")
        try:
            core.agent_say("Execution Desk", f"SELL 100% {pos['symbol']} (manuale, dashboard) inviato ad Alpaca", "veto")
            record_sell(pos, "MANUAL SELL", order, reason="Vendi subito (dashboard)", source="manual", action="MANUAL")
        except Exception as e:
            log_message(f"[!] Vendita {pos['symbol']} inviata ma registro non aggiornato: {type(e).__name__}: {e}")
    finally:
        scan_lock.release()
    with _cache_lock:
        _cache.clear()
    return jsonify({"status": "success", "message": f"Vendita di {pos['symbol']} inviata."})

DE_RISK_SELL_PCT = 50.0

@app.route("/api/position/de-risk", methods=["POST"])
@require_token
def api_position_de_risk():
    """🛡️ RISCHIO ZERO: vende il 50% a mercato e porta lo stop del resto a breakeven + commissioni.

    Solo su posizioni in profitto. Il restante 50% resta aperto e gestito dall'Agente #6 come runner
    (Trailing ATR Stop standard), esattamente come dopo il Target 1.
    """
    if not alpaca_client:
        return jsonify({"status": "error", "message": "Credenziali Alpaca non configurate."}), 503
    data = request.get_json(silent=True) or {}
    symbol = str(data.get("symbol") or "").strip()
    if not symbol:
        return jsonify({"status": "error", "message": "Specificare il simbolo della posizione"}), 400
    pos = _find_position(symbol)
    if not pos:
        return jsonify({"status": "error", "message": f"Nessuna posizione aperta su {symbol}"}), 404
    if "SHORT" in pos["side"]:
        return jsonify({"status": "error", "message": f"{pos['symbol']}: Rischio Zero disponibile solo su posizioni long"}), 400
    key = core.normalize_symbol(pos["symbol"])
    state = core.guardian_position_state(pos)
    check = core.portfolio_guardian().de_risk_check(pos["avg_entry_price"], pos["current_price"], pos["is_crypto"],
                                                    scaled_out=bool(state.get("scaled")), sell_pct=DE_RISK_SELL_PCT)
    if not check["ok"]:
        return jsonify({"status": "error", "message": f"Rischio Zero non applicabile a {pos['symbol']}: {check['reason']}"}), 409
    # Stesso lock del CIO e del Guardian: mai due vendite della stessa posizione in parallelo
    if not scan_lock.acquire(blocking=False):
        return jsonify({"status": "warning", "message": "Ciclo del CIO o del Guardian in corso: riprova tra qualche secondo."}), 409
    try:
        pending = core.get_pending_order_symbols(log=log_message)
        if pending is None:
            return jsonify({"status": "error", "message": "Stato degli ordini pendenti non disponibile: riprova."}), 503
        if key in pending:
            return jsonify({"status": "error", "message": f"{pos['symbol']}: c'è già un ordine pendente, riprova dopo l'esecuzione."}), 409
        try:
            order = core.close_position_pct(pos["symbol"], DE_RISK_SELL_PCT)
        except Exception as e:
            log_message(f"Errore Rischio Zero {pos['symbol']}: {e}")
            return jsonify({"status": "error", "message": f"Vendita parziale di {pos['symbol']} non riuscita: {e}"}), 502
        reason = f"Rischio Zero (dashboard): {check['reason']}"
        record_sell(pos, journal_operation("DE_RISK"), order, pct=DE_RISK_SELL_PCT, reason=reason, source="manual",
                    action="DE_RISK")
        request_cio(f"liquidità liberata da {pos['symbol']} (Rischio Zero)")
    finally:
        scan_lock.release()
    with state_lock:   # il Radar usa subito il nuovo stop; il Guardian lo ricalcola (trailing ATR) al prossimo giro
        bot_state["ledger_open"].setdefault(key, {})["effective_stop_pct"] = round(check["breakeven_pct"], 2)
    note = "" if pos["is_crypto"] or core.is_market_open(log=lambda m: None) else " (mercato chiuso: eseguita all'apertura)"
    log_message(f"🛡️ RISCHIO ZERO {pos['symbol']}: venduto {DE_RISK_SELL_PCT:.0f}% (ID: {getattr(order, 'id', '?')}), "
                f"stop del resto a breakeven ${check['stop_price']:,.4f}{note}")
    core.agent_say("Agente #6 Guardian", f"🛡️ Rischio Zero su {pos['symbol']}: {check['reason']}", "ok")
    with _cache_lock:
        _cache.clear()
    return jsonify({"status": "success",
                    "message": f"Rischio Zero attivo su {pos['symbol']}: venduto {DE_RISK_SELL_PCT:.0f}%, stop del resto a "
                               f"breakeven ${check['stop_price']:,.4f}{note}.",
                    "sold_pct": DE_RISK_SELL_PCT, "sold_qty": pos["qty"] * DE_RISK_SELL_PCT / 100,
                    "breakeven_stop_pct": check["breakeven_pct"], "breakeven_stop_price": check["stop_price"],
                    "order_id": str(getattr(order, "id", "") or "")})

@app.route("/api/history")
@require_login
def api_history():
    """Registro operazioni; ?offline=1 solo quelle eseguite mentre la dashboard era chiusa."""
    offline = request.args.get("offline", "0") in ("1", "true")
    limit = max(1, min(request.args.get("limit", default=200, type=int), 1000))
    return jsonify({"executions": core.list_executions(offline_only=offline, limit=limit)})

@app.route("/api/orders")
@require_login
def api_orders():
    """Storico ordini Alpaca dal giorno ?since=AAAA-MM-GG (default: 30 giorni fa), anche core SPY e ordini manuali.

    ?symbol=SPY filtra un titolo. In "summary" i totali comprati/venduti per origine (core SPY, bot, altro).
    """
    import datetime as dt
    raw = request.args.get("since")
    try:
        since = dt.date.fromisoformat(raw) if raw else dt.date.today() - dt.timedelta(days=30)
    except ValueError:
        return jsonify({"status": "error", "message": "since deve essere una data nel formato AAAA-MM-GG"}), 400
    rows = core.order_history(since, symbol=request.args.get("symbol") or None, log=log_message)
    if rows is None:
        return jsonify({"status": "error", "message": "Storico ordini non leggibile da Alpaca"}), 503
    summary = {}
    for r in rows:
        s = summary.setdefault(r["source"], {"orders": 0, "bought_usd": 0.0, "sold_usd": 0.0})
        s["orders"] += 1
        if r["status"] == "filled" and r["filled_qty"] and r["filled_avg_price"]:
            value = round(r["filled_qty"] * r["filled_avg_price"], 2)
            s["bought_usd" if r["side"] == "BUY" else "sold_usd"] += value
    for s in summary.values():
        s["bought_usd"], s["sold_usd"] = round(s["bought_usd"], 2), round(s["sold_usd"], 2)
    return jsonify({"since": since.isoformat(), "count": len(rows), "summary": summary, "orders": rows})

_activity_cache = {"ts": 0.0, "rows": None}

@app.route("/api/activity")
@require_login
def api_activity():
    """Ultime operazioni eseguite su Alpaca, di tutti i portafogli (swing, day-trading, indice), cache 60 secondi."""
    import datetime as dt
    if _activity_cache["rows"] is None or time.time() - _activity_cache["ts"] > 60:
        rows = core.order_history(dt.date.today() - dt.timedelta(days=5), log=log_message)
        if rows is None:
            return jsonify({"status": "error", "message": "Storico ordini non leggibile da Alpaca"}), 503
        filled = [r for r in rows if r["status"] == "filled" and r.get("filled_at")]
        filled.sort(key=lambda r: r["filled_at"], reverse=True)
        _activity_cache.update(ts=time.time(), rows=filled[:25])
    return jsonify({"orders": _activity_cache["rows"]})

@app.route("/api/audit")
@require_login
def api_audit():
    """📜 Audit Agenti & Revisioni: bocciate (ultime 5h), approvate/eseguite e pagella dei 7 Agenti."""
    stage = request.args.get("stage") or None
    limit = max(1, min(request.args.get("limit", default=300, type=int), 1000))
    held = [p["yf_symbol"] for p in get_open_positions()]
    return jsonify(core.audit_board(held_symbols=held, stage=stage, limit=limit))

@app.route("/api/settings", methods=["GET"])
@require_login
def api_settings_get():
    return jsonify(core.public_config())

@app.route("/api/settings", methods=["POST"])
@require_token
def api_settings_post():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "message": "Corpo JSON non valido"}), 400
    try:
        core.update_config(data)
    except ValueError as e:
        return jsonify({"status": "error", "message": str(e)}), 400
    except OSError as e:
        return jsonify({"status": "error", "message": f"Impossibile salvare config.json: {e}"}), 500
    log_message("⚙️ Impostazioni aggiornate da Dashboard Web.")
    return jsonify({"status": "success", "message": "Impostazioni salvate", "settings": core.public_config()})

@app.route("/api/scan", methods=["POST"])
@app.route("/api/trigger", methods=["POST"])
@require_token
def api_trigger():
    if scan_lock.locked():
        return jsonify({"status": "warning", "message": "Il CIO sta già valutando: attendi la fine del ciclo."})

    log_message("⚡ Forza CIO dalla dashboard: valutazione immediata delle schede in coda.")
    core.agent_say("CIO", "⚡ Override manuale: valutazione immediata della coda", "alert")
    threading.Thread(target=run_trading_cycle, kwargs={"manual": True, "trigger": "⚡ Forza CIO"}, daemon=True).start()
    return jsonify({"status": "success", "message": "CIO attivato: valutazione delle schede in coda"})

def set_bot_active(active):
    bot_state["active"] = bool(active)
    if bot_state["active"]:
        wake_event.set()  # riparte subito senza attendere l'intervallo
    elif not scan_lock.locked():
        bot_state["status"] = "In pausa"
    log_message(f"Stato Bot impostato a: Active={bot_state['active']}")

@app.route("/api/toggle", methods=["POST"])
@require_token
def api_toggle():
    set_bot_active(not bot_state["active"])
    return jsonify({"active": bot_state["active"], "is_running": bot_state["active"]})

# ============ CENTRO DI COMANDO: Agent Matrix e Stanza dei Dipendenti AI ============

def _agent_feeds():
    with state_lock:
        logs = list(bot_state["logs"])
    return logs, core.dialogue_since(0)

@app.route("/api/agents")
@require_login
def api_agents():
    """Agent Matrix: stato (attivo / in pausa / elaborazione), azione corrente e controlli dei 7 agenti."""
    logs, dialogue = _agent_feeds()
    return jsonify(cc.agents_snapshot(bot_state["active"], scan_lock.locked(), logs, dialogue))

@app.route("/api/agents/<aid>/brain")
@require_login
def api_agent_brain(aid):
    """ISPEZIONA CERVELLO: flusso di pensiero dettagliato di un agente (log e dialoghi che lo riguardano)."""
    if aid not in cc.AGENTS:
        return jsonify({"status": "error", "message": f"Agente {aid} inesistente"}), 404
    logs, dialogue = _agent_feeds()
    snap = next(a for a in cc.agents_snapshot(bot_state["active"], scan_lock.locked(), logs, dialogue)["agents"]
                if a["id"] == aid)
    return jsonify({"agent": snap, "thoughts": cc.thoughts_for(aid, logs, dialogue, limit=80)})

@app.route("/api/agents/<aid>/control", methods=["POST"])
@require_token
def api_agent_control(aid):
    """Azioni rapide: {"paused": true|false} e/o {"sensitivity": 0|1|2}."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "message": "Corpo JSON non valido"}), 400
    sens = data.get("sensitivity")
    try:
        state = cc.set_agent(aid, paused=data.get("paused"), sensitivity=int(sens) if sens is not None else None)
    except (TypeError, ValueError) as e:
        return jsonify({"status": "error", "message": str(e)}), 400
    title = cc.AGENTS[aid]["title"]
    what = ("in pausa" if state["paused"] else "attivo") if "paused" in data else \
        f"sensibilità {cc.SENSITIVITY_LABELS[state['sensitivity']]}"
    log_message(f"🎛️ [Comando] {title}: {what} (dashboard)")
    core.agent_say("Centro di Comando", f"{title} → {what}", "alert")
    return jsonify({"status": "success", "message": f"{title}: {what}", "agent": state})

@app.route("/api/controls/blocks", methods=["POST"])
@require_token
def api_blocks():
    """Rimuove un blocco del Comandante ({"kind", "value"}) o tutti ({"clear": true})."""
    data = request.get_json(silent=True) or {}
    if data.get("clear"):
        cc.clear_blocks()
    elif data.get("kind") in ("asset", "sector", "symbol") and data.get("value"):
        cc.set_block(data["kind"], str(data["value"]), blocked=False)
    else:
        return jsonify({"status": "error", "message": "Specificare clear oppure kind e value"}), 400
    log_message("🎛️ [Comando] Blocchi sugli acquisti aggiornati dalla dashboard.")
    return jsonify({"status": "success", "blocks": cc.snapshot_state()["blocks"]})

def _chat_context():
    """Stato reale del sistema per l'assistente: conto, posizioni (con Guardian), VIX, sciame, bocciature e log."""
    radar = core.radar_snapshot()
    acc = cached("account_pnl", account_with_pnl)
    macro = (radar.get("channels") or {}).get("macro") or {}
    with state_lock:
        logs_all = list(bot_state["logs"])
        logs = logs_all[-60:]
        cio = dict(bot_state["cio"])
    try:
        rejected = core.pitch_audit().rejected(limit=15)["rows"]
    except Exception:
        rejected = []
    try:
        diagnosis = core.pipeline_diagnosis()
    except Exception as e:
        log_message(f"💬 [Chat] Diagnosi della pipeline non disponibile: {type(e).__name__}: {e}")
        diagnosis = None
    return {"account": acc, "positions": positions_with_allocation(), "radar": radar, "macro": macro,
            "diagnosis": diagnosis,
            "vix": macro.get("vix"),
            # stessa formula del Drawdown Controller; dalla cache fino a 5 minuti per non rallentare la chat
            "drawdown_blocked": core.current_drawdown(max_age_sec=300)[1],
            "config": core.get_config(), "market_open": core.is_us_market_open(),
            "bot_active": bot_state["active"], "bot_status": bot_state["status"], "last_scan": bot_state["last_scan"],
            "cio": cio, "logs": logs, "logs_all": logs_all, "rejected": rejected}

@app.route("/api/chat", methods=["GET"])
@require_login
def api_chat_history():
    return jsonify({"messages": cc.chat_history(request.args.get("persona") or None),
                    "personas": {k: v["name"] for k, v in cc.PERSONAS.items()},
                    "pending": {k: cc.pending_proposal(k) for k in cc.PERSONAS}})

@app.route("/api/chat", methods=["POST"])
@require_token
def api_chat():
    """Stanza dei Dipendenti AI: assistente conversazionale (Groq) sui dati live; le azioni richiedono conferma."""
    started = time.monotonic()   # il budget della risposta parte da qui (contesto + Groq)
    data = request.get_json(silent=True) or {}
    message = str(data.get("message") or "").strip()
    if not message:
        return jsonify({"status": "error", "message": "Messaggio vuoto"}), 400
    try:
        ctx = _chat_context()
    except Exception as e:
        log_message(f"💬 [Chat] Contesto non disponibile: {e}")
        ctx = {"account": {}, "positions": [], "radar": {}, "vix": None, "drawdown_blocked": False}
    try:
        reply = cc.chat(data.get("persona", "coo"), message, ctx, set_bot_active, started=started)
    except Exception as e:    # mai una richiesta pendente: risposta sintetica dai dati reali
        log_message(f"💬 [Chat] Errore assistente ({type(e).__name__}: {e}): risposta locale")
        reply = cc.fallback_reply(data.get("persona", "coo"), ctx)
    log_message(f"💬 [{cc.PERSONAS[reply['persona']]['short']}] {reply['verdict']}: {core.summarize_reason(reply['text'], 200)}")
    if reply.get("change"):
        core.agent_say(cc.PERSONAS[reply["persona"]]["short"], f"Ordine applicato: {reply['text']}", "alert")
        with _cache_lock:
            _cache.clear()
    return jsonify({"status": "success", "reply": reply})

@app.route("/api/liquidate", methods=["POST"])
@require_token
def api_liquidate():
    if not alpaca_client:
        return jsonify({"status": "error", "message": "Credenziali Alpaca non configurate."}), 503

    # PANIC: il bot va in pausa, altrimenti al ciclo successivo riaprirebbe posizioni
    bot_state["active"] = False
    if not scan_lock.locked():
        bot_state["status"] = "In pausa (PANIC)"
    log_message("🚨 PANIC - CHIUDI TUTTO dalla dashboard: bot in pausa, annullo gli ordini e chiudo tutte le posizioni.")
    core.agent_say("Execution Desk", "🚨 PANIC: bot in pausa, chiusura di tutte le posizioni", "veto")
    # Stesso lock del CIO e del Guardian: il bot è già in pausa, si attende la fine di un'eventuale vendita in corso
    if not scan_lock.acquire(timeout=MANUAL_SELL_LOCK_TIMEOUT):
        return jsonify({"status": "warning", "message": "Bot in pausa, ma un ciclo del CIO/Guardian è ancora in corso: "
                                                        "ripeti PANIC tra qualche secondo per chiudere le posizioni."}), 409
    try:
        positions = fetch_open_positions()
        if positions is None:
            return jsonify({"status": "error", "message": "Posizioni non leggibili da Alpaca: riprova. Bot in pausa."}), 503
        if not positions:
            return jsonify({"status": "warning", "message": "Nessuna posizione aperta da liquidare. Bot in pausa."})

        # Annulla gli ordini aperti: altrimenti le quote sono bloccate e la vendita fallisce
        try:
            alpaca_client.cancel_orders()
        except Exception as e:
            log_message(f"Errore annullamento ordini aperti: {e}")

        count = 0
        for pos in positions:
            sym = pos["symbol"]
            qty = pos["qty"]
            try:
                order = core.close_position(sym)
            except Exception as e:
                log_message(f"Errore vendita manuale {sym}: {e}")
                continue
            count += 1
            log_message(f"🚨 LIQUIDAZIONE MANUALE: Vendita {qty} x {sym}")
            try:
                record_sell(pos, "PANIC SELL", order, reason="🚨 PANIC - CHIUDI TUTTO (dashboard)", source="manual",
                            action="PANIC")
            except Exception as e:
                log_message(f"[!] Vendita {sym} inviata ma registro non aggiornato: {type(e).__name__}: {e}")
    finally:
        scan_lock.release()

    with _cache_lock:
        _cache.clear()
    return jsonify({"status": "success", "message": f"PANIC: {count}/{len(positions)} posizioni in chiusura, bot in pausa "
                                                   "(premi Riprendi per riattivarlo)."})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")))
