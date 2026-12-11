"""Tre portafogli nello stesso conto, capitale sempre investito al 100% (scelta dell'utente, 12/2026).

- Sicuro (default 40%): indice S&P 500 (ETF IVV) sempre tenuto, mai venduto per il regime. Riceve anche tutta la
  liquidità che gli altri due non usano: la quota non investita dallo swing e, di notte, la quota del Rischiosissimo.
- Compravendita (default 40%): il bot swing (CIO + Guardian). Quando compra, se la liquidità non basta, il bot vende
  la parte necessaria di IVV e poi compra: il budget dello swing è la sua quota meno quanto ha già investito.
- Rischiosissimo (default 20%): day-trading su SPY con leva fino a 4x sulla quota (fino all'80% del conto in giornata)
  usando il margine intraday di Alpaca; tutto chiuso prima della chiusura, quindi di notte nessuna leva.

Stima 2019-2025 (indice + day-trading 4x sul 20%, swing come l'indice): +23,3% l'anno contro +16,1% del solo indice,
calo massimo -33,5% contro -33,8%; 2022 -6,8% contro -18,2%. Il rischio dell'indice resta: -34% nel 2020.

Modulo senza I/O: il bot gli passa i numeri del conto e invia gli ordini.
"""
from typing import Any, Dict, Optional

SAFE_SYMBOL = "IVV"
SAFE_ORDER_PREFIX = "sf-"
CASH_BUFFER_PCT = 2.0          # liquidità sempre tenuta: commissioni, arrotondamenti, crypto di notte
REBALANCE_BAND_PCT = 2.0       # IVV si ribilancia solo se lo scarto supera il 2% del conto (niente operazioni inutili)
MIN_ORDER_USD = 10.0
DEFAULT_SPLIT = {"safe_pct": 40.0, "swing_pct": 40.0, "daytrade_pct": 20.0}


def validate_split(safe_pct: float, swing_pct: float, daytrade_pct: float) -> None:
    total = safe_pct + swing_pct + daytrade_pct
    if total > 100.0 + 1e-9:
        raise ValueError(f"le quote dei tre portafogli sommano a {total:.0f}%: massimo 100%")


def enabled(cfg: Dict[str, Any]) -> bool:
    """Tre portafogli attivi: quota Sicuro > 0 e vecchio core SPY spento (usano entrambi l'indice)."""
    return float(cfg.get("safe_pct") or 0) > 0 and float(cfg.get("core_spy_pct") or 0) <= 0


def safe_target(equity: float, swing_exposure: float, other_overnight: float = 0.0) -> float:
    """Controvalore obiettivo di IVV: tutto il conto meno lo swing, le altre posizioni overnight e la riserva."""
    if equity <= 0:
        return 0.0
    return max(0.0, equity * (1 - CASH_BUFFER_PCT / 100) - swing_exposure - other_overnight)


def rebalance_order(safe_value: float, target: float, equity: float, cash: float) -> Optional[Dict[str, Any]]:
    """Ordine su IVV {"side", "amount", "reason"} oppure None se lo scarto è nella banda.

    Gli acquisti non superano la liquidità vera meno la riserva: IVV non si compra mai a margine.
    """
    gap = target - safe_value
    if equity <= 0 or abs(gap) < max(equity * REBALANCE_BAND_PCT / 100, MIN_ORDER_USD):
        return None
    if gap > 0:
        amount = min(gap, cash - equity * CASH_BUFFER_PCT / 100)
        if amount < MIN_ORDER_USD:
            return None
        return {"side": "BUY", "amount": round(amount, 2),
                "reason": f"liquidità non usata investita nell'indice: obiettivo ${target:,.0f}, attuale ${safe_value:,.0f}"}
    amount = min(-gap, safe_value)
    return {"side": "SELL", "amount": round(amount, 2),
            "reason": f"indice sopra l'obiettivo: obiettivo ${target:,.0f}, attuale ${safe_value:,.0f}"}


def funding_need(amount: float, cash: float, equity: float) -> float:
    """Quanto IVV vendere prima di un acquisto dello swing: la parte che la liquidità (meno la riserva) non copre."""
    need = amount - (cash - equity * CASH_BUFFER_PCT / 100)
    return round(max(0.0, need), 2)


def swing_account(account: Dict[str, Any], equity: float, swing_pct: float, swing_exposure: float, cash: float,
                  safe_value: float, market_open: bool) -> Dict[str, Any]:
    """Conto visto dallo swing: capitale = sua quota; fondi = quota meno investito, coperti da liquidità + IVV vendibile.

    A borsa chiusa IVV non si vende: i fondi (crypto di notte) sono solo la liquidità vera.
    """
    out = dict(account)
    quota = max(0.0, equity * swing_pct / 100)
    sellable = safe_value if market_open else 0.0
    funds = max(0.0, min(quota - swing_exposure, max(0.0, cash) + sellable))
    out["portfolio"] = quota
    for key in ("buying_power", "non_marginable_buying_power", "cash"):
        out[key] = funds
    if "last_equity" in out:
        out["last_equity"] = float(out.get("last_equity") or 0) * swing_pct / 100
    return out
