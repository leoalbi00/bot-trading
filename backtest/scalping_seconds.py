"""Scalping al secondo su Bitcoin (candele Binance da 1 secondo, 30 giorni): quanto si muove, limite teorico,
e le strategie classiche di lettura del grafico/flusso, al rialzo e al ribasso, con costi realistici.
Sviluppo: primi 15 giorni (scelta dei parametri); verifica: ultimi 15 (mai usati per scegliere).
Dati: https://data.binance.vision/data/spot/daily/klines/BTCUSDT/1s/BTCUSDT-1s-AAAA-MM-GG.zip (pubblici, gratuiti).

Risultati 30/10-28/11/2026: movimento medio in 1 secondo 0,0031% (in 1 minuto 0,047%); secondi oltre lo 0,5%: 2 in 30
giorni. La strategia migliore (breakout dei massimi/minimi degli ultimi 30 secondi, al rialzo e al ribasso) indovina il
51-55% e guadagna in media lo 0,003-0,006% LORDO per operazione: sui 15 giorni di verifica +14%/+413% senza costi, ma
da -38% a -99% già con lo 0,01% di costo per lato, -100% con le commissioni crypto di Alpaca (0,25% per lato).

Uso: python -I backtest/scalping_seconds.py <cartella zip>"""
import glob, sys
import numpy as np
import pandas as pd

files = sorted(glob.glob(f"{sys.argv[1]}/BTCUSDT-1s-*.zip"))
cols = ["t", "o", "h", "l", "c", "v", "ct", "qv", "n", "tb", "tbq", "x"]
df = pd.concat([pd.read_csv(f, header=None, names=cols, usecols=range(11)) for f in files], ignore_index=True)
unit = "us" if df.t.iloc[0] > 1e14 else "ms"
df.index = pd.to_datetime(df.t, unit=unit)
df = df[~df.index.duplicated()].asfreq("1s")
df[["c"]] = df[["c"]].ffill()
for k in ("o", "h", "l"):
    df[k] = df[k].fillna(df.c)
df[["v", "tb"]] = df[["v", "tb"]].fillna(0)
C, H, L, V, TB = (df[k].values for k in ("c", "h", "l", "v", "tb"))
r1 = np.diff(C) / C[:-1]
days = (df.index[-1] - df.index[0]).days + 1
print(f"BTC/USDT {df.index[0].date()} → {df.index[-1].date()}, {len(df):,} secondi")
print(f"movimento medio in 1 secondo: {np.abs(r1).mean() * 100:.4f}%  | in 10 secondi: "
      f"{np.abs(C[10:] / C[:-10] - 1).mean() * 100:.4f}%  | in 1 minuto: {np.abs(C[60:] / C[:-60] - 1).mean() * 100:.3f}%")
for thr in (0.1, 0.5, 1.0):
    print(f"secondi con un movimento oltre {thr}%: {(np.abs(r1) > thr / 100).sum()}   "
          f"minuti oltre {thr}%: {(np.abs(C[60::60] / C[:-60:60] - 1) > thr / 100).sum()}")
print(f"movimento più grande in 1 secondo: {np.abs(r1).max() * 100:.2f}%, in 1 minuto: {np.abs(C[60:] / C[:-60] - 1).max() * 100:.2f}%")
daily_perfect = pd.Series(np.log1p(np.abs(r1)), index=df.index[1:]).resample("1D").sum()
print(f"INDOVINANDO OGNI SECONDO, senza costi né leva: giornata media {np.expm1(daily_perfect).mean() * 100:+.0f}%  "
      f"(ma basta un costo dello 0,01% per operazione per azzerarla: {np.expm1(daily_perfect - 86400 * 0.0001).mean() * 100:+.0f}%)")

# ------------------------------------------------------------ strategie: segnale al secondo t, uscita dopo H secondi
def rolling_max(x, n):
    return pd.Series(x).shift(1).rolling(n).max().values
