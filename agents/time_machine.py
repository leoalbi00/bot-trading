"""Time Machine del bot: rigioca il resto della seduta migliaia di volte con le candele reali delle ultime 60 sedute.

Metodo della skill trader-timemachine (day-trader-skill di Jake Schincariol, licenza MIT, .claude/skills/trader-timemachine),
riscritto con numpy sui dati che il bot ha già (barre Alpaca da 1 minuto o Yahoo da 5 minuti):
1. pool: solo sedute COMPLETE (78 candele da 5 minuti, 09:30-16:00) precedenti al giorno della decisione; ogni candela
   diventa quattro rapporti (apertura, massimo, minimo, chiusura) sulla chiusura della candela prima;
2. una replica: si parte dal prezzo d'ingresso e per ogni candela rimasta si pesca una candela passata della stessa ora
   (più o meno 2 candele) da una seduta a caso, scalata al prezzo corrente; stop controllato prima del target;
3. 10.000 repliche, seme 19: stessi dati, stessi numeri.
È una simulazione costruita sulle ultime sedute, non una previsione.

Uso nel bot: agents/turbo.py valuta ogni opzione in vendita contro le chiusure simulate (valore atteso / prezzo lettera).
"""
from typing import Dict, Optional

import numpy as np
import pandas as pd

SESSION_BARS = 78
POOL_SESSIONS = 60
MIN_SESSIONS = 20
WINDOW = 2
REPLAYS = 10_000
SEED = 19
ET = "America/New_York"


def five_minute_sessions(bars: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    """Matrici giorno x candela da 5 minuti (0 = 09:30) di apertura, massimo, minimo e chiusura, più le sedute complete.

    bars: colonne open, high, low, close; barre da 1 o 5 minuti con fuso orario o già in ora di New York.
    """
    df = bars[["open", "high", "low", "close"]].copy()
    idx = pd.DatetimeIndex(df.index)
    if idx.tz is not None:
        idx = idx.tz_convert(ET).tz_localize(None)
    minute = np.asarray((idx.hour - 9) * 60 + idx.minute - 30)
    keep = (minute >= 0) & (minute < SESSION_BARS * 5)
    df = df[keep].assign(day=idx[keep].normalize(), slot=minute[keep] // 5)
    agg = df.groupby(["day", "slot"]).agg(o=("open", "first"), h=("high", "max"), l=("low", "min"), c=("close", "last"))
    out = {k: agg[k].unstack("slot").reindex(columns=range(SESSION_BARS)) for k in ("o", "h", "l", "c")}
    out["full"] = out["c"].notna().all(axis=1)
    return out


def build_pool(sess: Dict[str, pd.DataFrame], before, sessions: int = POOL_SESSIONS,
               mask: Optional[pd.Series] = None) -> np.ndarray:
    """Rapporti (o, h, l, c) / chiusura della candela precedente delle ultime `sessions` sedute complete prima di `before`.

    Forma (sedute, 78, 4); la candela 0 non ha una candela precedente nella stessa seduta (NaN). `mask` (bool per giorno)
    tiene solo le sedute in cui era successo lo stesso setup: la "storia" della skill.
    """
    days = sess["c"].index
    ok = sess["full"] & (days < pd.Timestamp(before))
    if mask is not None:
        ok &= mask.reindex(days).fillna(False).astype(bool)
    chosen = days[ok.values][-sessions:]
    if len(chosen) == 0:
        return np.empty((0, SESSION_BARS, 4))
    c = sess["c"].loc[chosen].values
    prev = np.concatenate([np.full((len(chosen), 1), np.nan), c[:, :-1]], axis=1)
    return np.stack([sess[k].loc[chosen].values / prev for k in ("o", "h", "l", "c")], axis=2)


def simulate(pool: np.ndarray, start: float, k: int, last: int = SESSION_BARS - 1, replays: int = REPLAYS,
             seed: int = SEED, window: int = WINDOW, stop: Optional[float] = None, target: Optional[float] = None,
             side: int = 1) -> Dict[str, object]:
    """Repliche delle candele k+1..last partendo da `start`. Con stop e target conta chi arriva prima (stop se entrambi)."""
    n = pool.shape[0]
    if n < MIN_SESSIONS:
        raise ValueError(f"solo {n} sedute complete nel pool: ne servono almeno {MIN_SESSIONS}")
    rng = np.random.default_rng(seed)
    price = np.full(replays, float(start))
    outcome = np.zeros(replays, dtype=np.int8)          # 0 aperta, 1 target, -1 stop
    for i in range(k + 1, last + 1):
        slots = np.clip(i + rng.integers(-window, window + 1, replays), 1, SESSION_BARS - 1)
        rows = rng.integers(0, n, replays)
        r = pool[rows, slots]
        r = np.where(np.isnan(r), 1.0, r)
        hi, lo = price * r[:, 1], price * r[:, 2]
        if stop is not None and target is not None:
            live = outcome == 0
            hit_stop = live & ((lo <= stop) if side > 0 else (hi >= stop))
            hit_target = live & ~hit_stop & ((hi >= target) if side > 0 else (lo <= target))
            outcome[hit_stop], outcome[hit_target] = -1, 1
        price = price * r[:, 3]
    res = {"closes": price, "replays": replays, "seed": seed, "sessions": n,
           "median_close": float(np.median(price)), "p5_close": float(np.percentile(price, 5)),
           "p95_close": float(np.percentile(price, 95))}
    if stop is not None and target is not None:
        res.update(p_target=float((outcome == 1).mean()), p_stop=float((outcome == -1).mean()),
                   p_neither=float((outcome == 0).mean()))
    return res


def option_value(closes: np.ndarray, strike: float, kind: str) -> Dict[str, float]:
    """Valore atteso a scadenza (per azione) e probabilità di finire in the money di un'opzione sulle chiusure simulate."""
    payoff = np.maximum(closes - strike, 0.0) if kind == "call" else np.maximum(strike - closes, 0.0)
    return {"ev": float(payoff.mean()), "p_itm": float((payoff > 0).mean())}
