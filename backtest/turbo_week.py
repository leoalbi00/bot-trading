"""Backtest della modalità Turbo (agents/turbo.py) con e senza il Time Machine (agents/time_machine.py).

Ogni giorno alle 15:30: direzione della prima mezz'ora (Gao, Han, Li, Zhou 2018), opzione SPY in scadenza oggi, vendita
alla chiusura (valore intrinseco). I prezzi delle opzioni sono stimati con Black-Scholes, volatilità implicita = VIX
del giorno prima, spread 3% per lato: il Time Machine li confronta con le chiusure simulate dalle ultime 60 sedute.
Sviluppo 2019-2022, verifica 2023-2025. Dati: barre da 1 minuto di SPY (vedi backtest/noise_area.py) e VIX giornaliero.

Risultati (11/2026), media = valore all'uscita / prezzo pagato, sviluppo | verifica:
- Turbo attuale, 0,3% fuori dal denaro ogni giorno:           x0,34 | x0,74, settimane a 1.200 $: 0,3% (1 su 342);
- Time Machine, strike con il miglior valore:                  x0,57 | x0,44;
- Time Machine, puntata solo se il valore atteso >= prezzo:    x0,80 | x0,00;
- con la storia del setup (stessa direzione della mattina):    x0,21 | x0,06.
Puntata "audace" mirata all'obiettivo (strike con la massima probabilità simulata di arrivare a 1.200 $ in un colpo,
contratti interi da 60 $): 1 settimana su 209 in sviluppo, 0 su 133 in verifica, come la Turbo attuale.
Nessuna variante migliora in entrambi i periodi: il bot usa il Time Machine solo per mostrare le probabilità oneste.

Uso: python backtest/turbo_week.py spy_intra_data.csv vix.csv
"""
import math
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agents import time_machine as tm
from agents import turbo as trb
from backtest import noise_area as na

SPREAD = 0.03
ENTRY_SLOT, LAST_SLOT, SIGNAL_SLOT = 71, 77, 5      # ingresso alle 15:30, chiusura alle 16:00, segnale alle 10:00
T_ENTRY = 30 / 390 / 252
REPLAYS = 4000


def bs(S, K, T, sig, call):
    if T <= 0 or sig <= 0:
        return max(S - K, 0.0) if call else max(K - S, 0.0)
    d1 = (math.log(S / K) + 0.5 * sig ** 2 * T) / (sig * math.sqrt(T))
    d2 = d1 - sig * math.sqrt(T)
    N = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    return S * N(d1) - K * N(d2) if call else K * N(-d2) - S * N(-d1)


def day_candidates(S0, side, sig):
    """Strike interi da al denaro a 2% fuori, con prezzo lettera stimato (Black-Scholes + spread)."""
    call = side > 0
    if call:
        strikes = range(math.ceil(S0), math.floor(S0 * (1 + trb.MAX_OTM_PCT / 100)) + 1)
    else:
        strikes = range(math.floor(S0), math.ceil(S0 * (1 - trb.MAX_OTM_PCT / 100)) - 1, -1)
    out = []
    for K in strikes:
        ask = max(0.01, round(bs(S0, K, T_ENTRY, sig, call) * (1 + SPREAD), 2))
        out.append((float(K), ask))
    return out


def run(sess, vix_prev, variant):
    c = sess["c"]
    days = c.index
    first_move = np.sign(c[SIGNAL_SLOT] / c[LAST_SLOT].shift(1) - 1)
    results = {}
    for d in days:
        if not sess["full"].loc[d] or np.isnan(vix_prev.get(d, np.nan)):
            continue
        side = int(first_move.loc[d]) if np.isfinite(first_move.loc[d]) else 0
        if side == 0:
            continue
        S0, ST = c.loc[d, ENTRY_SLOT], c.loc[d, LAST_SLOT]
        kind = "call" if side > 0 else "put"
        cands = day_candidates(S0, side, vix_prev[d] / 100)
        if variant == "base":
            target = S0 * (1 + side * trb.OTM_PCT / 100)
            K, ask = next(((k, a) for k, a in cands if (k >= target if side > 0 else k <= target)), cands[-1])
        else:
            mask = (first_move == side) if variant.startswith("cond") else None
            pool = tm.build_pool(sess, d, mask=mask)
            if pool.shape[0] < tm.MIN_SESSIONS:
                continue
            sim = tm.simulate(pool, S0, ENTRY_SLOT, LAST_SLOT, replays=REPLAYS)
            scored = [(tm.option_value(sim["closes"], k, kind)["ev"] / a, k, a) for k, a in cands]
            ratio, K, ask = max(scored)
            threshold = {"tm": None, "tm_ev1": 1.0, "cond_ev1": 1.0, "cond_ev12": 1.2}[variant]
            if threshold is not None and ratio < threshold:
                continue
        payoff = max(ST - K, 0.0) if side > 0 else max(K - ST, 0.0)
        results[d] = payoff / ask
    return pd.Series(results)


def weekly(mult_by_day, all_days, budget=trb.DEFAULT_WEEKLY_USD, target=trb.DEFAULT_TARGET_USD):
    """Settimane reali: tutta la cassa della settimana su ogni puntata, stop all'obiettivo, ripartenza dal budget il lunedì."""
    weeks = pd.Series(all_days, index=all_days).groupby(lambda d: d - pd.Timedelta(days=d.weekday()))
    finals = []
    for _, wdays in weeks:
        cash = budget
        for d in wdays:
            if cash >= target or d not in mult_by_day.index:
                continue
            cash *= mult_by_day[d]
        finals.append(cash)
    finals = np.array(finals)
    return (finals >= target).mean(), finals.mean(), len(finals)


def main():
    sess = tm.five_minute_sessions(na.load_minutes(sys.argv[1]))
    vix = pd.read_csv(sys.argv[2], index_col=0, parse_dates=True).iloc[:, 0]
    vix.index = pd.DatetimeIndex(vix.index).tz_localize(None).normalize()
    vix_prev = vix.shift(1).reindex(sess["c"].index).ffill()
    days = sess["c"].index[sess["full"].values]
    labels = {"base": "Turbo attuale (0,3% fuori dal denaro, ogni giorno)",
              "tm": "Time Machine: strike con il miglior valore",
              "tm_ev1": "Time Machine: punta solo se vale il prezzo",
              "cond_ev1": "Time Machine + storia del setup, solo se vale",
              "cond_ev12": "Time Machine + storia, solo se vale +20%"}
    for variant, label in labels.items():
        m = run(sess, vix_prev, variant)
        dev, ver = m[m.index < "2023-01-01"], m[m.index >= "2023-01-01"]
        hit, avg_end, n_weeks = weekly(m, days)
        print(f"{label:48} | sviluppo {len(dev):4} puntate, media x{dev.mean():.2f} | verifica {len(ver):4} puntate, "
              f"media x{ver.mean():.2f} | +1000%: {(m >= 11).sum():2} | settimane a 1.200 $: {hit * 100:.1f}% "
              f"su {n_weeks}, cassa media a fine settimana {avg_end:.0f} $ su 60")


if __name__ == "__main__":
    main()