def rolling_min(x, n):
    return pd.Series(x).shift(1).rolling(n).min().values
def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().values

vol_avg = pd.Series(V).rolling(3600).mean().values
sig1 = pd.Series(r1).rolling(3600).std().values
sig1 = np.concatenate([[np.nan], sig1])
r1f = np.concatenate([[0.0], r1])
flow10 = pd.Series(TB).rolling(10).sum().values / np.maximum(pd.Series(V).rolling(10).sum().values, 1e-12)
vol10 = pd.Series(V).rolling(10).sum().values
mean300 = pd.Series(C).rolling(300).mean().values
std300 = pd.Series(C).rolling(300).std().values

signals = {}
for n in (30, 60, 300):
    hi, lo = rolling_max(H, n), rolling_min(L, n)
    signals[f"breakout dei massimi/minimi degli ultimi {n}s"] = np.where(C > hi, 1, np.where(C < lo, -1, 0))
e_f, e_s = ema(C, 10), ema(C, 60)
cross = np.sign(e_f - e_s)
signals["incrocio medie mobili 10s/60s"] = np.where(np.concatenate([[0], np.diff(cross)]) != 0, cross, 0)
thrust = (np.abs(r1f) > 4 * sig1) & (V > 5 * vol_avg)
signals["strappo con volume: segue il movimento"] = np.where(thrust, np.sign(r1f), 0)
signals["strappo con volume: va contro il movimento"] = np.where(thrust, -np.sign(r1f), 0)
heavy = vol10 > 3 * 10 * vol_avg
signals["flusso ordini: aggressori in acquisto/vendita"] = np.where(heavy & (flow10 > 0.7), 1, np.where(heavy & (flow10 < 0.3), -1, 0))
z = (C - mean300) / std300
signals["ritorno alla media (oltre 3 deviazioni)"] = np.where(z > 3, -1, np.where(z < -3, 1, 0))

split = len(C) // 2
COSTS = {"nessun costo": 0.0, "0,01% per lato (futures/maker)": 0.0001, "0,10% per lato (Binance spot)": 0.001,
         "0,25% per lato (Alpaca crypto)": 0.0025}

def trades(sig, H, lo_i, hi_i):
    """Operazioni senza sovrapposizione: entrata al segnale, uscita dopo H secondi. Rendimento lordo per operazione."""
    out, t = [], lo_i
    idx = np.flatnonzero(sig[lo_i:hi_i - H]) + lo_i
    nxt = lo_i
    for t in idx:
        if t < nxt:
            continue
        out.append(sig[t] * (C[t + H] / C[t] - 1))
        nxt = t + H
    return np.array(out)

rows = []
for name, sig in signals.items():
    sig = np.nan_to_num(sig).astype(int)
    for Hs in (10, 30, 60, 300):
        dev = trades(sig, Hs, 3600, split)
        if len(dev) < 30:
            continue
        rows.append((dev.mean(), name, Hs, len(dev)))
rows.sort(reverse=True)
print("\nSviluppo (primi 15 giorni), rendimento LORDO medio per operazione, le 6 migliori combinazioni:")
for m, name, Hs, n in rows[:6]:
    print(f"  {name:48} uscita dopo {Hs:3}s: {m * 100:+.4f}% per operazione, {n} operazioni")
print("\nVerifica (ultimi 15 giorni) delle 3 migliori, al netto dei costi:")
for m, name, Hs, n in rows[:3]:
    ver = trades(np.nan_to_num(signals[name]).astype(int), Hs, split, len(C))
    line = f"  {name} / {Hs}s: {len(ver)} operazioni, lordo {ver.mean() * 100:+.4f}% per operazione, indovina {(ver > 0).mean() * 100:.0f}%"
    for label, cst in COSTS.items():
        tot = np.prod(1 + ver - 2 * cst) - 1
        line += f"\n      {label:32} risultato sui 15 giorni: {tot * 100:+.1f}%"
    print(line)
