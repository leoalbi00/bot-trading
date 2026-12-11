"""Logica del desk di trading usata da app.py (dashboard, CIO, Guardian, sciame) e command_center.py.

Contiene: conversione simboli Alpaca <-> yfinance, parsing robusto delle
decisioni IA, chiamate a Gemini, notizie e invio ordini con controlli di
sicurezza (ordini pendenti, mercato chiuso, ordini notional).
"""
import os
import re
import datetime as dt
from zoneinfo import ZoneInfo
import bisect
import copy
import json
import math
import secrets
import uuid
import threading
import time

import dotenv
import pandas as pd
from requests.adapters import HTTPAdapter
import ta
import yfinance as yf
from alpaca.trading.client import TradingClient
from alpaca.trading.enums import OrderSide, QueryOrderStatus, TimeInForce
from alpaca.trading.requests import GetOrdersRequest, MarketOrderRequest

dotenv.load_dotenv()

# Memoria: con molti thread glibc crea un'arena di allocazione per thread e il processo cresce senza
# restituire memoria al sistema. Si limitano le arene a 2 (prima che partano i thread) e, dopo ogni blocco
# dello sciame, release_memory() chiama malloc_trim. Solo Linux/glibc: altrove non fa nulla.
try:
    import ctypes as _ctypes
    _libc = _ctypes.CDLL("libc.so.6")
    _libc.mallopt(-8, 2)   # M_ARENA_MAX = 2
except Exception:
    _libc = None

ALPACA_KEY = os.getenv("ALPACA_API_KEY")
ALPACA_SECRET = os.getenv("ALPACA_SECRET_KEY")
GEMINI_KEY = os.getenv("GEMINI_API_KEY")

GROQ_KEY = os.getenv("GROQ_API_KEY")

# Modelli Gemini supportati, in ordine di preferenza (sovrascrivibili da .env)
# I modelli in 404 vengono esclusi automaticamente alla prima risposta negativa
GEMINI_MODELS = [m.strip() for m in os.getenv(
    "GEMINI_MODELS",
    "gemini-3.8-flash,gemini-3.7-flash,gemini-3.5-flash,gemini-2.5-flash,gemini-2.0-flash,gemini-1.5-flash",
).split(",") if m.strip()]
GEMINI_TIMEOUT_MS = 45000
# Modelli Groq in ordine di preferenza; quelli in 404 vengono esclusi automaticamente.
# GROQ_MODEL (singolo) resta supportato e viene provato per primo.
GROQ_MODELS = [m.strip() for m in (os.getenv("GROQ_MODEL", "") + "," + os.getenv(
    "GROQ_MODELS",
    "openai/gpt-oss-120b,qwen/qwen3.8-27b,openai/gpt-oss-20b,llama-3.3-70b-versatile",
)).split(",") if m.strip()]
GROQ_MODELS = list(dict.fromkeys(GROQ_MODELS))  # rimuove duplicati mantenendo l'ordine

# Contesto per i modelli di chat: senza, alcuni rifiutano le richieste di tipo finanziario
AI_SYSTEM_PROMPT = (
    "Sei il modulo decisionale di un bot di trading algoritmico che opera su un conto paper (simulato) Alpaca. "
    "Le tue risposte vengono lette da un programma: rispondi sempre nel formato richiesto, iniziando con "
    "'DECISIONE: BUY', 'DECISIONE: SELL' o 'DECISIONE: HOLD' (solo le opzioni ammesse dal prompt), "
    "poi 'SCORE: <0-100>' e 'MOTIVO: <breve spiegazione tecnica>'."
)

# Fuso orario per log, orari e calcolo del giorno (Render usa UTC)
TIMEZONE = ZoneInfo(os.getenv("BOT_TIMEZONE", "Europe/Rome"))


def now_local():
    """Data e ora correnti nel fuso orario del bot (default Europe/Rome)."""
    return dt.datetime.now(TIMEZONE)


MIN_ORDER_USD = 10.0
ORDER_TAG_PREFIX = "brd-"  # prefisso del client_order_id degli acquisti del bot
_ORDER_STOP_RE = re.compile(r"^brd-s(\d+)-(?:a(\d+)-)?(?:c(\d+)-)?")
HTTP_TIMEOUT = 10
# alpaca-py non imposta timeout HTTP: una richiesta appesa terrebbe scan_lock occupato e bloccherebbe ogni acquisto
ALPACA_TIMEOUT_S = 5

# Desk multi-agente: soglie dello Score di Forza (0-100)
SCORE_BUY = 75                 # > 75: candidato BUY
STRONG_BUY_SCORE = 85          # >= 85: STRONG BUY, allocazione maggiorata (25-30%)
SCORE_SELL = 45                # < 45: candidato SELL / debolezza
# Il limite di drawdown giornaliero (5%) viene dall'Agente #3: un'unica fonte

# ---------------------------------------------------------------------------
# Configurazione dinamica (config.json)
# ---------------------------------------------------------------------------
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# config.json (nel repository): default permanenti, senza segreti, letti a ogni avvio -> sopravvivono ai deploy.
REPO_CONFIG_PATH = os.getenv("BOT_REPO_CONFIG_PATH", os.path.join(_BASE_DIR, "config.json"))
# config.local.json (escluso da git): segreti generati e modifiche fatte dalla dashboard.
CONFIG_PATH = os.getenv("BOT_CONFIG_PATH", os.path.join(_BASE_DIR, "config.local.json"))
# Nomi brevi accettati nei file di configurazione
CONFIG_KEY_ALIASES = {
    "auto_execute": "auto_execute_trades",
    "anti_sleep": "keep_alive_enabled",
    "buy_allocation_pct": "base_allocation_pct",
}

# Valore segnaposto: se presente viene sostituito da un token casuale
PLACEHOLDER_TOKEN = "default-secret-token"
# Segreti salvati in config.json, mai esposti né modificabili dalla dashboard.
# Se la variabile d'ambiente corrispondente è impostata, ha la precedenza.
SECRET_FIELDS = {
    "bot_api_token": "BOT_API_TOKEN",
    "dashboard_password": "DASHBOARD_PASSWORD",
    "flask_secret_key": "FLASK_SECRET_KEY",
}
AI_PROVIDERS = ("gemini", "groq", "hybrid", "quant")
# Valori di versioni precedenti, convertiti automaticamente
LEGACY_PROVIDERS = {"claude": "gemini"}
_TICKER_RE = re.compile(r"^[A-Z0-9.\-]{1,15}$")

DEFAULT_CONFIG = {
    "watchlist": [
        "BTC-USD", "ETH-USD", "SOL-USD", "AVAX-USD",
        "NVDA", "AAPL", "MSFT", "TSLA", "AMD", "GOOGL", "AMZN", "META", "PLTR", "COIN", "SMCI",
    ],
    "base_allocation_pct": 5.0,    # minimo della banda più bassa (compatibilità)
    "max_allocation_pct": 15.0,   # taglia massima di una posizione (vedi Portfolio Allocator)
    "max_exposure_pct": 95.0,     # tetto dell'esposizione: quella del momento la calcola il Portfolio Allocator
    "stop_loss_pct": -5.0,
    "scan_interval_min": 15,
    "auto_execute_trades": True,
    "ai_provider": "groq",
    "keep_alive_enabled": True,
    "core_spy_pct": 0.0,          # quota del capitale su SPY (core + satellite, agents/core_allocation.py); 0 = disattivato
    # Capitale tattico: quota per il day-trading su SPY (agents/day_trader.py) e per gli acquisti nel panico su VOO
    # (agents/panic_buyer.py); lo swing usa il resto. 0 = disattivato. Non si combina con il core SPY.
    # Tre portafogli (agents/sleeves.py), capitale sempre investito: Sicuro = indice IVV (riceve anche la liquidità non
    # usata), Compravendita = swing, Rischiosissimo = day-trading su SPY con leva intraday. safe_pct = 0: vecchia logica.
    "safe_pct": 40.0,
    "swing_pct": 40.0,
    "daytrade_pct": 20.0,         # quota del Rischiosissimo; esposizione in giornata = quota x leva (massimo 80% del conto)
    "daytrade_leverage": 4.0,
    "daytrade_short": True,       # day-trading anche al ribasso (short di SPY): metà dei segnali dello studio
    "panic_buy": False,           # tranche di VOO con VIX >= 28: spente, il Sicuro è già sempre sull'indice
    # Modalità Turbo (agents/turbo.py): budget settimanale fisso in opzioni 0DTE su SPY, stop all'obiettivo. 0 = spenta
    "turbo_weekly_usd": 0.0,       # spenta finché la modalità non è completata e verificata (default previsto: 60 $)
    "turbo_target_usd": 1200.0,
    # Mercato USA chiuso: "preparazione" = acquisti solo crypto (24/7) e analisi delle azioni per l'apertura;
    # "crypto" = solo crypto. Alpaca non negozia azioni non USA; fuori orario le azioni USA accettano solo ordini limite.
    "closed_market_mode": "preparazione",
    "bot_api_token": PLACEHOLDER_TOKEN,
}


# Variabili d'ambiente (es. su Render) con PRIORITÀ ASSOLUTA su config.json.
# Una chiave impostata da ambiente non può essere modificata dalla dashboard.
ENV_OVERRIDES = {
    "auto_execute_trades": "BOT_AUTO_EXECUTE",
    "ai_provider": "BOT_AI_PROVIDER",
    "watchlist": "BOT_WATCHLIST",
    "base_allocation_pct": "BOT_BASE_ALLOCATION_PCT",
    "max_allocation_pct": "BOT_MAX_ALLOCATION_PCT",
    "max_exposure_pct": "BOT_MAX_EXPOSURE_PCT",
    "stop_loss_pct": "BOT_STOP_LOSS_PCT",
    "scan_interval_min": "BOT_SCAN_INTERVAL_MIN",
    "keep_alive_enabled": "BOT_KEEP_ALIVE",
    "core_spy_pct": "BOT_CORE_SPY_PCT",
    "safe_pct": "BOT_SAFE_PCT",
    "swing_pct": "BOT_SWING_PCT",
    "daytrade_pct": "BOT_DAYTRADE_PCT",
    "daytrade_leverage": "BOT_DAYTRADE_LEVERAGE",
    "daytrade_short": "BOT_DAYTRADE_SHORT",
    "panic_buy": "BOT_PANIC_BUY",
    "turbo_weekly_usd": "BOT_TURBO_WEEKLY_USD",
    "turbo_target_usd": "BOT_TURBO_TARGET_USD",
    "closed_market_mode": "BOT_CLOSED_MARKET_MODE",
}
CLOSED_MARKET_MODES = ("preparazione", "crypto")
_TRUE = ("1", "true", "yes", "on", "si", "sì")
_FALSE = ("0", "false", "no", "off")


def config_sources():
    """Descrizione delle fonti di configurazione in ordine di priorità crescente (per i log)."""
    return [
        "default del codice",
        f"{os.path.basename(REPO_CONFIG_PATH)} ({'presente' if os.path.exists(REPO_CONFIG_PATH) else 'assente'})",
        f"{os.path.basename(CONFIG_PATH)} ({'presente' if os.path.exists(CONFIG_PATH) else 'assente'})",
        f"variabili d'ambiente ({', '.join(ENV_OVERRIDES[k] for k in env_overrides()) or 'nessuna'})",
    ]


def _parse_env_value(key, raw):
    raw = raw.strip()
    if isinstance(DEFAULT_CONFIG[key], bool):
        if raw.lower() in _TRUE:
            return True
        if raw.lower() in _FALSE:
            return False
        raise ValueError(f"valore booleano non valido: {raw!r}")
    if isinstance(DEFAULT_CONFIG[key], list):
        return [t.strip() for t in raw.split(",") if t.strip()]
    return raw


_env_warned = set()


def env_overrides():
    """{chiave: valore validato} per le variabili d'ambiente presenti. Valori non validi vengono ignorati."""
    out = {}
    for key, env_name in ENV_OVERRIDES.items():
        raw = os.getenv(env_name)
        if raw is None or not raw.strip():
            continue
        try:
            out[key] = _validate_config({key: _parse_env_value(key, raw)}, DEFAULT_CONFIG)[key]
        except ValueError as e:
            if (env_name, raw) not in _env_warned:
                _env_warned.add((env_name, raw))
                print(f"[!] {env_name} ignorata: {e}", flush=True)
    return out

_config_lock = threading.Lock()
_config = None


def _validate_config(data, base):
    """Valida e normalizza i campi. Solleva ValueError con un messaggio leggibile."""
    cfg = dict(base)

    if "watchlist" in data:
        wl = data["watchlist"]
        if not isinstance(wl, list):
            raise ValueError("watchlist deve essere una lista di ticker")
        cleaned = []
        for t in wl:
            t = str(t).strip().upper()
            if not _TICKER_RE.match(t):
                raise ValueError(f"Ticker non valido: {t!r}")
            if t not in cleaned:
                cleaned.append(t)
        if not cleaned:
            raise ValueError("La watchlist non può essere vuota")
        if len(cleaned) > 30:
            raise ValueError("Massimo 30 ticker in watchlist")
        cfg["watchlist"] = cleaned

    def number(key, lo, hi, cast=float):
        if key in data:
            try:
                value = cast(data[key])
            except (TypeError, ValueError):
                raise ValueError(f"{key} deve essere un numero")
            if not lo <= value <= hi:
                raise ValueError(f"{key} deve essere tra {lo} e {hi}")
            cfg[key] = value

    number("base_allocation_pct", 0.5, 100.0)
    number("max_allocation_pct", 0.5, 100.0)
    if cfg.get("base_allocation_pct", 0) > cfg.get("max_allocation_pct", 100):
        raise ValueError("base_allocation_pct non può superare max_allocation_pct")
    number("max_exposure_pct", 10.0, 400.0)
    number("stop_loss_pct", -50.0, -0.5)
    number("scan_interval_min", 1, 1440, int)
    number("core_spy_pct", 0.0, 90.0)
    number("daytrade_pct", 0.0, 80.0)
    number("daytrade_leverage", 1.0, 4.0)
    number("safe_pct", 0.0, 100.0)
    number("swing_pct", 0.0, 100.0)
    if float(cfg.get("safe_pct") or 0) > 0:
        sleeves.validate_split(float(cfg.get("safe_pct") or 0), float(cfg.get("swing_pct") or 0),
                               float(cfg.get("daytrade_pct") or 0))
    number("turbo_weekly_usd", 0.0, 10_000.0)
    number("turbo_target_usd", 1.0, 1_000_000.0)

    for key in ("auto_execute_trades", "keep_alive_enabled", "daytrade_short", "panic_buy"):
        if key in data:
            if not isinstance(data[key], bool):
                raise ValueError(f"{key} deve essere true/false")
            cfg[key] = data[key]

    if "ai_provider" in data:
        provider = str(data["ai_provider"]).lower()
        provider = LEGACY_PROVIDERS.get(provider, provider)
        if provider not in AI_PROVIDERS:
            raise ValueError(f"ai_provider deve essere uno tra {', '.join(AI_PROVIDERS)}")
        cfg["ai_provider"] = provider

    if "closed_market_mode" in data:
        mode = str(data["closed_market_mode"]).strip().lower()
        if mode not in CLOSED_MARKET_MODES:
            raise ValueError(f"closed_market_mode deve essere uno tra {', '.join(CLOSED_MARKET_MODES)}")
        cfg["closed_market_mode"] = mode

    for key in SECRET_FIELDS:
        if data.get(key):
            cfg[key] = str(data[key])

    return cfg


def _save_config(cfg):
    """Salva in config.local.json i segreti e solo i valori diversi dai default del repository."""
    base = repo_defaults()
    data = {k: v for k, v in cfg.items() if k in SECRET_FIELDS or v != base.get(k)}
    os.makedirs(os.path.dirname(CONFIG_PATH) or ".", exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, CONFIG_PATH)  # scrittura atomica


def _read_config_file(path, label):
    """Legge un file di configurazione (dict). File mancante -> {}; file non valido -> {} con avviso."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        print(f"[!] {label} non valido ({e}): ignorato.", flush=True)
        return {}
    if not isinstance(data, dict):
        print(f"[!] {label} non contiene un oggetto JSON: ignorato.", flush=True)
        return {}
    return {CONFIG_KEY_ALIASES.get(k, k): v for k, v in data.items()}


def repo_defaults():
    """Default permanenti: codice + config.json del repository (i segreti nel repository vengono ignorati)."""
    repo = {k: v for k, v in _read_config_file(REPO_CONFIG_PATH, "config.json").items() if k not in SECRET_FIELDS}
    try:
        return _validate_config(repo, DEFAULT_CONFIG)
    except ValueError as e:
        print(f"[!] config.json non valido ({e}): uso i default del codice.", flush=True)
        return dict(DEFAULT_CONFIG)


def _load_config():
    """Configurazione salvata: default del repository + config.local.json (dashboard e segreti).

    Le variabili d'ambiente vengono applicate sopra a ogni lettura (vedi get_config).
    """
    base = repo_defaults()
    local = _read_config_file(CONFIG_PATH, os.path.basename(CONFIG_PATH))
    dirty = not os.path.exists(CONFIG_PATH)
    try:
        cfg = _validate_config(local, base)
    except ValueError as e:
        print(f"[!] {os.path.basename(CONFIG_PATH)} non valido ({e}): uso i default del repository.", flush=True)
        cfg = dict(base)
        dirty = True
    for key, env_name in SECRET_FIELDS.items():
        if not os.getenv(env_name) and cfg.get(key) in (None, "", PLACEHOLDER_TOKEN):
            cfg[key] = secrets.token_urlsafe(32 if key == "flask_secret_key" else 12 if key == "dashboard_password" else 24)
            dirty = True
            if key == "dashboard_password":
                print(f"[!] DASHBOARD_PASSWORD non impostata: generata password '{cfg[key]}' (salvata in {CONFIG_PATH}).", flush=True)
    if dirty:
        try:
            _save_config(cfg)
        except OSError as e:
            print(f"[!] Impossibile salvare {os.path.basename(CONFIG_PATH)}: {e}", flush=True)
    return cfg


def get_config():
    """Configurazione corrente: config.json (o default) + variabili d'ambiente con priorità assoluta."""
    global _config
    with _config_lock:
        if _config is None:
            _config = _load_config()
        cfg = json.loads(json.dumps(_config))
    cfg.update(env_overrides())
    return cfg


def update_config(changes):
    """Valida, applica e salva le modifiche. Restituisce la nuova configurazione.

    Le chiavi fissate da variabile d'ambiente non possono essere cambiate: la richiesta viene rifiutata.
    """
    global _config
    changes = {k: v for k, v in changes.items() if k not in SECRET_FIELDS}  # i segreti non si cambiano da UI
    locked = env_overrides()
    for key, value in changes.items():
        if key in locked and _validate_config({key: value}, DEFAULT_CONFIG)[key] != locked[key]:
            raise ValueError(f"{key} è fissato dalla variabile d'ambiente {ENV_OVERRIDES[key]}: modificala su Render")
    with _config_lock:
        if _config is None:
            _config = _load_config()
        new_cfg = _validate_config(changes, _config)
        _save_config(new_cfg)
        _config = new_cfg
    return get_config()


def public_config():
    """Configurazione senza segreti, per la dashboard, con l'elenco delle chiavi fissate da ambiente."""
    cfg = get_config()
    for key in SECRET_FIELDS:
        cfg.pop(key, None)
    cfg["env_locked"] = {key: ENV_OVERRIDES[key] for key in env_overrides()}
    return cfg


def get_api_token():
    """Token degli endpoint di controllo: variabile d'ambiente, altrimenti config.json."""
    return _secret("bot_api_token")


def get_dashboard_password():
    """Password della dashboard: DASHBOARD_PASSWORD, altrimenti generata in config.json."""
    return _secret("dashboard_password")


def get_secret_key():
    """Chiave per firmare i cookie di sessione Flask."""
    return _secret("flask_secret_key")


def _secret(key):
    return os.getenv(SECRET_FIELDS[key]) or get_config()[key]

class _TimeoutAdapter(HTTPAdapter):
    """Applica ALPACA_TIMEOUT_S alle richieste che non ne specificano uno."""
    def send(self, request, **kwargs):
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = ALPACA_TIMEOUT_S
        return super().send(request, **kwargs)


def with_http_timeout(client):
    """Timeout rigido e un solo retry breve (default alpaca-py: 3 x 3 s su 429/504) per un client alpaca-py.

    I costruttori dei client non espongono né timeout né retry: si impostano sulla sessione e sugli attributi.
    """
    session = getattr(client, "_session", None)
    if session is not None:
        session.mount("https://", _TimeoutAdapter())
        session.mount("http://", _TimeoutAdapter())
    client._retry, client._retry_wait = 1, 1
    return client


alpaca_client = (with_http_timeout(TradingClient(ALPACA_KEY, ALPACA_SECRET, paper=True))
                 if ALPACA_KEY and ALPACA_SECRET else None)

_gemini_client = None

_DECISION_RE = re.compile(r"DECISIONE\s*[:=\-]?\s*[*_`\"']*\s*(BUY|SELL|HOLD)\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Simboli
# ---------------------------------------------------------------------------
def is_crypto(symbol):
    """True per simboli crypto in qualsiasi formato (BTC-USD, BTC/USD, BTCUSD)."""
    s = symbol.upper()
    if "-" in s or "/" in s:
        return s.replace("/", "-").endswith("-USD")
    return s in {normalize_symbol(w) for w in get_config()["watchlist"] if "-" in w}


def normalize_symbol(symbol):
    """Chiave di confronto unica: BTC-USD, BTC/USD e BTCUSD -> BTCUSD."""
    return symbol.upper().replace("-", "").replace("/", "")


def to_alpaca_symbol(yf_symbol):
    """yfinance -> Alpaca: BTC-USD -> BTC/USD, NVDA -> NVDA."""
    return yf_symbol.upper().replace("-", "/")


def alpaca_order_symbol(yf_symbol):
    """Simbolo da usare negli ordini Alpaca (BTC-USD -> BTC/USD), da chiamare prima dell'invio."""
    return to_alpaca_symbol(yf_symbol)


# Alcuni simboli hanno un nome diverso su Yahoo Finance (solo per lo scarico dei dati)
YF_DATA_ALIASES = {"UNI-USD": "UNI7083-USD"}


def yf_data_symbol(yf_symbol):
    """Simbolo per Yahoo: alias noti, e classi di azioni con il trattino (BRK.B -> BRK-B)."""
    s = YF_DATA_ALIASES.get(yf_symbol.upper(), yf_symbol)
    return s.replace(".", "-") if "." in s and not s.startswith("^") else s


def to_yf_symbol(alpaca_symbol, crypto=None):
    """Alpaca -> yfinance: BTCUSD o BTC/USD -> BTC-USD, NVDA -> NVDA."""
    s = alpaca_symbol.upper()
    if "/" in s:
        return s.replace("/", "-")
    if crypto is None:
        crypto = is_crypto(s)
    if crypto and s.endswith("USD") and len(s) > 3:
        return f"{s[:-3]}-USD"
    return s


# ---------------------------------------------------------------------------
# IA
# ---------------------------------------------------------------------------
_SCORE_RE = re.compile(r"SCORE[\s*_`]*[:=][\s*_`\[]*(\d{1,3})", re.IGNORECASE)


_warned_at = {}


def _warn_throttled(key, message, log, every=3600):
    """Scrive un'avvertenza al massimo una volta ogni `every` secondi."""
    now = time.time()
    if now - _warned_at.get(key, 0) >= every:
        _warned_at[key] = now
        log(message)


def _resolve_provider(provider, log):
    """Sceglie il provider effettivo in base alle chiavi configurate."""
    if provider == "quant":
        return provider
    has = {"gemini": bool(GEMINI_KEY), "groq": bool(GROQ_KEY)}
    if provider == "hybrid":
        if all(has.values()):
            return provider
        if any(has.values()):
            fallback = "gemini" if has["gemini"] else "groq"
            missing = "GROQ_API_KEY" if has["gemini"] else "GEMINI_API_KEY"
            _warn_throttled("hybrid", f"⚠️ Modalità Ibrida: {missing} non configurata, uso solo {fallback.capitalize()}.", log)
            return fallback
        return _no_ai_keys(log)
    if not has[provider]:
        other = "groq" if provider == "gemini" else "gemini"
        if has[other]:
            _warn_throttled(provider, f"⚠️ {provider.upper()}_API_KEY non configurata: uso {other.capitalize()}.", log)
            return other
        return _no_ai_keys(log)
    return provider


def _no_ai_keys(log):
    _warn_throttled("no-keys", "🧮 Nessuna chiave IA configurata (GEMINI_API_KEY / GROQ_API_KEY): uso l'analisi quantitativa di riserva.", log)
    return "quant"


# Ultimo modello che ha risposto per ciascun provider (per i log delle decisioni)
_last_model = {"gemini": "Gemini", "groq": "Groq"}


def summarize_reason(text, limit=160):
    """Motivazione compatta su una riga, senza il prefisso 'DECISIONE: X'."""
    if not text:
        return ""
    reason = _DECISION_RE.sub("", text.replace("**", ""), count=1)
    reason = re.sub(r"\s+", " ", reason).strip(" -–—|:*.\n")
    reason = _SCORE_RE.sub("", reason, count=1)
    reason = re.sub(r"^[\s|:\-–—*\]]*", "", reason)
    reason = re.sub(r"^(MOTIVO|MOTIVAZIONE)\s*:\s*", "", reason, flags=re.IGNORECASE)
    return reason[:limit] + "…" if len(reason) > limit else reason


_groq_client = None


from agents.agent_07_chop import GROQ_TIMEOUT_S
from agents.agent_03_risk import (MAX_EXPOSURE_PCT as RISK_MAX_EXPOSURE_PCT, MAX_POSITIONS as RISK_MAX_POSITIONS,
                                  HARD_STOP_ATR_MULT, MAX_DAILY_DRAWDOWN_PCT,
                                  clamp_stop_pct, crypto_night_blocked, hard_stop_pct)
from agents.portfolio_allocator import (MAX_POSITION_PCT, MIN_DOLLAR_VOLUME, MIN_PRICE, MIN_RANK, TARGET_R,
                                        TRAIL_ATR_MULT, TREND_EXIT_EMA50_RATIO, risk_limits, size_trade,
                                        trend_up_confirmed)
from agents import core_allocation as core_alloc
from agents import day_trader as dtr
from agents import panic_buyer as pnc
from agents import turbo as trb
from agents import sleeves
from agents import time_machine as tmc


def groq_news_llm(system, prompt):
    """Agente #4 -> Groq con output JSON rigoroso. Testo della risposta o None (nessuna chiave / errore).

    Il limite GROQ_TIMEOUT_S (4 s) è doppio: timeout del client HTTP e guard dell'Agente #7 (guarded_llm_call).
    """
    global _groq_client
    if not GROQ_KEY:
        return None
    import groq
    if _groq_client is None:
        _groq_client = groq.Groq(api_key=GROQ_KEY, timeout=GROQ_TIMEOUT_S, max_retries=0)
    for model in [m for m in GROQ_MODELS if m not in _unavailable_groq_models][:1]:
        try:
            res = _groq_client.chat.completions.create(
                model=model, max_tokens=200, temperature=0, response_format={"type": "json_object"},
                messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}])
            return res.choices[0].message.content if res.choices else None
        except groq.NotFoundError:
            _unavailable_groq_models.add(model)
        except Exception as e:
            _warn_throttled("groq-news", f"⚠️ [Agente #4] Groq news non disponibile: {str(e)[:160]}", print, every=600)
    return None


_unavailable_groq_models = set()


def _has_decision(text):
    return bool(_DECISION_RE.search(text))


def _ask_groq(prompt, log, system=None, validate=_has_decision, max_tokens=1024, timeout=None, deadline=None):
    """Prova i modelli Groq in sequenza; restituisce il testo o None. Gli errori vengono loggati.

    `validate` scarta le risposte nel formato sbagliato (es. rifiuti) e passa al modello successivo.
    timeout: secondi per chiamata (default GROQ_TIMEOUT_S = 4 s del client, pensato per i giudizi brevi sulle
    notizie); deadline (time.monotonic()): budget totale, oltre il quale non si provano altri modelli.
    """
    global _groq_client
    if not GROQ_KEY:
        log("⚠️ GROQ_API_KEY non configurata.")
        return None
    try:
        import groq
        if _groq_client is None:
            # Agente #7: nessuna chiamata a Groq può superare GROQ_TIMEOUT_S (4 s di default)
            _groq_client = groq.Groq(api_key=GROQ_KEY, timeout=GROQ_TIMEOUT_S, max_retries=0)
    except Exception as e:
        log(f"❌ Impossibile inizializzare il client Groq: {e}")
        return None

    models = [m for m in GROQ_MODELS if m not in _unavailable_groq_models]
    if not models:
        log("❌ Nessun modello Groq disponibile: aggiorna GROQ_MODELS.")
        return None

    for model in models:
        extra = {}
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining < 1.0:
                log("⚠️ Groq: budget di tempo esaurito, nessun altro modello provato.")
                return None
            extra["timeout"] = min(timeout or remaining, remaining)
        elif timeout:
            extra["timeout"] = timeout
        try:
            res = _groq_client.chat.completions.create(
                model=model,
                max_tokens=max_tokens,
                messages=[
                    {"role": "system", "content": system or AI_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                **extra,
            )
            text = res.choices[0].message.content if res.choices else None
            if text and validate(text):
                _last_model["groq"] = f"Groq {model}"
                return text
            log(f"⚠️ Groq {model}: risposta nel formato errato, provo il modello successivo.")
        except groq.NotFoundError:
            _unavailable_groq_models.add(model)
            log(f"⚠️ Groq {model}: modello non disponibile (404), escluso. Provo il successivo.")
        except groq.RateLimitError:
            log(f"⚠️ Groq {model}: limite di richieste raggiunto (429), provo il modello successivo.")
        except groq.AuthenticationError:
            log("❌ Groq: GROQ_API_KEY non valida.")
            return None
        except Exception as e:
            log(f"❌ Errore Groq ({model}): {str(e)[:200]}")

    log("❌ Tutti i modelli Groq hanno fallito.")
    return None


# Modelli che hanno restituito 404 / deprecato: non vengono più riprovati
_unavailable_gemini_models = set()


def _ask_gemini(prompt, log, system=None, validate=_has_decision):
    """Prova i modelli Gemini in sequenza; restituisce il testo o None. Gli errori vengono loggati."""
    global _gemini_client
    if not GEMINI_KEY:
        log("⚠️ GEMINI_API_KEY non configurata.")
        return None

    try:
        from google import genai
        from google.genai import errors as genai_errors, types as genai_types
        if _gemini_client is None:
            _gemini_client = genai.Client(
                api_key=GEMINI_KEY,
                http_options=genai_types.HttpOptions(timeout=GEMINI_TIMEOUT_MS),
            )
    except Exception as e:
        log(f"❌ Impossibile inizializzare il client Gemini: {e}")
        return None

    models = [m for m in GEMINI_MODELS if m not in _unavailable_gemini_models]
    if not models:
        log("❌ Nessun modello Gemini disponibile: aggiorna GEMINI_MODELS.")
        return None

    for model in models:
        try:
            res = _gemini_client.models.generate_content(model=model, contents=f"{system or AI_SYSTEM_PROMPT}\n\n{prompt}")
            if res and res.text and validate(res.text):
                _last_model["gemini"] = f"Gemini {model}"
                return res.text
            if res and res.text:
                log(f"⚠️ Gemini {model}: risposta nel formato errato, provo il modello successivo.")
                continue
            log(f"⚠️ Gemini {model}: risposta vuota, provo il modello successivo.")
        except genai_errors.ClientError as e:
            message = str(e)
            if e.code == 404 or "deprecat" in message.lower() or "no longer available" in message.lower():
                _unavailable_gemini_models.add(model)
                log(f"⚠️ Gemini {model}: modello non disponibile (404/deprecato), escluso. Provo il successivo.")
            elif e.code == 429:
                log(f"⚠️ Gemini {model}: quota esaurita (429), provo il modello successivo.")
            else:
                log(f"❌ Errore Gemini ({model}): {message[:200]}")
        except genai_errors.ServerError as e:
            log(f"⚠️ Gemini {model}: servizio non disponibile ({e.code}), provo il modello successivo.")
        except Exception as e:
            log(f"❌ Errore Gemini ({model}): {str(e)[:200]}")

    log("❌ Tutti i modelli Gemini hanno fallito.")
    return None


# ---------------------------------------------------------------------------
# Dati di mercato
# ---------------------------------------------------------------------------
FINNHUB_KEY = os.getenv("FINNHUB_API_KEY")
CRYPTO_NAMES = {"BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana", "AVAX": "avalanche",
                "ADA": "cardano", "DOGE": "dogecoin", "XRP": "xrp", "LTC": "litecoin", "DOT": "polkadot"}
_crypto_news_cache = {"ts": 0.0, "items": []}


def get_recent_news(yf_symbol, limit=3):
    """Ultimi titoli di notizie: yfinance, poi Finnhub come riserva (azioni e crypto)."""
    titles = []
    try:
        for item in yf.Ticker(yf_symbol).news or []:
            title = item.get("title") or (item.get("content") or {}).get("title")
            if title:
                titles.append(title)
            if len(titles) >= limit:
                break
    except Exception:
        pass
    if not titles:
        titles = _finnhub_headlines(yf_symbol, limit)
    return " | ".join(titles) if titles else "Nessuna notizia rilevante recente."


def _finnhub_headlines(yf_symbol, limit):
    if not FINNHUB_KEY:
        return []
    import requests
    from datetime import date, timedelta
    try:
        if is_crypto(yf_symbol):
            # Notizie crypto generali (cache 10 minuti) filtrate per ticker o nome della moneta
            if time.time() - _crypto_news_cache["ts"] > 600:
                r = requests.get("https://finnhub.io/api/v1/news", params={"category": "crypto", "token": FINNHUB_KEY},
                                 timeout=HTTP_TIMEOUT)
                _crypto_news_cache.update(ts=time.time(), items=r.json() if r.ok else [])
            base = yf_symbol.upper().split("-")[0]
            name = CRYPTO_NAMES.get(base, base.lower())
            pattern = re.compile(rf"\b({re.escape(base)}|{re.escape(name)})\b", re.IGNORECASE)
            return [a["headline"] for a in _crypto_news_cache["items"]
                    if a.get("headline") and pattern.search(a["headline"])][:limit]
        today = date.today()
        r = requests.get("https://finnhub.io/api/v1/company-news", timeout=HTTP_TIMEOUT, params={
            "symbol": yf_symbol, "from": (today - timedelta(days=7)).isoformat(), "to": today.isoformat(),
            "token": FINNHUB_KEY})
        items = r.json() if r.ok else []
        return [a["headline"] for a in items if isinstance(a, dict) and a.get("headline")][:limit]
    except Exception:
        return []


def completed_bars(df, bar=dt.timedelta(hours=1)):
    """Solo le candele chiuse: l'ultima di yfinance è ancora in formazione e fa oscillare gli indicatori."""
    if df is None or not len(df) or not isinstance(df.index, pd.DatetimeIndex):
        return df
    last = df.index[-1]
    now = dt.datetime.now(last.tzinfo) if getattr(last, "tzinfo", None) else dt.datetime.now()
    return df.iloc[:-1] if last + bar > now else df


def indicators_on_closed_bars(df):
    """Indicatori sulle candele 1h chiuse, con il prezzo aggiornato all'ultima quotazione disponibile."""
    closed = completed_bars(df)
    if closed is None or len(closed) < 60:
        return None
    # vol_ratio sull'ultima candela CHIUSA: se yfinance non ha restituito una candela in formazione
    # (completed_bars non ha tolto nulla) l'ultima è già chiusa e non va saltata
    ind = compute_indicators(closed["Close"], volume=closed["Volume"], last_in_progress=False)
    ind["price"] = float(df["Close"].iloc[-1])
    return ind


def get_indicators(yf_symbol):
    """Indicatori su candele 1h CHIUSE degli ultimi 3 mesi, oppure None se i dati sono insufficienti.

    RSI(14), MACD(12,26,9) con istogramma e incroci recenti, ROC(10), SMA20, SMA50.
    """
    try:
        df = yf.Ticker(yf_data_symbol(yf_symbol)).history(period="3mo", interval="1h")
        return indicators_on_closed_bars(df)
    except Exception:
        return None


def compute_indicators(close, volume=None, last_in_progress=True):
    """Calcola gli indicatori da una serie di prezzi di chiusura (almeno 60 valori).

    Con `volume` calcola anche vol_ratio: volume dell'ultima candela COMPLETA diviso la media di riferimento.
    last_in_progress=True: l'ultima candela di `volume` è ancora in formazione e si usa la penultima.
    """
    macd = ta.trend.MACD(close, window_slow=26, window_fast=12, window_sign=9)
    hist = macd.macd_diff()
    # Incrocio MACD/segnale nelle ultime 3 candele
    recent = hist.iloc[-4:]
    cross = None
    for prev, cur in zip(recent.iloc[:-1], recent.iloc[1:]):
        if prev <= 0 < cur:
            cross = "rialzista"
        elif prev >= 0 > cur:
            cross = "ribassista"
    return {
        "price": float(close.iloc[-1]),
        "rsi": round(float(ta.momentum.RSIIndicator(close, window=14).rsi().iloc[-1]), 2),
        "macd": float(macd.macd().iloc[-1]),
        "macd_signal": float(macd.macd_signal().iloc[-1]),
        "macd_hist": float(hist.iloc[-1]),
        "macd_cross": cross,
        "roc": round(float(ta.momentum.ROCIndicator(close, window=10).roc().iloc[-1]), 2),
        "sma20": float(ta.trend.SMAIndicator(close, window=20).sma_indicator().iloc[-1]),
        "sma50": float(ta.trend.SMAIndicator(close, window=50).sma_indicator().iloc[-1]),
        "vol_ratio": _volume_ratio(volume, last_in_progress),
    }


def _volume_ratio(volume, last_in_progress=True):
    """Volume dell'ultima candela completa rispetto alla media della STESSA ORA nei giorni precedenti.

    Il volume intraday ha un andamento a U (alto in apertura e chiusura): confrontarlo con la media
    delle ultime 20 ore segnalerebbe ogni ora centrale come "bassa liquidità". Senza abbastanza
    campioni orari si usa la media dei 20 periodi precedenti.
    """
    if volume is None or len(volume) < 22:
        return None
    i = -2 if last_in_progress else -1
    last = float(volume.iloc[i])
    history = volume.iloc[:i]
    try:
        same_hour = history[history.index.hour == volume.index[i].hour].iloc[-20:]
    except AttributeError:
        same_hour = history.iloc[:0]
    sample = same_hour if len(same_hour) >= 5 else history.iloc[-20:]
    avg = float(sample.mean())
    return round(last / avg, 2) if avg > 0 else None


def ta_score(ind):
    """Punteggio tecnico 0-100: >50 rialzista, <50 ribassista."""
    score = 50.0
    rsi = ind["rsi"]
    if rsi < 30:
        score += 15
    elif rsi > 70:
        score -= 15
    score += 10 if ind["macd_hist"] > 0 else -10
    score += 5 if ind["macd"] > 0 else -5
    if ind["macd_cross"] == "rialzista":
        score += 10
    elif ind["macd_cross"] == "ribassista":
        score -= 10
    score += max(-15.0, min(15.0, ind["roc"] * 3))
    score += 10 if ind["sma20"] > ind["sma50"] else -10
    score += 5 if ind["price"] > ind["sma20"] else -5
    return int(max(0, min(100, round(score))))


def wait_for_fill(order_id, timeout=20, log=print):
    """Attende l'esecuzione di un ordine. Restituisce l'ordine eseguito oppure None."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            order = alpaca_client.get_order_by_id(order_id)
            status = str(getattr(order.status, "value", order.status)).lower()
            if status == "filled":
                return order
            if status in ("canceled", "expired", "rejected"):
                log(f"Ordine {order_id} non eseguito: {status}")
                return None
        except Exception as e:
            log(f"Errore controllo ordine {order_id}: {e}")
        time.sleep(2)
    return None


# ---------------------------------------------------------------------------
# Alpaca
# ---------------------------------------------------------------------------
def get_pending_order_symbols(log=print):
    """Simboli (normalizzati) con ordini ancora aperti su Alpaca."""
    if not alpaca_client:
        return set()
    try:
        orders = alpaca_client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN))
        return {normalize_symbol(o.symbol) for o in orders}
    except Exception as e:
        log(f"Errore lettura ordini pendenti: {e}")
        return None  # None = stato sconosciuto: il chiamante non deve inviare ordini


def is_market_open(log=print):
    if not alpaca_client:
        return False
    try:
        return bool(alpaca_client.get_clock().is_open)
    except Exception as e:
        log(f"Errore lettura orari di mercato: {e}")
        return False


def submit_notional_buy(yf_symbol, amount_usd, stop_pct=None, allocation_pct=None, conviction=None):
    """Acquisto a importo (notional), così non si compra mai più del budget.

    Le azioni frazionarie richiedono time_in_force=DAY, le crypto GTC.
    Lo stop assegnato dal CIO viene salvato nel client_order_id dell'ordine (es. "brd-s450-…" = -4.50%):
    così sopravvive ai deploy e viene riletto dallo storico ordini di Alpaca.
    """
    crypto = is_crypto(yf_symbol)
    tag = f"s{int(round(abs(stop_pct) * 100))}" if stop_pct else "s0"
    if allocation_pct is not None:
        tag += f"-a{int(round(allocation_pct * 10))}"   # es. a255 = 25.5% del capitale
    if conviction is not None:
        tag += f"-c{int(conviction)}"
    order_data = MarketOrderRequest(
        symbol=alpaca_order_symbol(yf_symbol),
        notional=round(amount_usd, 2),
        side=OrderSide.BUY,
        time_in_force=TimeInForce.GTC if crypto else TimeInForce.DAY,
        client_order_id=f"{ORDER_TAG_PREFIX}{tag}-{uuid.uuid4().hex[:16]}",
    )
    return alpaca_client.submit_order(order_data)


def submit_core_order(side, amount_usd):
    """Ordine a importo su SPY per il core (agents/core_allocation.py): client_order_id "core-…", escluso dal registro del bot."""
    order_data = MarketOrderRequest(
        symbol=core_alloc.CORE_SYMBOL,
        notional=round(amount_usd, 2),
        side=OrderSide.BUY if side == "BUY" else OrderSide.SELL,
        time_in_force=TimeInForce.DAY,
        client_order_id=f"{core_alloc.CORE_ORDER_PREFIX}{side.lower()}-{uuid.uuid4().hex[:16]}",
    )
    return alpaca_client.submit_order(order_data)


# ---------------------------------------------------------------------------
# Capitale tattico: day-trading su SPY e acquisti nel panico su VOO (app.py, daytrade_loop)
# ---------------------------------------------------------------------------
NON_SWING_PREFIXES = (core_alloc.CORE_ORDER_PREFIX, dtr.ORDER_PREFIX, pnc.ORDER_PREFIX, trb.ORDER_PREFIX,
                      sleeves.SAFE_ORDER_PREFIX)
TACTICAL_SYMBOLS = (dtr.SYMBOL, pnc.SYMBOL, sleeves.SAFE_SYMBOL)
DT_HISTORY_DAYS = 30            # giorni di calendario di barre: almeno 15 sedute per rumore (14) e volatilità (14+1)
DT_BARS_TTL_SEC = 45            # una lettura delle barre basta per i controlli dello stesso minuto
_dt_bars_cache = {"ts": 0.0, "bars": None, "source": ""}


_OCC_RE = re.compile(r"^[A-Z]{1,6}\d{6}[CP]\d{8}$")


def pending_new_positions(pending, held_keys):
    """Ordini aperti su titoli non ancora in portafoglio (nuove posizioni in arrivo), esclusi capitale tattico e opzioni."""
    return {k for k in pending if k not in held_keys and not is_tactical_symbol(k) and not _OCC_RE.match(k)}


def tactical_pct(cfg=None):
    """Quota del capitale tattico (0 = disattivato). Con il core SPY attivo resta spento: userebbero lo stesso simbolo."""
    cfg = cfg or get_config()
    if float(cfg.get("core_spy_pct") or 0) > 0:
        return 0.0
    return min(float(cfg.get("daytrade_pct") or 0) * float(cfg.get("daytrade_leverage") or 1), dtr.MAX_PCT)


def is_tactical_symbol(symbol):
    return normalize_symbol(symbol) in TACTICAL_SYMBOLS


def _alpaca_minute_bars(days):
    from alpaca.data.enums import DataFeed
    from alpaca.data.historical import StockHistoricalDataClient
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    client = with_http_timeout(StockHistoricalDataClient(ALPACA_KEY, ALPACA_SECRET))
    start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    # Feed IEX: gratuito e in tempo reale con il piano base (SIP solo con 15 minuti di ritardo)
    bars = client.get_stock_bars(StockBarsRequest(symbol_or_symbols=dtr.SYMBOL, timeframe=TimeFrame.Minute,
                                                  start=start, feed=DataFeed.IEX)).df
    if bars is None or bars.empty:
        return None
    if isinstance(bars.index, pd.MultiIndex):
        bars = bars.xs(dtr.SYMBOL, level="symbol")
    return bars[["open", "high", "low", "close", "volume"]]


def _yahoo_minute_bars():
    df = yf.download(dtr.SYMBOL, period="1mo", interval="5m", progress=False, auto_adjust=False, prepost=False)
    if df is None or df.empty:
        return None
    if hasattr(df.columns, "levels"):
        df.columns = df.columns.get_level_values(0)
    return df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]


def spy_minute_bars(log=print):
    """(barre di SPY degli ultimi DT_HISTORY_DAYS giorni, fonte): Alpaca 1 minuto, riserva Yahoo 5 minuti."""
    now = time.time()
    if _dt_bars_cache["bars"] is not None and now - _dt_bars_cache["ts"] < DT_BARS_TTL_SEC:
        return _dt_bars_cache["bars"], _dt_bars_cache["source"]
    bars, source = None, ""
    if ALPACA_KEY and ALPACA_SECRET:
        try:
            bars, source = _alpaca_minute_bars(DT_HISTORY_DAYS), "Alpaca IEX 1 min"
        except Exception as e:
            _warn_throttled("dt_bars_alpaca", f"📈 [Day-trading] Barre Alpaca non disponibili ({type(e).__name__}: {e}): "
                                              "uso Yahoo a 5 minuti.", log, every=1800)
    if bars is None:
        try:
            bars, source = _yahoo_minute_bars(), "Yahoo 5 min"
        except Exception as e:
            log(f"📈 [Day-trading] Barre di SPY non disponibili: {type(e).__name__}: {e}")
            return None, ""
    if bars is not None:
        _dt_bars_cache.update(ts=now, bars=bars, source=source)
    return bars, source


TM_HISTORY_DAYS = 95           # Time Machine: circa 60 sedute complete di candele da 5 minuti
TM_BARS_TTL_SEC = 600
_tm_bars_cache = {"ts": 0.0, "bars": None}


def spy_5min_bars(log=print):
    """Candele da 5 minuti di SPY degli ultimi TM_HISTORY_DAYS giorni per il Time Machine: Alpaca IEX, riserva Yahoo (60 giorni)."""
    now = time.time()
    if _tm_bars_cache["bars"] is not None and now - _tm_bars_cache["ts"] < TM_BARS_TTL_SEC:
        return _tm_bars_cache["bars"]
    bars = None
    if ALPACA_KEY and ALPACA_SECRET:
        try:
            from alpaca.data.enums import DataFeed
            from alpaca.data.historical import StockHistoricalDataClient
            from alpaca.data.requests import StockBarsRequest
            from alpaca.data.timeframe import TimeFrame, TimeFrameUnit
            client = with_http_timeout(StockHistoricalDataClient(ALPACA_KEY, ALPACA_SECRET))
            start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=TM_HISTORY_DAYS)
            df = client.get_stock_bars(StockBarsRequest(symbol_or_symbols=dtr.SYMBOL, timeframe=TimeFrame(5, TimeFrameUnit.Minute),
                                                        start=start, feed=DataFeed.IEX)).df
            if df is not None and not df.empty:
                bars = df.xs(dtr.SYMBOL, level="symbol") if isinstance(df.index, pd.MultiIndex) else df
        except Exception as e:
            _warn_throttled("tm_bars_alpaca", f"🕰️ [Time Machine] Candele Alpaca non disponibili ({type(e).__name__}): uso Yahoo.",
                            log, every=1800)
    if bars is None:
        try:
            df = yf.download(dtr.SYMBOL, period="60d", interval="5m", progress=False, auto_adjust=False, prepost=False)
            if df is not None and not df.empty:
                if hasattr(df.columns, "levels"):
                    df.columns = df.columns.get_level_values(0)
                bars = df.rename(columns=str.lower)
        except Exception as e:
            log(f"🕰️ [Time Machine] Candele di SPY non disponibili: {type(e).__name__}: {e}")
            return None
    if bars is not None:
        _tm_bars_cache.update(ts=now, bars=bars)
    return bars


def vix_levels():
    """(chiusura del VIX della seduta precedente, ultimo valore) da Yahoo; None dove non disponibile."""
    df = _download(["^VIX"], "1mo", "1d").get("^VIX")
    if df is None or df.empty:
        return None, None
    close = df["Close"].dropna()
    if close.empty:
        return None, None
    last_day = pd.Timestamp(close.index[-1]).date()
    today = dt.datetime.now(_ET).date()
    prev = close.iloc[-2] if last_day >= today and len(close) > 1 else close.iloc[-1]
    return float(prev), float(close.iloc[-1])


def market_session():
    """{"open": bool, "minute": minuti dalle 09:30 di New York, "to_close": minuti alla chiusura} dall'orologio Alpaca."""
    if not alpaca_client:
        return {"open": False, "minute": None, "to_close": None}
    try:
        clock = alpaca_client.get_clock()
    except Exception as e:
        _warn_throttled("dt_clock", f"📈 [Day-trading] Orologio di Alpaca non disponibile: {type(e).__name__}: {e}",
                        print, every=600)
        return {"open": None, "minute": None, "to_close": None}
    now = clock.timestamp.astimezone(_ET)
    minute = (now.hour - 9) * 60 + now.minute - 30
    to_close = (clock.next_close - clock.timestamp).total_seconds() / 60 if clock.is_open else None
    return {"open": bool(clock.is_open), "minute": minute, "to_close": to_close, "date": now.date()}


def submit_safe_order(side, amount_usd):
    """Ordine a importo sull'indice del portafoglio Sicuro (IVV), client_order_id "sf-…", escluso dal registro dello swing."""
    order = MarketOrderRequest(symbol=sleeves.SAFE_SYMBOL, notional=round(amount_usd, 2),
                               side=OrderSide.BUY if side == "BUY" else OrderSide.SELL, time_in_force=TimeInForce.DAY,
                               client_order_id=f"{sleeves.SAFE_ORDER_PREFIX}{side.lower()}-{uuid.uuid4().hex[:16]}")
    return alpaca_client.submit_order(order)


def submit_daytrade_order(side, qty, tag):
    """Ordine a mercato di azioni intere di SPY (lo short non ammette frazioni), client_order_id "dt-…"."""
    order = MarketOrderRequest(symbol=dtr.SYMBOL, qty=int(qty), side=OrderSide.BUY if side == "BUY" else OrderSide.SELL,
                               time_in_force=TimeInForce.DAY,
                               client_order_id=f"{dtr.ORDER_PREFIX}{tag}-{uuid.uuid4().hex[:16]}")
    return alpaca_client.submit_order(order)


def submit_panic_order(side, amount_usd=None, qty=None):
    """Acquisto a importo o vendita della quantità posseduta di VOO, client_order_id "px-…"."""
    kwargs = {"notional": round(amount_usd, 2)} if amount_usd is not None else {"qty": qty}
    order = MarketOrderRequest(symbol=pnc.SYMBOL, side=OrderSide.BUY if side == "BUY" else OrderSide.SELL,
                               time_in_force=TimeInForce.DAY,
                               client_order_id=f"{pnc.ORDER_PREFIX}{side.lower()}-{uuid.uuid4().hex[:16]}", **kwargs)
    return alpaca_client.submit_order(order)


def panic_orders(days=150, log=print):
    """Ordini eseguiti di VOO del modulo panico: [{"side", "date", "client_order_id"}], None se Alpaca non risponde."""
    rows = order_history(dt.date.today() - dt.timedelta(days=days), symbol=pnc.SYMBOL, log=log)
    if rows is None:
        return None
    out = []
    for r in rows:
        if r["status"] != "filled" or not r.get("filled_at"):
            continue
        filled = dt.datetime.fromisoformat(r["filled_at"]).astimezone(_ET).date()
        out.append({"side": r["side"], "date": filled, "client_order_id": r["client_order_id"]})
    return out


# ---------------------------------------------------------------------------
# Modalità Turbo: opzioni 0DTE su SPY con budget settimanale fisso (agents/turbo.py, app.py turbo_tick)
# ---------------------------------------------------------------------------
def turbo_orders(today, log=print):
    """Ordini eseguiti "tb-" della settimana di `today` per agents.turbo.week_state; None se Alpaca non risponde."""
    rows = order_history(trb.week_start(today), log=log)
    if rows is None:
        return None
    out = []
    for r in rows:
        if not r["client_order_id"].startswith(trb.ORDER_PREFIX) or r["status"] != "filled" or not r.get("filled_at"):
            continue
        out.append({"side": r["side"], "client_order_id": r["client_order_id"], "symbol": r["symbol"],
                    "date": dt.datetime.fromisoformat(r["filled_at"]).astimezone(_ET).date(),
                    "filled_qty": r["filled_qty"], "filled_avg_price": r["filled_avg_price"]})
    return out


def option_chain(day, side, spot):
    """Contratti SPY in scadenza `day` dal lato richiesto, tra lo strike al denaro e il 2% fuori (JSON grezzo di Alpaca)."""
    kind = "call" if side > 0 else "put"
    lo, hi = sorted((spot, spot * (1 + side * trb.MAX_OTM_PCT / 100)))
    params = {"underlying_symbols": trb.SYMBOL, "expiration_date": day.isoformat(), "type": kind,
              "strike_price_gte": f"{lo - 1:.2f}", "strike_price_lte": f"{hi + 1:.2f}", "limit": 200}
    data = alpaca_client.get("/options/contracts", params) or {}
    return [{"symbol": c["symbol"], "strike_price": float(c["strike_price"]), "type": c.get("type", kind)}
            for c in data.get("option_contracts", []) if c.get("tradable", True)]


def option_quotes(symbols):
    """{simbolo: {"bid", "ask"}} dal feed gratuito "indicative" di Alpaca."""
    if not symbols:
        return {}
    from alpaca.data.enums import OptionsFeed
    from alpaca.data.historical.option import OptionHistoricalDataClient
    from alpaca.data.requests import OptionLatestQuoteRequest
    client = with_http_timeout(OptionHistoricalDataClient(ALPACA_KEY, ALPACA_SECRET))
    quotes = client.get_option_latest_quote(OptionLatestQuoteRequest(symbol_or_symbols=list(symbols),
                                                                      feed=OptionsFeed.INDICATIVE))
    return {sym: {"bid": float(q.bid_price or 0), "ask": float(q.ask_price or 0)} for sym, q in quotes.items()}


def submit_turbo_order(side, symbol, qty, limit_price=None):
    """Ordine sull'opzione: acquisto limite al prezzo lettera (mai oltre il budget), vendita a mercato; client_order_id "tb-…"."""
    from alpaca.trading.requests import LimitOrderRequest
    common = dict(symbol=symbol, qty=int(qty), side=OrderSide.BUY if side == "BUY" else OrderSide.SELL,
                  time_in_force=TimeInForce.DAY, client_order_id=f"{trb.ORDER_PREFIX}{side.lower()}-{uuid.uuid4().hex[:16]}")
    order = (LimitOrderRequest(limit_price=round(float(limit_price), 2), **common) if limit_price is not None
             else MarketOrderRequest(**common))
    return alpaca_client.submit_order(order)


def cancel_order(order_id):
    return alpaca_client.cancel_order_by_id(order_id)


def close_position(alpaca_symbol):
    """Chiude l'intera posizione (gestisce anche le quantità frazionarie)."""
    return alpaca_client.close_position(alpaca_symbol)


def allocation_pct_for_score(score, cfg):
    """Percentuale del capitale per ordine in base alla confidenza (score 0-100).

    - score < 85 (BUY standard): base_allocation_pct (default 5%, config.json)
    - score 85-100 (STRONG BUY): da 25% a 30% in proporzione allo score,
      senza superare max_allocation_pct
    """
    base, cap = cfg["base_allocation_pct"], cfg["max_allocation_pct"]
    if score is None or score < STRONG_BUY_SCORE:
        return min(base, cap)
    strong = 25.0 + (min(score, 100) - STRONG_BUY_SCORE) / (100 - STRONG_BUY_SCORE) * 5.0
    return max(min(base, cap), min(strong, cap))


def max_exposure_pct(cfg):
    """Esposizione massima effettiva: quella configurata, mai oltre il tetto del Portfolio Allocator (95%)."""
    return min(float(cfg["max_exposure_pct"]), RISK_MAX_EXPOSURE_PCT)


def buy_budget(account, exposure, cfg, crypto=False, score=None, pct=None, factor=1.0):
    """(fondi disponibili, importo del prossimo ordine) rispettando i limiti di rischio.

    - L'ordine è una percentuale del CAPITALE (equity) che cresce con lo score
      (vedi allocation_pct_for_score), non del buying power a margine.
    - L'esposizione totale (valore delle posizioni + nuovi ordini) non supera max_exposure_pct
      del capitale, con tetto al 95%: il bot non usa mai il margine.
    """
    try:
        equity = max(0.0, float(account.get("portfolio", account.get("equity", 0)) or 0))
    except (TypeError, ValueError):
        equity = 0.0
    room = equity * max_exposure_pct(cfg) / 100 - exposure
    funds = max(0.0, min(available_funds(account, crypto), room))
    pct = allocation_pct_for_score(score, cfg) if pct is None else pct
    allocation = min(equity * pct * factor / 100, funds)
    return funds, allocation


def available_funds(account, crypto=False):
    """Fondi utilizzabili per nuovi acquisti, mai negativi.

    `cash` può essere negativo con margine o posizioni aperte, quindi si usa il buying power.
    Le crypto non possono essere comprate a margine: per loro vale non_marginable_buying_power.
    """
    key = "non_marginable_buying_power" if crypto else "buying_power"
    try:
        return max(0.0, float(account.get(key) or 0))
    except (TypeError, ValueError):
        return 0.0


# ===========================================================================
# DESK FINANZIARIO MULTI-AGENTE
#   Fase 1 - Analista di mercato: indicatori e Score di Forza per ogni asset
#   Fase 2 - Risk Manager: stato delle posizioni, stallo, fondi ed esposizione
#   Fase 3 - Portfolio Broker: decisione operativa (IA in JSON o regole quant)
# ===========================================================================
def classify_score(score):
    if score > SCORE_BUY:
        return "BUY"
    if score < SCORE_SELL:
        return "SELL"
    return "NEUTRO"


def market_analyst(symbols, log=print):
    """FASE 1: calcola indicatori e Score di Forza per ogni simbolo (formato yfinance)."""
    analysis = {}
    for sym in dict.fromkeys(symbols):
        ind = get_indicators(sym)
        if not ind:
            log(f"📊 [Analista] {sym}: dati insufficienti, escluso.")
            continue
        score = ta_score(ind)
        analysis[normalize_symbol(sym)] = {"symbol": sym, "ind": ind, "score": score, "class": classify_score(score)}

    groups = {"BUY": [], "NEUTRO": [], "SELL": []}
    for a in sorted(analysis.values(), key=lambda a: a["score"], reverse=True):
        groups[a["class"]].append(f"{a['symbol']} {a['score']}")
    log(f"📊 [Analista] BUY (>{SCORE_BUY}): {', '.join(groups['BUY']) or '-'}")
    log(f"📊 [Analista] Neutrali/Stallo: {', '.join(groups['NEUTRO']) or '-'}")
    log(f"📊 [Analista] SELL (<{SCORE_SELL}): {', '.join(groups['SELL']) or '-'}")
    return analysis


def risk_manager(positions, analysis, account, cfg, log=print, stops=None, trailing=None, ledger=None, market_open=True):
    """FASE 2: classifica ogni posizione e calcola fondi ed esposizione.

    NESSUN TIME-STOP e nessuna uscita tecnica: una posizione piatta o in consolidamento resta aperta.
    Stati: STOP_LOSS (hard stop 3 x ATR, fascia 1.5-9%) e le uscite dell'Agente #6 -> SCALE_OUT (vendita parziale al Target 3R),
           TRAILING_STOP, BREAKEVEN_STOP, THESIS_DECAY, OFI_REVERSAL, NEWS_SHOCK;
           OK, NO_DATA -> mantenute.
    sell_pct: quota da vendere (100 tranne lo scaling out).
    """
    open_info = (ledger or {}).get("open", {})
    now = now_local()
    report = []
    for pos in positions:
        key = normalize_symbol(pos["symbol"])
        a = analysis.get(normalize_symbol(pos["yf_symbol"]))
        pl = pos["unrealized_plpc"]
        score = a["score"] if a else None
        opened = open_info.get(key, {}).get("opened_at")
        held_min = (now - opened).total_seconds() / 60 if opened else None  # None = oltre lo storico (90 gg)
        held_txt = "da oltre 90 giorni" if held_min is None else f"da {held_min:.0f} min"
        stop = clamp_stop_pct((stops or {}).get(key))   # stop ATR della posizione (volatility_agent)
        trail = (trailing or {}).get(key)
        if pl <= stop:
            status, reason = "STOP_LOSS", f"PnL {pl:.2f}% ≤ hard stop {stop:.2f}%"
        elif trail and trail.get("hit"):
            status, reason = trail["action"], trail["reason"]
        elif not a:
            status, reason = "NO_DATA", "indicatori non disponibili (stop e Guardian restano attivi)"
        else:
            status, reason = "OK", (trail or {}).get("hold_rationale") or f"ROC {a['ind']['roc']:.2f}%, in posizione {held_txt}"
        report.append({"pos": pos, "analysis": a, "score": score, "status": status, "reason": reason,
                       "held_min": held_min, "sell_pct": (trail or {}).get("sell_pct", 100) if status == "SCALE_OUT" else 100})
        log(f"🛡️ [Risk] {pos['symbol']}: {status} | score {score if score is not None else 'N/D'} | "
            f"PnL {pl:.2f}% | stop {stop:.2f}% | {reason}")

    exposure = sum(abs(p["market_value"]) for p in positions)
    equity = float(account.get("portfolio", account.get("equity", 0)) or 0)
    funds = {
        "stock": buy_budget(account, exposure, cfg, crypto=False),
        "crypto": buy_budget(account, exposure, cfg, crypto=True),
    }
    pct = exposure / equity * 100 if equity else 0
    log(f"🛡️ [Risk] Capitale ${equity:,.0f} | esposizione ${exposure:,.0f} ({pct:.0f}%, limite {max_exposure_pct(cfg):.0f}%) | "
        f"posizioni {len(positions)}/{RISK_MAX_POSITIONS} | "
        f"fondi disponibili azioni ${funds['stock'][0]:,.0f}, crypto ${funds['crypto'][0]:,.0f} | "
        f"buying power Alpaca ${float(account.get('buying_power', 0) or 0):,.0f}")
    return {"positions": report, "exposure": exposure, "equity": equity, "funds": funds}


BROKER_ACTIONS = ("BUY", "SELL", "ROTATE", "HOLD")

def parse_broker_json(text):
    """Estrae e normalizza la decisione JSON del Broker, oppure None."""
    if not text:
        return None
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    action = str(data.get("action", "")).strip().upper()
    if action not in BROKER_ACTIONS:
        return None
    return {
        "action": action,
        "sell_symbol": str(data.get("sell_symbol") or "").strip().upper(),
        "buy_symbol": str(data.get("buy_symbol") or "").strip().upper(),
        "reason": str(data.get("reason") or "").strip(),
        "score": _clean_score(data.get("score")),
        "allocation_pct": _clean_number(data.get("allocation_pct")),
        "dynamic_stop_loss_pct": _clean_number(data.get("dynamic_stop_loss_pct")),
        "scout_discovery_approved": str(data.get("scout_discovery_approved", "")).strip().lower() in ("true", "1", "yes", "si", "sì"),
    }


def _clean_number(value):
    try:
        return float(str(value).replace("%", "").strip())
    except (TypeError, ValueError):
        return None


def _clean_score(value):
    try:
        return max(0, min(100, int(float(value))))
    except (TypeError, ValueError):
        return None


# ===========================================================================
# FUNZIONI DEL DESK SULLE POSIZIONI
#   Market Analyst        -> market_analyst (RSI, MACD, SMA20/50, ROC, Score di Forza delle posizioni)
#   Sentiment titoli      -> sentiment_score (veto BUY del Comitato Rischi se sentiment < -40)
#   Volatility / Guardian -> volatility_agent, guardian_watch (ATR giornaliero, hard stop, Target 3R, trailing)
#   Drawdown Controller   -> drawdown_controller / current_drawdown (perdita giornaliera oltre 5% -> stop acquisti 24h)
#   Post-Trade Auditor    -> sync_ledger, win_rates (storico Alpaca, win rate per ticker)
#   CIO del desk          -> build_desk_cio_prompt + ask_desk_cio / quant_desk_cio, validate_desk_decision
# ===========================================================================
DATA_DIR = os.getenv("BOT_DATA_DIR", os.path.dirname(CONFIG_PATH))
TRADE_HISTORY_PATH = os.path.join(DATA_DIR, "trade_history.json")
BOARDROOM_STATE_PATH = os.path.join(DATA_DIR, "boardroom_state.json")

SENTIMENT_VETO = -40
ATR_MULT_STOCK = TRAIL_ATR_MULT  # Chandelier Exit del runner: distanza dal picco = mult x ATR% giornaliero
ATR_MULT_CRYPTO = TRAIL_ATR_MULT
DAILY_DRAWDOWN_LIMIT = -MAX_DAILY_DRAWDOWN_PCT   # -5%: stesso limite del circuit breaker dell'Agente #3
DRAWDOWN_BLOCK_HOURS = 24
AUDIT_MIN_TRADES = 3
AUDIT_LOW_WINRATE = 30.0
AUDIT_PENALTY = 15

_state_lock = threading.Lock()


def read_json_file(path, default):
    """Legge un file JSON di stato. Se manca o è corrotto (es. dopo un deploy) lo rigenera con `default`."""
    with _state_lock:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, type(default)):
                return data
            print(f"[!] {os.path.basename(path)} con struttura inattesa: rigenerato.", flush=True)
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as e:
            print(f"[!] {os.path.basename(path)} illeggibile ({e}): rigenerato.", flush=True)
    write_json_file(path, default)
    return json.loads(json.dumps(default))


def write_json_file(path, data):
    """Scrittura atomica; gli errori vengono stampati ma non interrompono il bot."""
    with _state_lock:
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, default=str)
            os.replace(tmp, path)
            return True
        except OSError as e:
            print(f"[!] Impossibile salvare {os.path.basename(path)}: {e}", flush=True)
            return False


def load_state():
    """Stato accessorio del boardroom (solo blocco da drawdown). Tutto il resto viene da Alpaca."""
    return read_json_file(BOARDROOM_STATE_PATH, {"drawdown": {}})


def save_state(state):
    write_json_file(BOARDROOM_STATE_PATH, state)


# ---------------- Sentiment dei titoli (Comitato Rischi) ----------------
_POSITIVE_STEMS = (
    "beat", "surge", "soar", "rall", "upgrad", "record", "growth", "gain", "bullish", "outperform", "raise",
    "strong", "jump", "rise", "rising", "profit", "boost", "expan", "partnership", "approv", "breakthrough",
    "optimis", "top", "win", "accelerat", "buyback", "dividend",
)
_NEGATIVE_STEMS = (
    "miss", "plung", "drop", "fall", "downgrad", "lawsuit", "sue", "probe", "investigat", "fraud", "bearish",
    "cut", "weak", "loss", "declin", "selloff", "sell-off", "slump", "recall", "bankrupt", "warn", "layoff",
    "tumbl", "crash", "sink", "fear", "concern", "halt", "ban", "fine", "hack", "breach", "delay", "slow",
    "underperform", "risk", "short",
)


def sentiment_score(text):
    """Sentiment dei titoli da -100 a +100 (dizionario di parole chiave finanziarie).

    Restituisce (score, parole rilevanti trovate). Con poche parole lo score viene attenuato.
    """
    if not text or text.startswith("Nessuna notizia"):
        return 0, 0
    words = re.findall(r"[a-z][a-z\-]+", text.lower())
    pos = sum(1 for w in words if w.startswith(_POSITIVE_STEMS))
    neg = sum(1 for w in words if w.startswith(_NEGATIVE_STEMS))
    total = pos + neg
    if not total:
        return 0, 0
    return int(round((pos - neg) / total * 100 * min(1.0, total / 3))), total


# ---------------- Volatilità, stop e Agente #6 Guardian ----------------
def get_daily_bars(yf_symbol, period="6mo"):
    try:
        df = yf.Ticker(yf_data_symbol(yf_symbol)).history(period=period, interval="1d")
        return df if len(df) >= 55 else None
    except Exception:
        return None


def atr_pct(df):
    """ATR(14) giornaliero in percentuale del prezzo."""
    atr = ta.volatility.AverageTrueRange(df["High"], df["Low"], df["Close"], window=14).average_true_range()
    return round(float(atr.iloc[-1]) / float(df["Close"].iloc[-1]) * 100, 2)


def dynamic_stop_pct(atr_percent, crypto=False):
    """Hard stop non negoziabile dell'Agente #3: max(1.5%, min(9%, 3 x ATR%)) (azioni e crypto)."""
    return hard_stop_pct(atr_percent)


def hourly_atr_pct(yf_symbol, crypto=False):
    """ATR(14) sul grafico orario riportato su base giornaliera (x radice delle ore di contrattazione).

    Riserva quando le barre giornaliere non bastano (ticker quotati da poco, crypto nuove)."""
    try:
        df = yf.Ticker(yf_data_symbol(yf_symbol)).history(period="1mo", interval="1h")
    except Exception:
        return None
    if len(df) < 20:
        return None
    hourly = atr_pct(df)
    return round(hourly * math.sqrt(24 if crypto else 6.5), 2) if hourly and hourly > 0 else None


def _peak_since(yf_symbol, opened_at):
    """Prezzo massimo (chiusure orarie) dall'apertura della posizione, letto da yfinance."""
    if not opened_at:
        return None
    try:
        df = yf.Ticker(yf_data_symbol(yf_symbol)).history(start=opened_at.astimezone(dt.timezone.utc), interval="1h")
        return float(df["Close"].max()) if len(df) else None
    except Exception:
        return None


_guardian = None
GUARDIAN_INTERVAL_SEC = 20       # Agente #6: loop indipendente sulle posizioni aperte (e hold_rationale aggiornato)
GUARDIAN_ATR_TTL_SEC = 3600      # ATR giornaliero: cambia una volta al giorno
GUARDIAN_PEAK_TTL_SEC = 900      # picco dalle chiusure orarie di yfinance: riletto ogni 15 minuti
GUARDIAN_REFRESH_SEC = 120       # 7 agenti sulle posizioni (Thesis Decay, OFI) ricalcolati ogni 2 minuti
GUARDIAN_SIGNAL_MAX_AGE_SEC = 900  # uscite anticipate solo su letture degli agenti più recenti di 15 minuti
GUARDIAN_ENTRY_MATCH_PCT = 0.5   # prezzo medio cambiato oltre lo 0.5%: nuova posizione, stato del Guardian azzerato
GUARDIAN_CLOSED_MAX = 30         # chiusure recenti (con exit_reason) conservate in guardian_positions.json
THESIS_NEWS_DROP = 0.3           # rotazione: tesi degradata se l'impact delle notizie fresche scende di 0.3 dall'ingresso
GUARDIAN_STATE_PATH = os.path.join(DATA_DIR, "guardian_positions.json")
_guardian_cache = {"atr": {}, "peak": {}, "ofi": {}, "trend": {}}
_guardian_cache_lock = threading.RLock()


GUARDIAN_PERSIST_SEC = 60        # hold_rationale (cambia a ogni giro): su disco al massimo ogni 60 s
_gstate_cache = {"data": None, "saved": 0.0, "dirty": False}


def _gstate_read():
    """Stato del Guardian {"positions": {chiave: stato}, "closed": [ultime chiusure]}, tenuto IN MEMORIA.

    guardian_positions.json viene letto solo al primo accesso (migra il formato piatto); poi il disco serve solo a
    sopravvivere ai riavvii. Restituisce l'oggetto condiviso: va letto/modificato sotto _guardian_cache_lock e
    salvato con _gstate_write.
    """
    with _guardian_cache_lock:
        if _gstate_cache["data"] is None:
            data = read_json_file(GUARDIAN_STATE_PATH, {"positions": {}, "closed": []})
            if not isinstance(data.get("positions"), dict):
                data = {"positions": {k: v for k, v in data.items() if isinstance(v, dict)}, "closed": []}
            if not isinstance(data.get("closed"), list):
                data["closed"] = []
            _gstate_cache["data"] = data
        return _gstate_cache["data"]


def _gstate_write(data, force=True):
    """Aggiorna lo stato in memoria e lo salva su disco: subito per ingressi, uscite e chiusure (force),
    al massimo ogni GUARDIAN_PERSIST_SEC per gli aggiornamenti frequenti (hold_rationale)."""
    with _guardian_cache_lock:
        _gstate_cache["data"] = data
        now = time.time()
        if force or now - _gstate_cache["saved"] >= GUARDIAN_PERSIST_SEC:
            write_json_file(GUARDIAN_STATE_PATH, data)
            _gstate_cache.update(saved=now, dirty=False)
        else:
            _gstate_cache["dirty"] = True


def _thesis_fields(q, buy_thesis=None):
    """Memoria della tesi d'ingresso dall'ultima valutazione dei 7 agenti (quant_rationale)."""
    q = q or {}
    cio, macro = q.get("agent_05_cio") or {}, q.get("agent_04_macro") or {}
    news = macro.get("news") or {}
    path = (q.get("agent_01_quant") or {}).get("expected_path")
    return {"buy_thesis": buy_thesis or cio.get("buy_thesis"), "trade_class": cio.get("trade_class"),
            "horizon": cio.get("horizon"), "entry_ensemble": cio.get("score"),
            "entry_news_impact": news.get("impact_score") if news.get("status") == "OK" else None,
            "catalyst_type": news.get("catalyst_type"), "thesis_summary": news.get("thesis_summary") if news.get("status") == "OK" else None,
            "entry_ofi": cio.get("ofi"), "path": {**path, "bar_minutes": 60} if path else None}


def guardian_register_entry(yf_symbol, buy_thesis, q=None, price=None, vix=None):
    """Acquisto inviato: scheda di ingresso (buy_thesis) e tesi salvate prima ancora del primo giro del Guardian."""
    key = normalize_symbol(yf_symbol)
    with _guardian_cache_lock:
        data = _gstate_read()
        data["positions"][key] = {"entry": None, "vix0": vix, "scaled": False, "scale_out": None, "order_price": price,
                                  "registered_at": time.time(), "hold_rationale": "in attesa del primo giro del Guardian",
                                  "exit_reason": None, **_thesis_fields(q, buy_thesis)}
        _gstate_write(data)


def buy_thesis_for(yf_symbol, price, q=None):
    """Scheda di ingresso al prezzo di esecuzione, dai voti del Fusion Engine sull'ultima valutazione."""
    from agents.agent_05_cio import build_buy_thesis
    q = q or quant_rationale(yf_symbol, max_age_sec=None) or {}
    cio = q.get("agent_05_cio") or {}
    news = (q.get("agent_04_macro") or {}).get("news") or {}
    quant = (cio.get("components") or {}).get("quant")
    if quant is None:
        quant = (q.get("agent_01_quant") or {}).get("score") or 0.0
    impact = float(news.get("impact_score") or 0.0) if news.get("status") == "OK" else 0.0
    return build_buy_thesis(yf_symbol, price, float(quant), impact,
                            news.get("thesis_summary") if news.get("status") == "OK" else "", cio.get("ofi"))


def _fallback_thesis(yf_symbol):
    """Posizioni aperte prima del Fusion Engine o fuori dal bot: scheda ricostruita dal journal se possibile."""
    try:
        r = (last_entry_execution(yf_symbol) or {}).get("rationale") or {}
    except Exception:
        r = {}
    if r.get("buy_thesis"):
        return r["buy_thesis"]
    desk = r.get("desk_cio") or {}
    if desk.get("reason"):
        return f"Acquistato {yf_symbol} (scheda precedente al Fusion Engine): {summarize_reason(desk['reason'], 160)}"
    return f"{yf_symbol}: posizione senza scheda di ingresso registrata (aperta prima del Fusion Engine o fuori dal bot)"


def guardian_position_state(p, vix=None, scaled_hint=None):
    """Stato persistente della posizione per l'Agente #6 (creato al primo giro, tesi registrata all'acquisto).

    scaled_hint: vendita parziale già avvenuta secondo lo storico ordini di Alpaca (sync_ledger). Serve quando lo
    stato locale manca (es. deploy su un disco non persistente): senza, il runner tornerebbe allo hard stop e il
    Guardian rivenderebbe un altro 50% al Target 3R.
    """
    key, entry = normalize_symbol(p["symbol"]), p.get("avg_entry_price") or p["current_price"]
    with _guardian_cache_lock:
        data = _gstate_read()
        st, changed = data["positions"].get(key), False
        if st and st.get("entry") and abs(entry / st["entry"] - 1) * 100 > GUARDIAN_ENTRY_MATCH_PCT:
            st = None                      # nuova posizione sullo stesso simbolo: memoria azzerata
        if not st:
            st = data["positions"][key] = {"entry": entry, "vix0": vix, "scaled": bool(scaled_hint), "scale_out": None,
                                           "exit_reason": None, **_thesis_fields(quant_rationale(p["yf_symbol"], max_age_sec=3600))}
            changed = True
        elif not st.get("entry"):
            st["entry"], changed = entry, True
        if st.get("vix0") is None and vix is not None:
            st["vix0"], changed = vix, True
        if not st.get("buy_thesis"):
            st["buy_thesis"], changed = _fallback_thesis(p["yf_symbol"]), True
        if changed:
            _gstate_write(data)
        return dict(st)


def guardian_record_exit(pos, action, detail="", pct=100, stop_price=None):
    """Vendita inviata: genera exit_reason e aggiorna la memoria dello scaling out. Restituisce exit_reason.

    SCALE_OUT / DE_RISK: il resto è il runner (stop a breakeven + commissioni, trailing ATR senza tetto).
    Chiusura totale: lo stato resta finché Alpaca non conferma, poi passa tra le chiusure recenti (guardian_prune).
    """
    key = normalize_symbol(pos["symbol"])
    with _guardian_cache_lock:
        data = _gstate_read()
        st = data["positions"].setdefault(key, {"entry": pos.get("avg_entry_price"), "scaled": False, "scale_out": None})
        full = pct >= 100
        reason = portfolio_guardian().exit_reason(action, pos.get("current_price"), pct,
                                                  scale_out=st.get("scale_out") if full else None,
                                                  stop_price=stop_price, detail=detail)
        st["exit_reason"] = reason
        if action in ("SCALE_OUT", "DE_RISK") and not full:     # DE_RISK: Rischio Zero manuale dalla dashboard
            st["scaled"] = True
            st["scale_out"] = {"price": pos.get("current_price"), "pct": pct, "action": action,
                               "at": now_local().isoformat(timespec="seconds")}
        if full:
            st.update(closing=True, exit_action=action, exit_price=pos.get("current_price"),
                      closed_at=now_local().isoformat(timespec="seconds"))
        _gstate_write(data)
    return reason


def guardian_prune(live_keys):
    """Posizioni non più aperte su Alpaca: spostate tra le chiusure recenti con il loro exit_reason."""
    with _guardian_cache_lock:
        data = _gstate_read()
        gone = [k for k in data["positions"] if k not in live_keys]
        if not gone:
            return
        for k in gone:
            st = data["positions"].pop(k)
            if st.get("entry") is None and time.time() - float(st.get("registered_at") or 0) < 600:
                data["positions"][k] = st      # acquisto appena inviato, non ancora eseguito: si aspetta
                continue
            data["closed"].append({"symbol": k, "closed_at": st.get("closed_at") or now_local().isoformat(timespec="seconds"),
                                   "buy_thesis": st.get("buy_thesis"), "last_hold_rationale": st.get("hold_rationale"),
                                   "exit_reason": (st.get("exit_reason") if st.get("closing") else None)
                                   or "Chiusa fuori dal Guardian (ordine manuale o lato Alpaca)",
                                   "scale_out": st.get("scale_out"), "trade_class": st.get("trade_class"),
                                   "horizon": st.get("horizon")})
        data["closed"] = data["closed"][-GUARDIAN_CLOSED_MAX:]
        _gstate_write(data)


def guardian_snapshot():
    """Stato del Guardian per la dashboard: {"positions": {chiave: scheda}, "closed": [...]} (copia, dalla memoria)."""
    with _guardian_cache_lock:
        return copy.deepcopy(_gstate_read())


def _save_hold_rationales(evals):
    """hold_rationale aggiornati a ogni giro (ogni 20 s) in memoria; su disco al massimo ogni GUARDIAN_PERSIST_SEC."""
    with _guardian_cache_lock:
        data = _gstate_read()
        changed = _gstate_cache["dirty"]
        for key, g in evals.items():
            st = data["positions"].get(key)
            if st is not None and g.get("hold_rationale") and st.get("hold_rationale") != g["hold_rationale"]:
                st["hold_rationale"] = g["hold_rationale"]
                st["hold_updated_at"] = now_local().isoformat(timespec="seconds")
                st["effective_stop_pct"] = g.get("effective_stop_pct")
                changed = True
        if changed:
            _gstate_write(data, force=False)


OFI_EXIT_CONFIRMATIONS = 2       # Orderbook Reversal: OFI L2 sotto soglia in 2 valutazioni consecutive (non un singolo snapshot)


def _ofi_exit_signal(key, q):
    """OFI valido per l'uscita Orderbook Reversal, oppure None.

    Solo l'OFI del book L2 reale (crypto) e solo se resta sotto la soglia in OFI_EXIT_CONFIRMATIONS valutazioni
    distinte consecutive. L'OFI stimato dalle candele (azioni: Alpaca non fornisce L2) va sotto -0.5 in un normale
    ritracciamento e un singolo snapshot del book è rumore: entrambi generavano uscite anticipate spurie.
    """
    micro = q.get("agent_02_micro") or {}
    ofi, source = micro.get("ofi"), micro.get("ofi_source")
    threshold = portfolio_guardian().ofi_reversal
    with _guardian_cache_lock:
        c = _guardian_cache["ofi"].setdefault(key, {"eval": None, "count": 0, "ts": time.time()})
        if c["eval"] != q["evaluated_at"]:
            below = source == "L2_BOOK" and ofi is not None and ofi <= threshold
            c.update(eval=q["evaluated_at"], count=c["count"] + 1 if below else 0, ts=time.time())
        confirmed = c["count"] >= OFI_EXIT_CONFIRMATIONS
    return ofi if confirmed else None


def guardian_signals(q, vix, vix0, entry_impact=None, key=None):
    """Letture degli Agenti #2 e #4 per le uscite anticipate (solo VIX se la valutazione è troppo vecchia).

    "ofi" è la lettura mostrata nella scheda; "ofi_exit" quella che può chiudere la posizione (L2 confermato).
    """
    sig = {"vix": vix, "vix_at_entry": vix0}
    if q and time.time() - q["evaluated_at"] <= GUARDIAN_SIGNAL_MAX_AGE_SEC:
        news = q["agent_04_macro"].get("news") or {}
        sig.update(ofi=q["agent_02_micro"]["ofi"], news=news,
                   ofi_exit=_ofi_exit_signal(key or "?", q),
                   thesis_decay=quant_engine().agent_macro.thesis_decay(entry_impact, news))
    return sig


def thesis_degraded(yf_symbol):
    """(degradata, motivo) per la Rotazione Intelligente del Capitale: SOLO tesi concretamente degradate.

    Degradata = OFI del book L2 diventato negativo o notizie fresche con impact negativo / sceso di THESIS_NEWS_DROP
    dall'ingresso. Senza una valutazione recente la tesi resta intatta: nessuna vendita "al buio".
    """
    q = quant_rationale(yf_symbol, max_age_sec=GUARDIAN_SIGNAL_MAX_AGE_SEC)
    if not q:
        return False, "nessuna valutazione recente: tesi considerata intatta"
    ofi = q["agent_02_micro"].get("ofi")
    # Solo il book L2 reale (crypto): l'OFI stimato dalle candele delle azioni è negativo a ogni ritracciamento
    if ofi is not None and ofi < 0 and q["agent_02_micro"].get("ofi_source") == "L2_BOOK":
        return True, f"OFI del book diventato negativo ({ofi:+.2f})"
    news = q["agent_04_macro"].get("news") or {}
    if news.get("status") == "OK":
        impact = float(news.get("impact_score") or 0)
        with _guardian_cache_lock:
            st = _gstate_read()["positions"].get(normalize_symbol(yf_symbol)) or {}
        entry_impact = st.get("entry_news_impact")
        if impact <= -0.15:
            return True, f"News Score sceso (impact {impact:+.2f}: {news.get('thesis_summary')})"
        if entry_impact is not None and impact < entry_impact - THESIS_NEWS_DROP:
            return True, f"News Score sceso (impact {entry_impact:+.2f} → {impact:+.2f})"
    return False, f"tesi intatta (OFI {ofi:+.2f})" if ofi is not None else "tesi intatta"


def guardian_atr_info(yf_symbol):
    """(ATR% giornaliero, fonte) con cache di 1 ora: grafico giornaliero, altrimenti orario riportato al giorno.

    (None, None) se nessuna barra è disponibile."""
    key = normalize_symbol(yf_symbol)
    with _guardian_cache_lock:
        cached = _guardian_cache["atr"].get(key)
    if cached and time.time() - cached[0] < GUARDIAN_ATR_TTL_SEC:
        return cached[1], cached[2]
    df = get_daily_bars(yf_symbol)
    value, basis = (atr_pct(df), "giornaliero") if df is not None else (None, None)
    if not value or value <= 0 or not math.isfinite(value):
        value = hourly_atr_pct(yf_symbol, crypto=is_crypto(yf_symbol))
        basis = "orario" if value else None
    with _guardian_cache_lock:
        _guardian_cache["atr"][key] = (time.time(), value, basis)
    return value, basis


def guardian_atr(yf_symbol):
    """ATR% giornaliero con cache di 1 ora (None se le barre non sono disponibili)."""
    return guardian_atr_info(yf_symbol)[0]


def guardian_trend_break(yf_symbol):
    """Motivo dell'uscita se l'ultima chiusura giornaliera è sotto il 97% della EMA50, altrimenti None (cache 1 ora)."""
    key = normalize_symbol(yf_symbol)
    with _guardian_cache_lock:
        cached = _guardian_cache["trend"].get(key)
    if cached and time.time() - cached[0] < GUARDIAN_ATR_TTL_SEC:
        return cached[1]
    df = get_daily_bars(yf_symbol)
    reason = None
    if df is not None:
        close = completed_daily_close(df)
        if len(close) >= 55:
            price, ema50 = float(close.iloc[-1]), float(_ema(close, 50).iloc[-1])
            if price < ema50 * TREND_EXIT_EMA50_RATIO:
                reason = f"chiusura ${price:,.2f} sotto la EMA50 ${ema50:,.2f} di oltre il 3%"
    with _guardian_cache_lock:
        _guardian_cache["trend"][key] = (time.time(), reason)
    return reason


def position_stop(p, info=None):
    """Stop Loss e Target 1 dinamici di una posizione, ricalcolati sulla volatilità reale (ATR 14).

    Stop_Loss_Pct = max(1.5%, min(9%, 3 x ATR%)), Target_1_Pct = 3 x Stop_Loss_Pct. Vale per ogni posizione,
    anche per i ticker aperti senza scheda di ingresso. Solo se l'ATR non è leggibile da nessun grafico si usa lo
    stop ATR salvato dal CIO all'ingresso, e in ultima istanza il limite largo della fascia.
    -> {"stop_pct", "target_pct", "atr_pct", "stop_basis"}
    """
    atr, basis = guardian_atr_info(p["yf_symbol"])
    if atr:
        stop = dynamic_stop_pct(atr)
        label = f"{HARD_STOP_ATR_MULT:g}x ATR" + (" orario" if basis == "orario" else "")
    elif (info or {}).get("stop_pct"):
        stop, label = clamp_stop_pct(info["stop_pct"]), "ATR all'ingresso (CIO)"
    else:
        stop, label = clamp_stop_pct(None), "ATR N/D: limite della fascia"
    return {"stop_pct": stop, "target_pct": round(abs(stop) * TARGET_RISK_REWARD, 2), "atr_pct": atr, "stop_basis": label}


def guardian_peak(yf_symbol, opened_at, price):
    """Picco dall'apertura: chiusure orarie (cache 15 min) + massimo dei prezzi visti dal Guardian a ogni giro."""
    key = normalize_symbol(yf_symbol)
    opened_key = opened_at.isoformat() if opened_at else None
    with _guardian_cache_lock:
        c = _guardian_cache["peak"].get(key)
        if not c or c["opened"] != opened_key:      # nuova posizione sullo stesso simbolo: picco azzerato
            c = _guardian_cache["peak"][key] = {"opened": opened_key, "ts": 0.0, "max": 0.0}
        stale = time.time() - c["ts"] >= GUARDIAN_PEAK_TTL_SEC
    hist = _peak_since(yf_symbol, opened_at) if stale else None
    with _guardian_cache_lock:
        if stale:
            c["ts"] = time.time()
        c["max"] = max(c["max"], hist or 0.0, price or 0.0)
        return c["max"]


def guardian_evaluate(p, info, stop, atr, market_open, now=None, stop_basis=None):
    """Agente #6 su una posizione: hard stop, Target 1 (scaling out), runner con trailing ATR, uscite anticipate
    (Thesis Decay, Orderbook Reversal, News Shock) e scheda dinamica hold_rationale."""
    opened = info.get("opened_at")
    if isinstance(opened, str):
        opened = dt.datetime.fromisoformat(opened)
    now = now or now_local()
    price, entry = p["current_price"], p.get("avg_entry_price") or p["current_price"]
    peak = max(guardian_peak(p["yf_symbol"], opened, price), price, entry)
    q = quant_rationale(p["yf_symbol"], max_age_sec=3600)
    vix = (latest_channels().get("macro") or {}).get("vix")
    st = guardian_position_state(p, vix, scaled_hint=info.get("scaled_out"))
    sig = guardian_signals(q, vix, st.get("vix0"), st.get("entry_news_impact"), key=normalize_symbol(p["symbol"]))
    sig["trend_break"] = guardian_trend_break(p["yf_symbol"])
    agent = portfolio_guardian()
    g = agent.evaluate_position(entry=entry, price=price, peak=peak, stop_pct=clamp_stop_pct(stop), atr_pct=atr,
                                is_crypto=p["is_crypto"], market_open=market_open, scaled_out=bool(st.get("scaled")),
                                signals=sig)
    g["stop_basis"] = stop_basis
    g["atr_pct"] = atr
    elapsed = ((now - opened).total_seconds() / 60 if opened else
               (time.time() - st["registered_at"]) / 60 if st.get("registered_at") else None)
    trajectory, expected = agent.trajectory_status(st.get("path"), entry, price, elapsed)
    thesis = None if sig.get("thesis_decay") else st.get("thesis_summary")
    g.update(trajectory=trajectory, expected_price=expected, buy_thesis=st.get("buy_thesis"),
             exit_reason=st.get("exit_reason"), trade_class=st.get("trade_class"), horizon=st.get("horizon"),
             hold_rationale=agent.hold_rationale(g, sig, trajectory, thesis),
             cio_score=q["agent_05_cio"]["score"] if q else None)
    return g


def guardian_watch(positions, open_info, cfg, market_open):
    """Giro del loop indipendente dell'Agente #6: {chiave: valutazione} per ogni posizione aperta."""
    out, now = {}, now_local()
    for p in positions:
        key = normalize_symbol(p["symbol"])
        info = open_info.get(key, {})
        s = position_stop(p, info)
        out[key] = guardian_evaluate(p, info, s["stop_pct"], s["atr_pct"], market_open, now=now, stop_basis=s["stop_basis"])
    _save_hold_rationales(out)
    return out


def portfolio_guardian():
    """Agente #6 (Portfolio Guardian): Target 1 a 3R, runner con Chandelier Exit agli stessi moltiplicatori ATR del desk."""
    global _guardian
    if _guardian is None:
        from agents.agent_06_sentinel import PortfolioGuardianAgent
        _guardian = PortfolioGuardianAgent(target_r=TARGET_RISK_REWARD, atr_mult_stock=ATR_MULT_STOCK,
                                           atr_mult_crypto=ATR_MULT_CRYPTO)
    return _guardian


def volatility_agent(symbols, positions, cfg, log=print, ledger=None, market_open=True):
    """ATR e hard stop per ogni simbolo; per le posizioni aperte l'Agente #6 (Portfolio Guardian) calcola
    Target 1 (scaling out a 3R), runner a breakeven con trailing ATR, Thesis Decay, Orderbook Reversal e News Shock.

    - hard stop di ogni posizione: 3 x ATR% reale nella fascia -1.5/-9% (position_stop), Target 1 a 3R;
    - picco: massimo dei prezzi dall'apertura (data letta dagli ordini Alpaca).
    Restituisce (vol, stops, guardian) dove guardian[chiave] contiene action/hit/reason/effective_stop_pct.
    La stessa valutazione gira anche nel loop indipendente del Guardian (guardian_watch, ogni 20 secondi).
    """
    vol = {}
    for sym in symbols:
        a = guardian_atr(sym)
        if a is None:
            continue
        vol[normalize_symbol(sym)] = {"atr_pct": a, "stop_pct": dynamic_stop_pct(a)}

    open_info = (ledger or {}).get("open", {})
    held = {normalize_symbol(p["symbol"]) for p in positions}
    now = now_local()
    stops, guardian, parts = {}, {}, []
    for p in positions:
        key = normalize_symbol(p["symbol"])
        info = open_info.get(key, {})
        s = position_stop(p, info)
        stop = stops[key] = s["stop_pct"]
        g = guardian_evaluate(p, info, stop, s["atr_pct"], market_open, now=now, stop_basis=s["stop_basis"])
        guardian[key] = g
        parts.append(f"{p['symbol']} " + (f"ATR {s['atr_pct']:.2f}% " if s["atr_pct"] else "ATR N/D ")
                     + f"stop {stop:+.2f}% / Target 1 {s['target_pct']:+.2f}% ({s['stop_basis']})"
                     + (f" → effettivo {g['effective_stop_pct']:+.2f}% [{g['stop_source']}]" if g["effective_stop_pct"] != stop else "")
                     + (f" · ⚠️ {g['action']}" if g["hit"] else f" · {g['hold_rationale']}"))
    _save_hold_rationales(guardian)
    cands = [f"{v_sym} stop {v['stop_pct']:.1f}%" for v_sym, v in vol.items() if v_sym not in held]
    log(f"🧿 [Agente #6 Guardian] Posizioni: {'; '.join(parts) or '-'}" + (f" | Candidati: {', '.join(cands)}" if cands else ""))
    return vol, stops, guardian


# ---------------- Drawdown Controller ----------------
def _intraday_equity_peak():
    """Massimo dell'equity di oggi dallo storico del portafoglio Alpaca (None se non disponibile)."""
    if not alpaca_client:
        return None
    try:
        from alpaca.trading.requests import GetPortfolioHistoryRequest
        hist = alpaca_client.get_portfolio_history(GetPortfolioHistoryRequest(period="1D", timeframe="15Min"))
        values = [float(e) for e in (hist.equity or []) if e]
        return max(values) if values else None
    except Exception:
        return None


def drawdown_controller(account, state, log=print):
    """Perdita del giorno rispetto al massimo tra chiusura precedente e picco intraday (letto da Alpaca).

    Oltre DAILY_DRAWDOWN_LIMIT blocca i nuovi acquisti per DRAWDOWN_BLOCK_HOURS (solo vendite difensive).
    Il blocco vale comunque finché la perdita del giorno resta oltre il limite, anche dopo un deploy.
    """
    now = time.time()
    equity = float(account.get("portfolio", 0) or 0)
    last_equity = float(account.get("last_equity", 0) or 0) or equity
    peak = max([x for x in (last_equity, _intraday_equity_peak(), equity) if x] or [0.0])
    drawdown = (equity / peak - 1) * 100 if peak else 0.0
    dd_state = state.setdefault("drawdown", {})
    if drawdown <= DAILY_DRAWDOWN_LIMIT and now >= float(dd_state.get("block_until", 0)):
        dd_state["block_until"] = now + DRAWDOWN_BLOCK_HOURS * 3600
        log(f"🚫 [Drawdown] Perdita giornaliera {drawdown:.2f}% oltre {DAILY_DRAWDOWN_LIMIT:.0f}%: "
            f"acquisti bloccati per {DRAWDOWN_BLOCK_HOURS} ore.")
    remaining = max(0, float(dd_state.get("block_until", 0)) - now) / 3600
    blocked = remaining > 0 or drawdown <= DAILY_DRAWDOWN_LIMIT
    log(f"📉 [Drawdown] Oggi {drawdown:+.2f}% (capitale ${equity:,.0f}, riferimento ${peak:,.0f})"
        + (f" | ACQUISTI BLOCCATI ancora per {max(remaining, 0):.1f}h" if blocked else " | acquisti consentiti"))
    return {"drawdown_pct": round(drawdown, 2), "blocked": blocked, "hours_left": round(remaining, 1)}


# ---------------- Post-Trade Auditor ----------------
def order_history(since, symbol=None, log=print):
    """Tutti gli ordini Alpaca inviati dal giorno `since` (date), compresi quelli del core SPY e quelli manuali.

    È il registro permanente di cosa ha fatto il conto: i log del bot stanno in memoria e si perdono a ogni riavvio.
    Restituisce una lista di dict in ordine cronologico, oppure None se Alpaca non è configurato o non risponde.
    """
    if not alpaca_client:
        return None
    from datetime import datetime, time as dtime, timezone
    after = datetime.combine(since, dtime.min, tzinfo=timezone.utc)
    orders, seen = [], set()
    try:
        while True:
            page = alpaca_client.get_orders(GetOrdersRequest(
                status=QueryOrderStatus.ALL, limit=500, direction="asc", after=after))
            fresh = [o for o in page if o.id not in seen]
            seen.update(o.id for o in fresh)
            orders.extend(fresh)
            if len(page) < 500 or not fresh:
                break
            after = max(o.submitted_at for o in page)
    except Exception as e:
        log(f"Errore lettura storico ordini: {e}")
        return None
    want = normalize_symbol(symbol) if symbol else None
    num = lambda v: float(v) if v not in (None, "") else None
    iso = lambda t: t.isoformat() if hasattr(t, "isoformat") else None
    rows = []
    for o in orders:
        if want and normalize_symbol(o.symbol) != want:
            continue
        cid = o.client_order_id or ""
        source = ("core SPY" if cid.startswith(core_alloc.CORE_ORDER_PREFIX)
                  else "day-trading" if cid.startswith(dtr.ORDER_PREFIX)
                  else "panico" if cid.startswith(pnc.ORDER_PREFIX)
                  else "turbo" if cid.startswith(trb.ORDER_PREFIX)
                  else "sicuro" if cid.startswith(sleeves.SAFE_ORDER_PREFIX)
                  else "bot" if cid.startswith(ORDER_TAG_PREFIX) else "altro")
        rows.append({
            "id": str(o.id), "symbol": o.symbol, "side": str(getattr(o.side, "value", o.side)).upper(),
            "source": source, "status": str(getattr(o.status, "value", o.status)),
            "submitted_at": iso(o.submitted_at), "filled_at": iso(o.filled_at),
            "notional": num(o.notional), "qty": num(o.qty), "filled_qty": num(o.filled_qty),
            "filled_avg_price": num(o.filled_avg_price), "client_order_id": cid,
        })
    return rows


def sync_ledger(days=90, log=print):
    """Ricostruisce dagli ordini Alpaca eseguiti (FIFO) i trade chiusi e le posizioni aperte.

    Restituisce {"trades": [...], "open": {simbolo: {"opened_at", "stop_pct", "allocation_pct", "conviction",
    "scaled_out"}}} oppure None se Alpaca
    non risponde. I trade vengono salvati in trade_history.json (solo come copia: la fonte è Alpaca).
    """
    if not alpaca_client:
        return None
    from datetime import datetime, timedelta, timezone
    # Paginazione: Alpaca restituisce al massimo 500 ordini per richiesta (in ordine cronologico)
    orders, seen = [], set()
    after = datetime.now(timezone.utc) - timedelta(days=days)
    try:
        while True:
            page = alpaca_client.get_orders(GetOrdersRequest(
                status=QueryOrderStatus.CLOSED, limit=500, direction="asc", after=after))
            fresh = [o for o in page if o.id not in seen]
            seen.update(o.id for o in fresh)
            orders.extend(fresh)
            if len(page) < 500 or not fresh:
                break
            after = max(o.submitted_at for o in page)
    except Exception as e:
        log(f"Errore lettura storico ordini: {e}")
        return None
    # I lotti vanno abbinati nell'ordine di esecuzione, non di invio
    orders.sort(key=lambda o: o.filled_at or o.submitted_at)

    lots, trades = {}, []
    partial = {}    # simbolo -> vendita parziale dopo l'apertura (Target 3R, Rischio Zero o rotazione parziale)
    for o in orders:
        qty = float(o.filled_qty or 0)
        price = float(o.filled_avg_price or 0)
        if qty <= 0 or price <= 0 or (o.client_order_id or "").startswith(NON_SWING_PREFIXES):
            continue                  # gli ordini del core SPY e del capitale tattico non sono trade dello swing
        key = normalize_symbol(o.symbol)
        side = str(getattr(o.side, "value", o.side)).lower()
        filled_at = o.filled_at.astimezone(TIMEZONE) if hasattr(o.filled_at, "astimezone") else None
        if side == "buy":
            m = _ORDER_STOP_RE.match(o.client_order_id or "")
            stop = -int(m.group(1)) / 100 if m and int(m.group(1)) > 0 else None
            alloc = int(m.group(2)) / 10 if m and m.group(2) else None
            conv = int(m.group(3)) if m and m.group(3) else None
            if not lots.get(key):
                partial[key] = False          # nuova posizione: nessuna parte ancora incassata
            lots.setdefault(key, []).append([qty, price, filled_at, stop, alloc, conv])
            continue
        remaining, cost, matched, held_min_weighted = qty, 0.0, 0.0, 0.0
        queue = lots.get(key, [])
        while remaining > 1e-9 and queue:
            take = min(remaining, queue[0][0])
            cost += take * queue[0][1]
            if filled_at and queue[0][2]:
                held_min_weighted += take * (filled_at - queue[0][2]).total_seconds() / 60
            matched += take
            remaining -= take
            queue[0][0] -= take
            if queue[0][0] <= 1e-9:
                queue.pop(0)
        # Residui dovuti alle commissioni crypto (trattenute nella moneta): se dopo la vendita resta
        # meno dell'1% di quanto venduto, la posizione è chiusa e i lotti vengono azzerati
        if queue and sum(lot[0] for lot in queue) <= qty * 0.01:
            queue.clear()
        if matched > 0:
            partial[key] = bool(queue)        # vendita con posizione ancora aperta = vendita parziale
        if matched > 0:
            entry = cost / matched
            trades.append({
                "symbol": o.symbol, "qty": round(matched, 8), "entry": round(entry, 6), "exit": round(price, 6),
                "pnl": round((price - entry) * matched, 2), "pnl_pct": round((price / entry - 1) * 100, 2),
                "closed_at": filled_at.strftime("%Y-%m-%d %H:%M:%S") if filled_at else str(o.filled_at)[:19],
                "closed_ts": round(filled_at.timestamp(), 3) if filled_at else None,
                "held_min": round(held_min_weighted / matched, 1),
            })
    open_info = {}
    for key, queue in lots.items():
        if queue:
            stops = [lot[3] for lot in queue if lot[3]]
            allocs = [lot[4] for lot in queue if lot[4] is not None]
            convs = [lot[5] for lot in queue if lot[5] is not None]
            open_info[key] = {"opened_at": queue[0][2], "stop_pct": stops[-1] if stops else None,
                              "allocation_pct": round(sum(allocs), 1) if allocs else None,
                              "conviction": convs[-1] if convs else None,
                              # metà già incassata: ricostruita da Alpaca se guardian_positions.json è andato perso
                              "scaled_out": bool(partial.get(key))}
    write_json_file(TRADE_HISTORY_PATH, trades)
    return {"trades": trades, "open": open_info}


def win_rates(trades):
    stats = {}
    for t in trades or []:
        if not isinstance(t, dict) or "symbol" not in t or "pnl" not in t:
            continue
        s = stats.setdefault(normalize_symbol(t["symbol"]), {"trades": 0, "wins": 0, "pnl": 0.0})
        s["trades"] += 1
        s["wins"] += 1 if t["pnl"] > 0 else 0
        s["pnl"] = round(s["pnl"] + t["pnl"], 2)
    for s in stats.values():
        s["win_rate"] = round(s["wins"] / s["trades"] * 100, 1)
    return stats


# ===========================================================================
# AVVIO: sincronizzazione con Alpaca (unica fonte di verità)
# ===========================================================================
STARTUP_GRACE_SECONDS = 10


def startup_system_sync(log=print):
    """Eseguita all'avvio del server, dopo il grace period e prima del primo ciclo.

    - legge da Alpaca conto, posizioni e ordini aperti (nessuno stato locale viene considerato);
    - annulla gli ordini di ACQUISTO rimasti aperti dal deploy precedente (il ciclo di avvio non compra);
    - mantiene gli ordini di VENDITA aperti (vendite difensive, es. stop loss in attesa dell'apertura).
    """
    if not alpaca_client:
        log("🔄 [Sync] Credenziali Alpaca non configurate: sincronizzazione saltata.")
        return None
    summary = {"cancelled": [], "kept": []}
    try:
        acc = alpaca_client.get_account()
        positions = alpaca_client.get_all_positions()
        orders = alpaca_client.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN))
    except Exception as e:
        log(f"🔄 [Sync] Alpaca non raggiungibile all'avvio: {e}. Riprovo al primo ciclo.")
        return None
    for o in orders:
        side = str(getattr(o.side, "value", o.side)).lower()
        label = f"{side.upper()} {o.symbol} ({o.notional and f'${float(o.notional):,.2f}' or o.qty})"
        if side == "buy":
            try:
                alpaca_client.cancel_order_by_id(o.id)
                summary["cancelled"].append(label)
            except Exception as e:
                log(f"🔄 [Sync] Impossibile annullare {label}: {e}")
        else:
            summary["kept"].append(label)
    exposure = sum(abs(float(p.market_value)) for p in positions)
    log(f"🔄 [Sync] Stato Alpaca: capitale ${float(acc.equity):,.0f}, cash ${float(acc.cash):,.0f}, "
        f"{len(positions)} posizioni (${exposure:,.0f}), {len(orders)} ordini aperti")
    if summary["cancelled"]:
        log(f"🔄 [Sync] Annullati acquisti pendenti dal deploy precedente: {', '.join(summary['cancelled'])}")
    if summary["kept"]:
        log(f"🔄 [Sync] Vendite pendenti mantenute: {', '.join(summary['kept'])}")
    return summary


# ===========================================================================
# TRADING DESK ISTITUZIONALE A 5 LIVELLI
#   Tier 1  Micro-Scout paralleli (pool di SCOUT_MAX_WORKERS thread, calcoli puramente matematici)
#   Tier 2  Chief of Staff / Orchestrator (coda, TTL 15 min, cooldown 60 min, stati atomici)
#   Tier 3  Comitato Rischi: 3 gatekeeper in parallelo con potere di veto
#   Tier 4  CIO Portfolio Manager (Groq) con convinzione 0-100; taglia dal Portfolio Allocator
#   Tier 5  Execution Desk + Post-Trade Auditor (vedi app.py / sync_ledger / performance_stats)
# Dati: 5 canali di intelligence (macro & VIX, multi-timeframe, order flow, sentiment, correlazioni).
# I thread di scansione NON inviano ordini: gli ordini partono solo dal CIO.
# ===========================================================================
from concurrent.futures import ThreadPoolExecutor

SCOUT_ID = "Scout_Swarm"
SCOUT_REGISTRY_PATH = os.path.join(DATA_DIR, "scout_registry.json")
DYNAMIC_BASKET = "Volume Spikes & Gainers"
# Ordine della rotazione round-robin (un paniere per iterazione dello sciame)
DESK_BASKETS = [
    ("Metalli & Commodities", ["GLD", "SLV", "USO", "COPX", "UNG"]),
    ("Obbligazioni & Treasuries", ["TLT", "BND", "HYG"]),
    ("MegaCap Tech", ["NVDA", "AAPL", "MSFT", "TSLA", "AMD", "GOOGL", "AMZN", "META"]),
    ("ETF Settoriali Momentum", ["SMH", "XLE", "XLF", "XBI", "ARKK"]),
    ("Crypto High-Vol", ["BTC-USD", "ETH-USD", "SOL-USD", "AVAX-USD", "LINK-USD", "DOGE-USD"]),
    (DYNAMIC_BASKET, None),  # dinamico: titoli più scambiati e gainers del giorno (screener Yahoo)
]
REFERENCE_TICKERS = ["^VIX", "SPY", "QQQ", "BTC-USD"]

# Paniere crypto esteso (solo asset negoziabili su Alpaca) e sotto-panieri della modalità mercato chiuso
CRYPTO_EXTENDED = ["BTC-USD", "ETH-USD", "SOL-USD", "AVAX-USD", "LINK-USD", "DOGE-USD",
                   "LTC-USD", "UNI-USD", "AAVE-USD", "DOT-USD", "BCH-USD"]
CRYPTO_SUB_BASKETS = [
    ("Crypto Major & High-Cap", ["BTC-USD", "ETH-USD", "SOL-USD", "AVAX-USD"]),
    ("Crypto Altcoin & Beta", ["LINK-USD", "DOGE-USD", "LTC-USD", "UNI-USD", "AAVE-USD", "DOT-USD", "BCH-USD"]),
]
CLOSED_PULSE_SEC = 900          # mercato chiuso: scansione silenziosa dei panieri azionari ogni 15 minuti
PULSE_SUMMARY_SEC = 3600        # riepilogo nei log al massimo una volta all'ora...
PULSE_MOVE_ALERT_PCT = 1.5      # ...oppure subito se un ticker si muove oltre 1.5% in pre/post-market

# Festività NYSE (mercato chiuso tutto il giorno)
NYSE_HOLIDAYS = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03",
    "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18", "2027-07-05",
    "2027-09-06", "2027-11-25", "2027-12-24",
}
_ET = ZoneInfo("America/New_York")
_clock_cache = {"ts": 0.0, "open": None}


def is_us_market_open():
    """True solo durante la negoziazione continua USA (lun-ven 09:30-16:00 New York, 15:30-22:00 a Roma).

    Usa l'orologio di Alpaca (che conosce festività e chiusure anticipate, cache 60s);
    se non è disponibile applica orari, weekend e calendario delle festività NYSE.
    """
    now = time.time()
    if alpaca_client and now - _clock_cache["ts"] < 60 and _clock_cache["open"] is not None:
        return _clock_cache["open"]
    if alpaca_client:
        try:
            is_open = bool(alpaca_client.get_clock().is_open)
            _clock_cache.update(ts=now, open=is_open)
            return is_open
        except Exception:
            pass
    et = dt.datetime.now(_ET)
    if et.weekday() >= 5 or et.strftime("%Y-%m-%d") in NYSE_HOLIDAYS:
        return False
    return dt.time(9, 30) <= et.time() < dt.time(16, 0)
# Thread dei micro-scout: i calcoli sono pandas/numpy sotto il GIL, oltre una dozzina di thread si aggiunge solo
# memoria (stack e buffer per thread) senza guadagnare velocità
SCOUT_MAX_WORKERS = 12
RADAR_INTERVAL_SEC = 120        # una scansione completa dello sciame ogni 2 minuti
PROPOSAL_TTL_MIN = 15           # una scheda non lavorata da più di 15 minuti è stantia
REJECT_COOLDOWN_MIN = 60        # ticker respinto dal Comitato Rischi: 60 minuti di pausa
QUEUE_MAX = 25
RECENT_MAX = 40
SCAN_HISTORY_MAX = 50

# Soglie dei canali di intelligence
VIX_RISK_CONTRACTION = 25.0     # VIX > 25: contrazione del rischio globale
RVOL_MIN = 1.2                  # volume relativo minimo per validare un breakout
PITCH_RVOL = 1.5                # anomalia di volume che genera una scheda
PITCH_ROC = 3.0                 # anomalia di momentum (ROC 10 periodi 1h) che genera una scheda
MTF_MIN_ALIGNED = 2             # almeno 2 timeframe su 3 rialzisti
RSI_TRAP_HIGH = 80              # ipercomprato estremo (trappola RSI)
ROC_CHASE_MAX = 15.0            # movimento già esteso: non si insegue il prezzo
FNG_EXTREME_FEAR = 15           # Crypto Fear & Greed sotto 15: veto sulle crypto
HIGH_BETA = 1.3                 # con VIX > 25 gli asset ad alto beta vengono bloccati
EARNINGS_VETO_HOURS = 24
TARGET_RISK_REWARD = TARGET_R
TREND_BOOK_TTL_SEC = 24 * 3600  # momentum dei ticker visti dallo sciame: rank calcolato sull'universo, non sul blocco
TREND_BOOK_MIN = 30             # sotto questo numero di ticker il rank non è significativo
MOMENTUM_MIN_BARS = 130

# Convinzione = Ensemble Score dell'Agente #5. La taglia la decide il Portfolio Allocator, non più bande fisse
MIN_CONVICTION = 70
SUPER_CONVICTION_SCORE = 90
MAX_BUYS_PER_CYCLE = 4          # acquisti per ciclo del CIO: la liquidità si reinveste subito, non uno alla volta
EQUITY_PEAK_KEY = "equity_peak"

# Soglia dello score tecnico per trasformare un'anomalia in scheda: 50 con volatilità standard (VIX < 20),
# 75 con volatilità elevata o VIX non disponibile
SCOUT_PITCH_SCORE_STANDARD = 50
VIX_STANDARD_MAX = 20.0
# Stage 1: volume relativo eccezionale -> passa anche con score intermedio (filtraggio fine ad Agenti #1 e #5)
RVOL_STAGE1_BYPASS = 2.5
STAGE1_BYPASS_MIN_SCORE = 35
# Schede nate dalla pipeline: score tecnico minimo (sotto 35 la tecnica è fortemente ribassista)
PIPELINE_MIN_TA_SCORE = 35


def scout_pitch_threshold(macro):
    """Soglia di attivazione delle anomalie degli Scout in base al regime di volatilità (VIX)."""
    vix = (macro or {}).get("vix")
    return SCOUT_PITCH_SCORE_STANDARD if vix is not None and vix < VIX_STANDARD_MAX else SCORE_BUY
CIO_MIN_GAP_SEC = 180           # il CIO può essere svegliato da una scheda approvata al massimo ogni 3 minuti

# Stati del ciclo di vita di una scheda (Trade Pitch)
SUBMITTED_PITCH, UNDER_REVIEW = "SUBMITTED_PITCH", "UNDER_REVIEW"
APPROVED_BY_RISK, REJECTED_BY_RISK = "APPROVED_BY_RISK", "REJECTED_BY_RISK"
EXECUTED, EXPIRED = "EXECUTED", "EXPIRED"
ACTIVE_STATES = (SUBMITTED_PITCH, UNDER_REVIEW, APPROVED_BY_RISK)

_registry_lock = threading.RLock()   # registro condiviso tra thread dello sciame e del CIO

# Agents HR & Pitch Audit Register: bocciate/scadute per 5 ore, eseguite permanenti, pagella dei 7 Agenti
AUDIT_LOG_PATH = os.getenv("BOT_AUDIT_LOG_PATH", os.path.join(DATA_DIR, "data", "pitch_audit_log.json"))
_audit_ref = {"obj": None}
_audit_init_lock = threading.Lock()


def pitch_audit():
    with _audit_init_lock:
        if _audit_ref["obj"] is None:
            from agents.hr_audit import PitchAuditRegister
            _audit_ref["obj"] = PitchAuditRegister(AUDIT_LOG_PATH, clock=lambda: now_local().isoformat(timespec="seconds"))
        return _audit_ref["obj"]


def _audit_safe(fn, *args, **kwargs):
    """Il registro di audit non deve mai interrompere la pipeline di trading."""
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        _warn_throttled("audit", f"⚠️ [Audit Agenti] Registro non aggiornato: {type(e).__name__}: {e}", print, every=600)
        return None


def _audit_close(pitch, status, note):
    """Scheda chiusa dal registro dello sciame: bocciata/scaduta (5h) o eseguita (permanente)."""
    audit = pitch_audit()
    review = pitch.get("review") or {}
    risk_gate = next((g for g in review.get("gates", []) if g.get("agent") == "Risk & ATR"), {})
    price = (pitch.get("ind") or {}).get("price")
    if status == REJECTED_BY_RISK:
        gates = [g["agent"] for g in review.get("gates", []) if g.get("veto")] or ["Auditor"]
        audit.record_review(pitch["symbol"], "Comitato Rischi", "REJECTED",
                            f"Bocciata da Agente #3 (Comitato Rischi · {', '.join(gates)}) per: {note}",
                            "Agente #3 · Comitato Rischi", 3, score=pitch.get("score"), price=price,
                            stop_pct=risk_gate.get("stop_pct"), agents=quant_rationale(pitch["symbol"]),
                            details={"gates": review.get("gates", []), "anomalies": pitch.get("anomalies", []),
                                     "origin": pitch.get("origin", "Sciame classico")})
    elif status == EXPIRED:
        by_cio = bool(pitch.get("cio_note"))
        audit.record_review(pitch["symbol"], "CIO" if by_cio else "Chief of Staff", "EXPIRED",
                            (f"Scaduta: {pitch['cio_note']}" if by_cio else f"Scaduta (TTL {PROPOSAL_TTL_MIN} min): {note}"),
                            "Agente #5 · CIO" if by_cio else "Chief of Staff (TTL)", 5 if by_cio else None,
                            score=pitch.get("score"), price=price)
    elif status == EXECUTED:
        audit.record_executed(pitch["symbol"], {
            "status": EXECUTED, "decision": note, "score": pitch.get("score"), "ensemble": pitch.get("ensemble"),
            "origin": pitch.get("origin", "Sciame classico"), "sector": pitch.get("sector"),
            "anomalies": pitch.get("anomalies", []), "package": pitch.get("package"),
            "risk_gates": review.get("gates", []), "agents": quant_rationale(pitch["symbol"]),
            "cio": pitch.get("cio_details") or {}, "discovered_at": pitch.get("discovered_at")})

# Agent dialogue: telemetria in tempo reale degli agenti (buffer circolare in memoria)
from collections import deque as _deque
import itertools as _itertools
_dialogue = _deque(maxlen=100)   # rigorosamente le ultime 100 righe
_dialogue_ids = _itertools.count(1)
_dialogue_lock = threading.Lock()
_last_scout_results = {}             # ultimo risultato per ticker (per i canali aggregati della dashboard)


def agent_say(agent, text, level="info"):
    """Aggiunge una riga al feed live degli agenti."""
    with _dialogue_lock:
        _dialogue.append({"id": next(_dialogue_ids), "ts": time.time(), "time": now_local().strftime("%H:%M:%S"),
                          "agent": agent, "text": text, "level": level})


def dialogue_head():
    with _dialogue_lock:
        return _dialogue[-1]["id"] if _dialogue else 0


def dialogue_since(since_id=0):
    with _dialogue_lock:
        return [d for d in _dialogue if d["id"] > since_id]
_REGISTRY_DEFAULT = {"scouts": {}, "radar": {}, "queue": [], "recent": [], "cooldown": {}, "history": [],
                     "channels": {}}
_tradable_cache = {}
_daily_cache = {"ts": 0.0, "data": {}}
_fng_cache = {"ts": 0.0, "value": None}
_earnings_cache = {}


# ---------------------------------------------------------------- registro
_registry_cache = {"data": None}


def _registry_data():
    """Registro IN MEMORIA (scout_registry.json letto solo al primo accesso). Da chiamare sotto _registry_lock.

    L'oggetto in cache non viene mai modificato sul posto (_save_registry lo sostituisce con una copia):
    i lettori possono quindi usarlo in sola lettura senza copiarlo.
    """
    if _registry_cache["data"] is None:
        reg = read_json_file(SCOUT_REGISTRY_PATH, _REGISTRY_DEFAULT)
        for key, default in _REGISTRY_DEFAULT.items():
            if not isinstance(reg.get(key), type(default)):
                reg[key] = json.loads(json.dumps(default))
        _registry_cache["data"] = reg
    return _registry_cache["data"]


def load_scout_registry():
    """Copia modificabile del registro della sala mercati (dalla memoria, senza leggere il disco)."""
    with _registry_lock:
        return json.loads(json.dumps(_registry_data()))


def _registry_view():
    """Registro in sola lettura (nessuna copia): per dashboard e letture frequenti. NON modificarlo."""
    with _registry_lock:
        return _registry_data()


def _save_registry(reg):
    """Nuova versione del registro: sostituisce la cache in memoria e la salva su disco (sopravvive ai riavvii)."""
    with _registry_lock:
        _registry_cache["data"] = json.loads(json.dumps(reg, default=str))
        write_json_file(SCOUT_REGISTRY_PATH, _registry_cache["data"])


def _now_epoch():
    return time.time()


# ---------------------------------------------------------------- preparazione per l'apertura
OPENING_CANDIDATE_TTL_SEC = 20 * 3600   # dal pomeriggio/notte fino all'apertura successiva (weekend: si rinnovano)


def remember_opening_candidate(symbol, ensemble):
    """Azione che a mercato chiuso ha superato tutti gli agenti: verrà rivalutata per prima all'apertura."""
    with _registry_lock:
        reg = load_scout_registry()
        reg["radar"].setdefault("opening_watch", {})[normalize_symbol(symbol)] = {
            "symbol": symbol, "ensemble": ensemble, "at": _now_epoch()}
        _save_registry(reg)


def forget_opening_candidate(symbol):
    with _registry_lock:
        reg = load_scout_registry()
        if reg["radar"].get("opening_watch", {}).pop(normalize_symbol(symbol), None) is not None:
            _save_registry(reg)


def opening_candidates():
    """Simboli pronti per l'apertura, dal più forte, senza quelli più vecchi di OPENING_CANDIDATE_TTL_SEC."""
    watch = (_registry_view()["radar"].get("opening_watch") or {}).values()
    fresh = [w for w in watch if _now_epoch() - float(w.get("at", 0)) <= OPENING_CANDIDATE_TTL_SEC]
    return [w["symbol"] for w in sorted(fresh, key=lambda w: -(w.get("ensemble") or 0))]


def _close(reg, pitch, status, note=""):
    """Sposta una scheda dalla coda attiva allo storico recente (sotto _registry_lock)."""
    pitch["status"] = status
    pitch["updated_at"] = now_local().isoformat(timespec="seconds")
    if note:
        pitch["note"] = note
    reg["queue"] = [p for p in reg["queue"] if p["id"] != pitch["id"]]
    reg["recent"] = ([pitch] + reg["recent"])[:RECENT_MAX]
    _audit_safe(_audit_close, pitch, status, note)


def _transition(pitch_ids, new_status):
    """Cambio di stato atomico di un gruppo di schede ancora attive."""
    with _registry_lock:
        reg = load_scout_registry()
        for p in reg["queue"]:
            if p["id"] in pitch_ids:
                p["status"] = new_status
                p["updated_at"] = now_local().isoformat(timespec="seconds")
        _save_registry(reg)


# ---------------------------------------------------------------- Tier 2: Orchestrator
def run_orchestrator_service(log=print):
    """Chief of Staff: TTL delle schede e scadenza dei cooldown. Restituisce il registro aggiornato."""
    with _registry_lock:
        reg = load_scout_registry()
        now = _now_epoch()
        expired = [p for p in reg["queue"] if p.get("expires_epoch", 0) <= now]
        for p in expired:
            _close(reg, p, EXPIRED, f"non lavorata entro {PROPOSAL_TTL_MIN} minuti (dati stantii)")
        reg["cooldown"] = {s: until for s, until in reg["cooldown"].items() if until > now}
        for p in expired:
            agent_say("Chief of Staff", f"{p['symbol']} → EXPIRED (TTL {PROPOSAL_TTL_MIN} min)", "muted")
        if expired:
            log(f"🗂️ [Chief of Staff] Schede scadute (TTL {PROPOSAL_TTL_MIN} min): {', '.join(p['symbol'] for p in expired)}")
        _save_registry(reg)
        return reg


# ---------------------------------------------------------------- dati di mercato in batch
YF_BATCH = int(os.getenv("BOT_YF_BATCH", "25"))      # ticker per richiesta a Yahoo: limita il picco di memoria
YF_THREADS = int(os.getenv("BOT_YF_THREADS", "8"))   # thread per richiesta (ognuno tiene buffer HTTP nativi)
YF_MISSING_TTL_SEC = 6 * 3600       # ticker senza dati su Yahoo: esclusi dall'universo per 6 ore...
YF_MISSING_CONFIRM = 2              # ...dopo 2 scansioni consecutive senza candele 1h (un vuoto isolato è rate limit)
_yf_missing = {}                    # simbolo -> (mancanze consecutive, ultima mancanza)


def yf_missing(symbol):
    """True se Yahoo non ha dati per il simbolo (confermato in due scansioni nelle ultime 6 ore)."""
    misses, last = _yf_missing.get(symbol, (0, 0.0))
    return misses >= YF_MISSING_CONFIRM and time.time() - last < YF_MISSING_TTL_SEC


def _download(tickers, period, interval, prepost=False, track_missing=False):
    """yf.download a blocchi di YF_BATCH -> {ticker: DataFrame}. Gestisce MultiIndex, ticker singolo e alias Yahoo.

    Ogni DataFrame restituito è una copia: senza, la vista terrebbe in memoria l'intero download del blocco.
    Con track_missing i ticker senza dati vengono contati (yf_missing) e, se confermati, saltati dall'universo.
    """
    tickers = list(dict.fromkeys(t for t in tickers if t))
    out = {}
    for i in range(0, len(tickers), YF_BATCH):
        batch = tickers[i:i + YF_BATCH]
        data_syms = {t: yf_data_symbol(t) for t in batch}
        try:
            df = yf.download(list(data_syms.values()), period=period, interval=interval, group_by="ticker",
                             progress=False, threads=YF_THREADS, auto_adjust=True, prepost=prepost)
        except Exception:
            continue
        multi = hasattr(df.columns, "levels")
        for t in batch:
            d = data_syms[t]
            try:
                sub = df[d] if multi and d in df.columns.get_level_values(0) else (df if not multi else None)
                sub = sub.dropna(subset=["Close"]).copy() if sub is not None else None
                if sub is not None and len(sub):
                    out[t] = sub
                    if track_missing:
                        _yf_missing.pop(t, None)
                elif track_missing and len(df):   # il blocco ha dati ma questo ticker no
                    _yf_missing[t] = (_yf_missing.get(t, (0, 0.0))[0] + 1, time.time())
            except Exception:
                continue
        del df
    return out


def release_memory():
    """Restituisce al sistema la memoria liberata dai download (glibc la tratterrebbe altrimenti)."""
    import gc
    gc.collect()
    if _libc is not None:
        try:
            _libc.malloc_trim(0)
        except Exception:
            pass


def _daily_frames(tickers):
    """Candele giornaliere (1 anno) con cache di 30 minuti: cambiano lentamente."""
    now = _now_epoch()
    if now - _daily_cache["ts"] > 1800:
        _daily_cache.update(ts=now, data={})
    missing = [t for t in tickers if t not in _daily_cache["data"]]
    if missing:
        _daily_cache["data"].update(_download(missing, "1y", "1d"))
    return {t: _daily_cache["data"][t] for t in tickers if t in _daily_cache["data"]}


def dynamic_volume_spikes(limit=10):
    """Titoli USA più scambiati e in rialzo oggi (screener Yahoo), prezzo >= $5."""
    out = []
    for screen in ("most_actives", "day_gainers"):
        try:
            quotes = yf.screen(screen, count=25).get("quotes", [])
        except Exception:
            continue
        for q in quotes:
            sym = q.get("symbol", "")
            if re.fullmatch(r"[A-Z]{1,5}", sym) and (q.get("regularMarketPrice") or 0) >= 5 and sym not in out:
                out.append(sym)
    return out[:limit]


def desk_universe(cfg=None):
    """Panieri dello sciame. La watchlist dell'utente viene unita a MegaCap (azioni) e Crypto."""
    cfg = cfg or get_config()
    wl_crypto = [t for t in cfg["watchlist"] if is_crypto(t)]
    wl_stock = [t for t in cfg["watchlist"] if not is_crypto(t)]
    baskets = []
    for name, tickers in DESK_BASKETS:
        if name == "MegaCap Tech":
            tickers = list(dict.fromkeys(tickers + wl_stock))
        elif name == "Crypto High-Vol":
            tickers = list(dict.fromkeys(tickers + wl_crypto))
        baskets.append((name, tickers))
    return baskets


# ---------------------------------------------------------------- 5 canali di intelligence
def _ema(series, window):
    return series.ewm(span=window, adjust=False).mean()


def timeframe_trend(close):
    """EMA20/50 e RSI su un timeframe: rialzista se prezzo > EMA20 > EMA50 e RSI < 80."""
    if close is None or len(close) < 55:
        return None
    ema20, ema50 = float(_ema(close, 20).iloc[-1]), float(_ema(close, 50).iloc[-1])
    rsi = float(ta.momentum.RSIIndicator(close, window=14).rsi().iloc[-1])
    price = float(close.iloc[-1])
    return {"ema20": round(ema20, 6), "ema50": round(ema50, 6), "rsi": round(rsi, 1),
            "bullish": price > ema20 > ema50 and rsi < RSI_TRAP_HIGH}


def session_vwap(df15):
    """VWAP della sessione dell'ultima candela a 15 minuti e distanza del prezzo in %."""
    if df15 is None or len(df15) < 4:
        return None, None
    last_day = df15.index[-1].date()
    day = df15[[ts.date() == last_day for ts in df15.index]]
    vol = day["Volume"].astype(float)
    if float(vol.sum()) <= 0:
        return None, None
    typical = (day["High"] + day["Low"] + day["Close"]) / 3
    vwap = float((typical * vol).sum() / vol.sum())
    price = float(day["Close"].iloc[-1])
    return round(vwap, 6), round((price / vwap - 1) * 100, 2)


def beta_correlation(asset_daily, ref_daily, window=60):
    """Beta e correlazione dei rendimenti giornalieri rispetto all'indice di riferimento."""
    try:
        a = asset_daily["Close"].pct_change()
        r = ref_daily["Close"].pct_change()
        a.index, r.index = a.index.normalize(), r.index.normalize()
        joined = a.to_frame("a").join(r.to_frame("r"), how="inner").dropna().iloc[-window:]
        if len(joined) < 20 or float(joined["r"].var()) == 0:
            return None, None
        beta = float(joined["a"].cov(joined["r"]) / joined["r"].var())
        corr = float(joined["a"].corr(joined["r"]))
        return round(beta, 2), round(corr, 2)
    except Exception:
        return None, None


def crypto_fear_greed():
    """Crypto Fear & Greed Index (alternative.me), cache 30 minuti."""
    if _now_epoch() - _fng_cache["ts"] < 1800 and _fng_cache["value"]:
        return _fng_cache["value"]
    import requests
    try:
        d = requests.get("https://api.alternative.me/fng/?limit=1", timeout=HTTP_TIMEOUT).json()["data"][0]
        value = {"value": int(d["value"]), "label": d["value_classification"]}
    except Exception:
        value = None
    _fng_cache.update(ts=_now_epoch(), value=value)
    return value


def earnings_within(yf_symbol, hours=EARNINGS_VETO_HOURS):
    """Data della trimestrale se cade entro `hours` ore (solo azioni), cache 6 ore."""
    if is_crypto(yf_symbol) or yf_symbol.startswith("^"):
        return None
    cached = _earnings_cache.get(yf_symbol)
    if not cached or _now_epoch() - cached[0] > 6 * 3600:
        dates = []
        try:
            cal = yf.Ticker(yf_symbol).calendar
            raw = cal.get("Earnings Date") if isinstance(cal, dict) else None
            dates = [d for d in (raw or []) if hasattr(d, "year")]
        except Exception:
            pass
        _earnings_cache[yf_symbol] = (_now_epoch(), dates)
        cached = _earnings_cache[yf_symbol]
    today = now_local().date()
    for d in cached[1]:
        days = (d - today).days
        if 0 <= days <= max(1, hours // 24):
            return d.isoformat()
    return None


def macro_channel(daily_refs):
    """Canale 1: VIX e trend di SPY, QQQ e BTC (prezzo rispetto all'EMA50 giornaliera)."""
    out = {"vix": None, "risk_contraction": False, "indices": {}, "trend_up": {}}
    vix = daily_refs.get("^VIX")
    if vix is not None and len(vix):
        out["vix"] = round(float(vix["Close"].iloc[-1]), 2)
        out["risk_contraction"] = out["vix"] > VIX_RISK_CONTRACTION
    for sym in ("SPY", "QQQ", "BTC-USD"):
        df = daily_refs.get(sym)
        if df is None or len(df) < 55:
            continue
        price, ema50 = float(df["Close"].iloc[-1]), float(_ema(df["Close"], 50).iloc[-1])
        out["indices"][sym] = {"price": round(price, 2), "ema50": round(ema50, 2),
                               "trend": "RIALZISTA" if price > ema50 else "RIBASSISTA"}
    # Regime del Portfolio Allocator: prezzo sopra la EMA100 giornaliera
    # (azioni: sotto trend solo dopo REGIME_CONFIRM_DAYS chiusure consecutive sotto la EMA100)
    for sym, key in (("SPY", "stock"), ("BTC-USD", "crypto")):
        df = daily_refs.get(sym)
        if df is not None and len(df) >= 105:
            close = completed_daily_close(df)
            ema = _ema(close, 100)
            if key == "stock":
                out["trend_up"][key] = trend_up_confirmed(close.values, ema.values)
            else:
                out["trend_up"][key] = bool(close.iloc[-1] > ema.iloc[-1])
    stocks_off = out["indices"].get("SPY", {}).get("trend") == "RIBASSISTA"
    crypto_off = out["indices"].get("BTC-USD", {}).get("trend") == "RIBASSISTA"
    out["regime"] = {
        "stock": "RISK-OFF" if out["risk_contraction"] or stocks_off else "RISK-ON",
        "crypto": "RISK-OFF" if out["risk_contraction"] or crypto_off else "RISK-ON",
    }
    return out


# ---------------------------------------------------------------- Trend e forza relativa
_trend_book = {}
_trend_book_lock = threading.Lock()


def completed_daily_close(df):
    """Chiusure giornaliere senza la barra di oggi, ancora in formazione."""
    close = df["Close"].dropna()
    if len(close) and close.index[-1].date() >= now_local().date():
        return close.iloc[:-1]
    return close


def trend_features(sym, f1d):
    """Trend e momentum giornalieri di un ticker: None se le barre o la liquidità non bastano."""
    if f1d is None or len(f1d) < MOMENTUM_MIN_BARS:
        return None
    close = completed_daily_close(f1d)
    if len(close) < MOMENTUM_MIN_BARS:
        return None
    volume = f1d["Volume"].reindex(close.index).fillna(0.0)
    dollar_volume = float((close * volume).iloc[-20:].median())
    price = float(close.iloc[-1])
    if dollar_volume < MIN_DOLLAR_VOLUME or (price < MIN_PRICE and not is_crypto(sym)):
        return None
    annual_vol = float(close.pct_change().iloc[-63:].std()) * math.sqrt(252)
    if not annual_vol or not math.isfinite(annual_vol):
        return None
    ema20, ema50 = float(_ema(close, 20).iloc[-1]), float(_ema(close, 50).iloc[-1])
    return {"momentum": (float(close.iloc[-6]) / float(close.iloc[-127]) - 1) / annual_vol,
            "trend_ok": price > ema20 > ema50}


def trend_score(rank, trend_ok):
    """Da 70 (rank 0.70) a 100 per i titoli in trend tra i più forti, 40-60 per tutti gli altri."""
    if rank is None:
        return None
    if trend_ok and rank >= MIN_RANK:
        return round(70.0 + 30.0 * (rank - MIN_RANK) / (1.0 - MIN_RANK), 2)
    return round(40.0 + 20.0 * rank, 2)


def apply_trend_rank(results):
    """Aggiorna il registro del momentum e assegna a ogni scout rank (0-1) e Trend Score sull'universo visto finora."""
    now = time.time()
    with _trend_book_lock:
        for r in results:
            if r.get("trend"):
                _trend_book[normalize_symbol(r["symbol"])] = (now, r["trend"]["momentum"])
        for k, v in list(_trend_book.items()):
            if now - v[0] > TREND_BOOK_TTL_SEC:
                _trend_book.pop(k, None)
        values = sorted(v[1] for v in _trend_book.values())
    if len(values) < TREND_BOOK_MIN:
        return
    for r in results:
        if r.get("trend"):
            rank = bisect.bisect_right(values, r["trend"]["momentum"]) / len(values)
            r["trend_rank"] = round(rank, 4)
            r["trend_score"] = trend_score(rank, r["trend"]["trend_ok"])


# ---------------------------------------------------------------- Tier 1: micro-scout
def micro_scout(sym, sector, f15, f1h, f1d, ref_daily, pitch_score=SCORE_BUY):
    """Analisi di un singolo ticker sui 5 canali (solo calcoli, nessuna chiamata di rete).

    elapsed_ms = tempo di CPU del singolo scout (thread_time): esclude l'attesa del GIL tra i worker.
    """
    started = time.thread_time()
    ind = indicators_on_closed_bars(f1h) if f1h is not None else None
    if ind is None:
        return None
    mtf = {"15m": timeframe_trend(completed_bars(f15, dt.timedelta(minutes=15))["Close"]) if f15 is not None else None,
           "1h": timeframe_trend(completed_bars(f1h)["Close"]),
           "1d": timeframe_trend(f1d["Close"]) if f1d is not None else None}
    aligned = sum(1 for v in mtf.values() if v and v["bullish"])
    vwap, vwap_dist = session_vwap(f15)
    beta, corr = beta_correlation(f1d, ref_daily) if f1d is not None and ref_daily is not None else (None, None)
    atr = atr_pct(f1d) if f1d is not None and len(f1d) >= 20 else None
    score = ta_score(ind)
    anomalies = []
    if ind.get("vol_ratio") is not None and ind["vol_ratio"] >= PITCH_RVOL:
        anomalies.append(f"RVOL {ind['vol_ratio']}x")
    if ind["roc"] >= PITCH_ROC:
        anomalies.append(f"momentum ROC {ind['roc']:+.2f}%")
    return {
        "symbol": sym, "sector": sector, "score": score, "ind": {k: (round(v, 6) if isinstance(v, float) else v) for k, v in ind.items()},
        "mtf": mtf, "mtf_aligned": aligned, "vwap": vwap, "vwap_dist_pct": vwap_dist,
        "rvol": ind.get("vol_ratio"), "beta": beta, "corr": corr, "atr_pct": atr, "trend": trend_features(sym, f1d),
        "anomalies": anomalies, "pitch": bool(anomalies) and score > pitch_score, "pitch_threshold": pitch_score,
        "elapsed_ms": round((time.thread_time() - started) * 1000, 1),
    }


# ---------------------------------------------------------------- Tier 3: Comitato Rischi
def gate_technical_liquidity(p):
    """Technical & Liquidity Specialist: RVOL, trappole RSI, allineamento multi-timeframe, VWAP, estensione."""
    problems = []
    rvol = p.get("rvol")
    if rvol is None or rvol < RVOL_MIN:
        problems.append(f"RVOL {rvol}x sotto {RVOL_MIN}x")
    rsi_values = {tf: v["rsi"] for tf, v in p["mtf"].items() if v}
    hot = [f"{tf} {r:.0f}" for tf, r in rsi_values.items() if r > RSI_TRAP_HIGH]
    if hot:
        problems.append(f"trappola RSI (ipercomprato {', '.join(hot)})")
    if p["mtf_aligned"] < MTF_MIN_ALIGNED:
        problems.append(f"solo {p['mtf_aligned']}/3 timeframe rialzisti")
    if p.get("vwap_dist_pct") is not None and p["vwap_dist_pct"] < 0:
        problems.append(f"prezzo sotto il VWAP ({p['vwap_dist_pct']:+.2f}%)")
    if p["ind"]["roc"] > ROC_CHASE_MAX:
        problems.append(f"movimento già esteso (ROC {p['ind']['roc']:+.1f}%)")
    detail = (f"RVOL {rvol}x, MTF {p['mtf_aligned']}/3, RSI {', '.join(f'{k} {v:.0f}' for k, v in rsi_values.items())}, "
              f"VWAP {p.get('vwap_dist_pct')}%")
    return {"agent": "Technical & Liquidity", "veto": bool(problems), "reason": "; ".join(problems) or "ok", "detail": detail}


def gate_sentiment_compliance(p, fng):
    """Sentiment & News Compliance: veto notizie, trimestrali entro 24h, paura estrema sulle crypto."""
    problems = []
    news = get_recent_news(p["symbol"])
    s_score, _ = sentiment_score(news)
    if s_score < SENTIMENT_VETO:
        problems.append(f"sentiment notizie {s_score:+d}")
    earnings = earnings_within(p["symbol"])
    if earnings:
        problems.append(f"trimestrale il {earnings} (entro {EARNINGS_VETO_HOURS}h)")
    if is_crypto(p["symbol"]) and fng and fng["value"] < FNG_EXTREME_FEAR:
        problems.append(f"Crypto Fear & Greed {fng['value']} ({fng['label']})")
    detail = f"sentiment {s_score:+d}" + (f", F&G {fng['value']}" if fng and is_crypto(p["symbol"]) else "")
    return {"agent": "Sentiment & Compliance", "veto": bool(problems), "reason": "; ".join(problems) or "ok",
            "detail": detail, "sentiment": s_score, "news": news[:200]}


def gate_risk_atr(p, ctx):
    """Risk & ATR Specialist: stop dinamico ATR, drawdown, regime VIX/beta, negoziabilità e orari."""
    problems = []
    crypto = is_crypto(p["symbol"])
    stop = dynamic_stop_pct(p.get("atr_pct"))
    if crypto and crypto_night_blocked():
        problems.append("blocco crypto overnight (22:00-08:00 CET): nessuna nuova apertura")
    if ctx["drawdown_blocked"]:
        problems.append(f"drawdown giornaliero {ctx['drawdown_pct']:+.2f}%: acquisti bloccati")
    if ctx["macro"].get("risk_contraction") and p.get("beta") is not None and p["beta"] > HIGH_BETA:
        problems.append(f"VIX {ctx['macro']['vix']} > {VIX_RISK_CONTRACTION:.0f} con beta {p['beta']} > {HIGH_BETA}")
    if not is_tradable(p["symbol"]):
        problems.append("non negoziabile su Alpaca")
    if not crypto and not ctx["market_open"]:
        problems.append("mercato azionario chiuso")
    detail = (f"ATR {p.get('atr_pct')}% → hard stop {stop:.2f}%, beta {p.get('beta')}, corr {p.get('corr')}, "
              f"drawdown {ctx['drawdown_pct']:+.2f}%")
    return {"agent": "Risk & ATR", "veto": bool(problems), "reason": "; ".join(problems) or "ok",
            "detail": detail, "stop_pct": stop}


PIPELINE_ORIGIN = "Pipeline Quant"
PIPELINE_BUY_SCORE = 70.0       # soglia d'ingresso dell'Agente #5 (Ensemble Score)


def gate_quant_ensemble(p):
    """Fusion Engine (Agente #5): ogni scheda deve avere un BUY con Ensemble >= 70 (Trend Score corretto da News e OFI).

    Senza una valutazione recente la scheda non passa: nessun trade senza la validazione dei 7 agenti e di Groq.
    """
    r = quant_rationale(p["symbol"], max_age_sec=RADAR_INTERVAL_SEC * 3)
    if not r:
        return {"agent": "Quant Ensemble", "veto": True, "reason": "valutazione del Fusion Engine non disponibile",
                "detail": "nessuna valutazione recente dei 7 agenti"}
    cio, news = r["agent_05_cio"], (r["agent_04_macro"].get("news") or {})
    decision = str(cio.get("decision") or "")
    veto = decision != "BUY"
    comp = cio.get("components") or {}
    detail = (f"ensemble {cio.get('score')}/100 [{cio.get('trade_class')} · {cio.get('horizon')}] → {decision} "
              f"(Q {comp.get('quant')} · News {comp.get('news')} · OFI {comp.get('ofi')}; Groq {news.get('status')}: "
              f"impact {news.get('impact_score')}, '{news.get('thesis_summary') or ''}')")
    return {"agent": "Quant Ensemble", "veto": veto,
            "reason": (cio.get("reason") or decision) if veto else "ok", "detail": detail,
            "ensemble_score": cio.get("score"), "trade_class": cio.get("trade_class"), "horizon": cio.get("horizon"),
            "buy_thesis": cio.get("buy_thesis")}


def is_tradable(yf_symbol):
    """Asset negoziabile su Alpaca (cache 6 ore). Se Alpaca non risponde si assume negoziabile."""
    key = normalize_symbol(yf_symbol)
    cached = _tradable_cache.get(key)
    if cached and time.time() - cached[0] < 6 * 3600:
        return cached[1]
    if not alpaca_client:
        return True
    try:
        # JSON grezzo come per GET /assets: i modelli di alpaca-py rifiutano i valori nuovi degli elenchi di Alpaca
        ok = bool((alpaca_client.get(f"/assets/{to_alpaca_symbol(yf_symbol)}") or {}).get("tradable"))
    except Exception as e:
        if "not found" not in str(e).lower() and "404" not in str(e):
            return True
        ok = False
    _tradable_cache[key] = (time.time(), ok)
    return ok


DRAWDOWN_CACHE_SEC = 60
_drawdown_cache = {"ts": 0.0, "value": None}


def current_drawdown(max_age_sec=DRAWDOWN_CACHE_SEC):
    """(perdita del giorno in % <= 0, acquisti bloccati) con la formula del Drawdown Controller (cache 60 s).

    Riferimento: massimo tra chiusura precedente e picco intraday di Alpaca; bloccato oltre DAILY_DRAWDOWN_LIMIT
    o finché dura il blocco di 24 ore salvato in boardroom_state.json. Usato dal Comitato Rischi e dall'Agente #3.
    """
    now = time.time()
    cached = _drawdown_cache["value"]
    if cached is not None and now - _drawdown_cache["ts"] < max_age_sec:
        return cached
    dd = cached[0] if cached else 0.0
    if alpaca_client:
        try:
            acc = alpaca_client.get_account()
            equity, last = float(acc.equity), float(acc.last_equity or 0)
            peak = max([x for x in (last, _intraday_equity_peak(), equity) if x] or [0.0])
            dd = round((equity / peak - 1) * 100, 2) if peak else 0.0
        except Exception:
            pass
    block_until = float(load_state().get("drawdown", {}).get("block_until", 0))
    value = (dd, dd <= DAILY_DRAWDOWN_LIMIT or now < block_until)
    _drawdown_cache.update(ts=now, value=value)
    return value


def _review_context(macro):
    dd, blocked = current_drawdown()
    ctx = {"drawdown_pct": dd, "drawdown_blocked": blocked, "market_open": True, "macro": macro,
           "stats": win_rates(read_json_file(TRADE_HISTORY_PATH, []))}
    if alpaca_client:
        ctx["market_open"] = is_market_open(log=lambda m: None)
    return ctx


def _fmt_pct(value):
    """Percentuale con segno, o "n/d" se il dato manca (es. VWAP all'apertura, con la prima candela a volume zero)."""
    return "n/d" if value is None else f"{value:+.2f}%"


def risk_committee(pitch, ctx, fng):
    """Tier 3: i 3 gatekeeper valutano la scheda in parallelo; un solo veto basta per respingerla."""
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(gate_technical_liquidity, pitch),
                   pool.submit(gate_sentiment_compliance, pitch, fng),
                   pool.submit(gate_risk_atr, pitch, ctx)]
        gates = [f.result() for f in futures]
    score = pitch["score"]
    from_pipeline = pitch.get("origin") == PIPELINE_ORIGIN
    if from_pipeline:
        # Schede dallo Stage 3: la decisione è di Agente #3 + Agente #5 (gate quant sotto); il gate tecnico
        # resta informativo, tranne le trappole anti-inseguimento (RSI estremo, movimento già esteso)
        for g in gates:
            if g["agent"] == "Technical & Liquidity" and g["veto"]:
                hard = [x for x in g["reason"].split("; ") if x.startswith(("trappola RSI", "movimento già esteso"))]
                g["advisory"] = g["reason"]
                g["veto"], g["reason"] = bool(hard), "; ".join(hard) or f"informativo per schede della pipeline ({g['reason']})"
    st = ctx["stats"].get(normalize_symbol(pitch["symbol"]))
    audit_note = "nessuno storico"
    if st:
        audit_note = f"win rate {st['win_rate']:.0f}% su {st['trades']} trade"
        if st["trades"] >= AUDIT_MIN_TRADES and st["win_rate"] < AUDIT_LOW_WINRATE:
            score = max(0, score - AUDIT_PENALTY)
            audit_note += f" → score -{AUDIT_PENALTY}"
    quant_gate = gate_quant_ensemble(pitch)
    gates.append(quant_gate)
    vetoes = [f"{g['agent']}: {g['reason']}" for g in gates if g["veto"]]
    # Il Fusion Engine decide: sopra la soglia d'ingresso lo score tecnico dello Scout non serve più
    ensemble_ok = (quant_gate.get("ensemble_score") or 0) >= PIPELINE_BUY_SCORE
    threshold = pitch.get("pitch_threshold", SCORE_BUY)
    if score <= threshold and not ensemble_ok:
        vetoes.append(f"Auditor: score {score} non superiore a {threshold} ({audit_note})")
    stop = next(g["stop_pct"] for g in gates if g["agent"] == "Risk & ATR")
    package = None
    if not vetoes:
        price = pitch["ind"]["price"]
        package = {"entry_price": round(price, 6), "stop_pct": stop,
                   "target_price": round(price * (1 + TARGET_RISK_REWARD * abs(stop) / 100), 6),
                   "trade_class": quant_gate.get("trade_class"), "horizon": quant_gate.get("horizon"),
                   "buy_thesis": quant_gate.get("buy_thesis"),
                   "reason": f"{pitch['sector']}: {', '.join(pitch['anomalies'])}; MTF {pitch['mtf_aligned']}/3, "
                             f"RVOL {pitch['rvol']}x, VWAP {_fmt_pct(pitch.get('vwap_dist_pct'))}, stop {stop:.1f}% (ATR)"}
    return {"approved": not vetoes, "gates": gates, "vetoes": vetoes, "score": score, "audit": audit_note,
            "ensemble": quant_gate.get("ensemble_score"), "trade_class": quant_gate.get("trade_class"),
            "package": package, "elapsed_ms": round((time.perf_counter() - started) * 1000, 1)}


# ---------------------------------------------------------------- ciclo dello sciame
def swarm_baskets(market_open=True, include=None):
    """Tutti i panieri con i loro ticker, sempre (anche a mercato chiuso).

    `include` limita il calcolo ai panieri indicati (evita di interrogare lo screener dinamico se non serve).
    """
    baskets = []
    for name, tickers in desk_universe():
        if include is not None and name not in include:
            baskets.append((name, [] if tickers is None else tickers))
            continue
        if tickers is None:
            tickers = dynamic_volume_spikes()
        baskets.append((name, tickers))
    return baskets


# ---------------------------------------------------------------- universo dinamico
DYNAMIC_UNIVERSE = os.getenv("BOT_DYNAMIC_UNIVERSE", "1").strip().lower() not in _FALSE
UNIVERSE_CHUNK_SIZE = 100            # ticker per giro dello sciame (rotazione continua sull'universo)
UNIVERSE_RESULT_TTL_SEC = 20 * 60    # i risultati restano nei canali aggregati finché il giro completo non li rinnova
_screener_ref = {"obj": None, "last_line": None}


def universe_screener():
    if _screener_ref["obj"] is None:
        from scouts.universe_screener import DynamicUniverseScreener
        _screener_ref["obj"] = DynamicUniverseScreener(os.path.join(DATA_DIR, "universe_cache.json"), alpaca_client,
                                                       (ALPACA_KEY, ALPACA_SECRET))
    return _screener_ref["obj"]


def universe_chunk(market_open, log=print):
    """Blocco successivo dell'universo dinamico: (baskets, tickers in ordine, negoziabilità, info) o None."""
    release_memory()        # libera i dati del blocco precedente prima di scaricare il successivo
    screener = universe_screener()
    snap = screener.refresh()
    preparing = not market_open and get_config()["closed_market_mode"] == "preparazione"
    listed = screener.tickers(snap, market_open, include_stocks=preparing)
    universe = [u for u in listed if not yf_missing(u[0])]
    if not universe:
        return None
    chunk, k, n = screener.next_chunk(universe, UNIVERSE_CHUNK_SIZE)
    in_chunk = {t for t, _, _ in chunk}
    # La watchlist dell'utente viene scansionata a ogni giro, non solo quando arriva il suo blocco
    # (solo se negoziabile su Alpaca: gli Scout lavorano esclusivamente su asset con ordini abilitati)
    for t in get_config()["watchlist"]:
        if t not in in_chunk and (market_open or preparing or is_crypto(t)) and is_tradable(t):
            chunk.append((t, "Watchlist", True))
            in_chunk.add(t)
    # All'apertura le azioni preparate a mercato chiuso entrano subito, prima di aspettare il loro blocco
    if market_open:
        for t in opening_candidates():
            if t not in in_chunk and is_tradable(t):
                chunk.insert(0, (t, "Pronti per l'apertura", True))
                in_chunk.add(t)
    groups = {}
    for t, src, _ in chunk:
        groups.setdefault(src, []).append(t)
    info = {"stocks": len(snap["stocks"]), "crypto": len(snap["crypto"]), "total": len(universe),
            "chunk": k, "chunks": n, "cycles": screener.cycles, "scanned": len(chunk),
            "crypto_tradable": sum(1 for c in snap["crypto"] if c["tradable"]), "no_data": len(listed) - len(universe),
            "index": {t: i + 1 for i, (t, _, _) in enumerate(universe)}}
    line = (f"🌐 [ALPACAN ACTIVE] Scansione limitata ai soli asset con esecuzione ordini abilitata · "
            f"{info['stocks'] if market_open or preparing else 0} Titoli USA + {info['crypto_tradable']} Crypto · "
            f"{QUANT_SWARM_SIZE} Scout su {info['total']} Ticker{'' if market_open else (' (mercato USA chiuso: crypto 24/7 + preparazione azioni)' if preparing else ' (mercato USA chiuso: solo crypto 24/7)')}")
    if k == 1 or _screener_ref["last_line"] != line:
        log(line)
        errors = [f"{name}: {v['error']}" for name, v in snap["sources"].items() if v.get("error")]
        if errors:
            log(f"⚠️ [UNIVERSE SCREENER] Fonti con errori (uso l'ultimo elenco valido): {'; '.join(errors)}")
        _screener_ref["last_line"] = line
    return list(groups.items()), [t for t, _, _ in chunk], {t: tr for t, _, tr in chunk}, info


RUNTIME_CACHE_MAX = 1500          # voci massime per cache per simbolo (universo dinamico: 1000+ ticker)


def _prune_cache(cache, ttl_sec, ts=lambda v: v[0], max_items=RUNTIME_CACHE_MAX):
    """Rimuove le voci più vecchie di ttl_sec e, oltre max_items, le più vecchie in assoluto."""
    now = time.time()
    for k, v in list(cache.items()):
        if now - ts(v) > ttl_sec:
            cache.pop(k, None)
    if len(cache) > max_items:
        for k, _ in sorted(list(cache.items()), key=lambda kv: ts(kv[1]))[:len(cache) - max_items]:
            cache.pop(k, None)


def prune_runtime_caches():
    """Tetto alle cache in memoria per simbolo: senza, crescerebbero con ogni ticker visto dallo sciame."""
    _prune_cache(_tradable_cache, 6 * 3600)
    _prune_cache(_earnings_cache, 6 * 3600)
    _prune_cache(_news_cache, NEWS_CACHE_SEC)
    _prune_cache(_yf_missing, YF_MISSING_TTL_SEC, ts=lambda v: v[1])
    with _guardian_cache_lock:
        _prune_cache(_guardian_cache["atr"], GUARDIAN_ATR_TTL_SEC)
        # Il picco delle posizioni aperte viene riletto ogni 15 minuti (ts aggiornato): restano solo quelle vive
        _prune_cache(_guardian_cache["peak"], 6 * 3600, ts=lambda v: v["ts"])
        _prune_cache(_guardian_cache["ofi"], 6 * 3600, ts=lambda v: v["ts"])
        _prune_cache(_guardian_cache["trend"], 6 * 3600)


def _prepare_for_opening(r):
    """Azione esaminata a mercato chiuso: se il Fusion Engine darebbe BUY con il Guardian d'accordo e lo score
    tecnico basta, va nella lista "pronti per l'apertura" (nessun ordine fuori orario)."""
    if get_config()["closed_market_mode"] != "preparazione" or not r.get("tradable", True):
        return
    q = quant_rationale(r["symbol"], max_age_sec=120)
    if (q and q["agent_05_cio"]["decision"] == "BUY" and (q["agent_06_guardian"] or {}).get("approved")
            and r["score"] >= PIPELINE_MIN_TA_SCORE):
        remember_opening_candidate(r["symbol"], q["agent_05_cio"]["score"])
        agent_say("Pipeline", f"{r['symbol']} → BUY dallo Stage 3 a mercato chiuso (ensemble {q['agent_05_cio']['score']}): "
                              "in lista per l'apertura, nessun ordine fuori orario", "info")


def run_scout_swarm(held_keys=(), pending=(), log=print, on_approved=None, rotate=False, exposure_usd=None,
                    positions_count=None):
    """Tier 1 -> 2 -> 3: scansione parallela, schede all'Orchestrator, revisione immediata.

    rotate=True: un solo paniere per chiamata, a rotazione (scansione continua, feed sempre attivo);
    rotate=False: tutti i panieri insieme.
    """
    reg = run_orchestrator_service(log=log)
    prune_runtime_caches()
    market_open = is_us_market_open()
    tradable, uinfo = {}, None
    if DYNAMIC_UNIVERSE and rotate:
        try:
            dyn = universe_chunk(market_open, log=log)
        except Exception as e:
            dyn = None
            log(f"⚠️ [UNIVERSE SCREENER] Errore ({type(e).__name__}: {e}): uso i panieri statici.")
        if dyn:
            baskets, tickers, tradable, uinfo = dyn
            all_baskets, names = baskets, [n for n, _ in baskets]
            universe = {t: name for name, ts in baskets for t in ts}
            scout_no = {t: uinfo["index"].get(t, 0) for t in tickers}
            quant_engine().watchdog.universe = {k: v for k, v in uinfo.items() if k != "index"}
            agent_say("Chief of Staff", f"🌐 Blocco {uinfo['chunk']}/{uinfo['chunks']} dell'universo dinamico "
                                        f"({uinfo['total']} ticker): {len(tickers)} ticker ai {QUANT_SWARM_SIZE} Scout"
                                        + ("" if market_open else " · mercato USA chiuso: acquisti solo crypto"
                                           + (", azioni in preparazione per l'apertura"
                                              if get_config()["closed_market_mode"] == "preparazione" else "")))
    if not uinfo:
        # Panieri statici: universo dinamico disattivato (BOT_DYNAMIC_UNIVERSE=0) o non disponibile
        if market_open:
            # A. Mercato aperto: round-robin sui 6 panieri classici
            mode_baskets, cursor = [n for n, _ in DESK_BASKETS], "basket_index"
        else:
            # B. Mercato chiuso: focus 24/7 sulle crypto, alternando i 2 sotto-panieri
            mode_baskets, cursor = [n for n, _ in CRYPTO_SUB_BASKETS], "crypto_index"
        names = mode_baskets
        if rotate:
            with _registry_lock:
                reg = load_scout_registry()
                idx = int(reg["radar"].get(cursor, 0)) % len(names)
                reg["radar"][cursor] = (idx + 1) % len(names)
                reg["radar"]["mode"] = "open" if market_open else "closed"
                _save_registry(reg)
            if market_open:
                all_baskets = swarm_baskets(True, include={names[idx]})
            else:
                all_baskets = [(n, list(t)) for n, t in CRYPTO_SUB_BASKETS]
            baskets = [b for b in all_baskets if b[0] == names[idx]]
            if not baskets[0][1]:
                agent_say("Chief of Staff", f"Paniere {names[idx]}: nessun ticker disponibile (screener vuoto), passo al successivo", "muted")
                return None
        else:
            all_baskets = swarm_baskets(True) if market_open else [(n, list(t)) for n, t in CRYPTO_SUB_BASKETS]
            baskets = [b for b in all_baskets if b[1]]
        universe = {t: name for name, tickers in baskets for t in tickers}
        tickers = list(universe)
        scout_no = {t: i + 1 for i, t in enumerate(dict.fromkeys(t for _, ts in all_baskets for t in ts))}
        mode_label = "" if market_open else " · focus crypto 24/7"
        agent_say("Chief of Staff", f"Paniere {', '.join(f'{names.index(n) + 1}/{len(names)} {n}' for n, _ in baskets)}: "
                                    f"{len(tickers)} micro-scout in partenza{mode_label}")
    closed_note = ""

    t_dl = time.perf_counter()
    f15 = _download(tickers, "5d", "15m")
    f1h = _download(tickers, "3mo", "1h", track_missing=bool(uinfo))
    f1d = _daily_frames(tickers + REFERENCE_TICKERS)
    download_s = round(time.perf_counter() - t_dl, 1)
    macro = macro_channel({t: f1d.get(t) for t in REFERENCE_TICKERS})
    fng = crypto_fear_greed()
    pitch_score = scout_pitch_threshold(macro)

    def ref_for(sym):
        return f1d.get("BTC-USD") if is_crypto(sym) else f1d.get("SPY")

    def run_one(sym):
        r = micro_scout(sym, universe[sym], f15.get(sym), f1h.get(sym), f1d.get(sym), ref_for(sym), pitch_score=pitch_score)
        tag = f"Scout #{scout_no.get(sym, 0):02d}"
        if not r:
            if not uinfo:
                agent_say(tag, f"{sym} → dati insufficienti", "muted")
        else:
            if tradable.get(sym, True) is False:
                return None          # non negoziabile su Alpaca: fuori dalla pipeline, nessun log
            monitoring = not market_open and not is_crypto(sym)
            r["tradable"] = True
            if monitoring and r["pitch"]:
                r["pitch"] = False   # mercato chiuso: l'anomalia viene solo segnalata, nessuna scheda
                verdict = "anomalia rilevata · mercato USA chiuso, nessuna scheda (solo monitoraggio)"
            elif monitoring:
                verdict = f"prezzo ${r['ind']['price']:,.2f} · mercato USA chiuso, solo monitoraggio"
            else:
                verdict = ("ANOMALIA → pitch al Chief of Staff" if r["pitch"]
                           else (f"anomalia senza forza (score ≤ {pitch_score})" if r["anomalies"] else "nessuna anomalia"))
            # Universo dinamico (100+ ticker per giro): nel feed solo le anomalie, per non coprire il resto
            if not uinfo or r["anomalies"]:
                agent_say(tag, f"{sym} → score {r['score']} · MTF {r['mtf_aligned']}/3 · RVOL {r['rvol']}x · "
                               f"VWAP {r['vwap_dist_pct']}% · {verdict} ({r['elapsed_ms']}ms CPU)",
                          "alert" if r["pitch"] else "info")
        return r

    t_sc = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, min(SCOUT_MAX_WORKERS, len(tickers)))) as pool:
        results = [r for r in pool.map(run_one, tickers) if r]
    scouts_ms = round((time.perf_counter() - t_sc) * 1000, 1)
    max_scout_ms = max((r["elapsed_ms"] for r in results), default=0)
    apply_trend_rank(results)

    # Sciame di 100 Scout + pipeline a 3 Stage (7 agenti). Le schede dello sciame classico e le posizioni
    # aperte arrivano sempre allo Stage 3; i BUY approvati dallo Stage 3 diventano nuove schede.
    try:
        stream_scouts_to_agents(
            [(scout_no.get(r["symbol"], 0), r["symbol"], f1h.get(r["symbol"])) for r in results],
            macro, fng, held_keys=held_keys, log=log, pending=pending, exposure_usd=exposure_usd,
            positions_count=positions_count,
            force=[r["symbol"] for r in results if r["pitch"] or normalize_symbol(r["symbol"]) in held_keys],
            scout_meta={r["symbol"]: {"rvol": r["rvol"], "score": r["score"], "atr_pct": r.get("atr_pct"),
                                      "trend_score": r.get("trend_score")} for r in results})
        for r in results:
            if not market_open and not is_crypto(r["symbol"]):
                _prepare_for_opening(r)        # mercato chiuso: nessuna scheda, solo la lista per l'apertura
                continue
            if market_open and not is_crypto(r["symbol"]):
                forget_opening_candidate(r["symbol"])   # rivalutato con i prezzi live: esce dalla lista
            if not r.get("tradable", True):
                continue
            q = quant_rationale(r["symbol"], max_age_sec=120)
            # Un'anomalia senza BUY del Fusion Engine non diventa scheda: finirebbe solo in cooldown per 60 minuti
            r["pitch"] = False
            if q and q["agent_05_cio"]["decision"] == "BUY" and r["score"] < PIPELINE_MIN_TA_SCORE:
                agent_say("Pipeline", f"{r['symbol']} → BUY dallo Stage 3 (ensemble {q['agent_05_cio']['score']}) non promosso: "
                                      f"score tecnico {r['score']} < {PIPELINE_MIN_TA_SCORE} (tecnica ribassista)", "muted")
                _audit_safe(pitch_audit().record_review, r["symbol"], "Stage 1", "REJECTED",
                            f"Scartata dallo Stage 1 per score tecnico {r['score']} < {PIPELINE_MIN_TA_SCORE} "
                            f"(BUY dello Stage 3 con ensemble {q['agent_05_cio']['score']} non promosso)",
                            "Stage 1 · filtro score tecnico (#1)", 1, score=r["score"], price=r["ind"]["price"], agents=q)
                continue
            if q and q["agent_05_cio"]["decision"] == "BUY" and (q["agent_06_guardian"] or {}).get("approved"):
                r.update(pitch=True, origin=PIPELINE_ORIGIN,
                         anomalies=r["anomalies"] + [f"Pipeline Quant: ensemble {q['agent_05_cio']['score']}/100"])
                agent_say("Pipeline", f"{r['symbol']} → BUY dallo Stage 3 (ensemble {q['agent_05_cio']['score']}): "
                                      "scheda al Comitato Rischi", "alert")
    except Exception as e:
        log(f"⚠️ [Agenti Quant] Stream degli Scout interrotto: {type(e).__name__}: {e}")

    # Canali aggregati: ultimo risultato di ogni ticker dei panieri ancora attivi
    # (un giro completo dei 6 panieri dura ~2 minuti: si tengono i risultati degli ultimi 6 minuti)
    now_ts = time.time()
    for r in results:
        _last_scout_results[r["symbol"]] = {**r, "_ts": now_ts}
    for sym, r in list(_last_scout_results.items()):
        if now_ts - r["_ts"] > (UNIVERSE_RESULT_TTL_SEC if uinfo else RADAR_INTERVAL_SEC * 3):
            _last_scout_results.pop(sym, None)
    merged = list(_last_scout_results.values())

    channels = {
        "timestamp": now_local().isoformat(timespec="seconds"),
        "macro": macro, "fear_greed": fng,
        "scouts": len(merged), "workers": min(SCOUT_MAX_WORKERS, len(tickers)), "download_s": download_s,
        "scouts_ms": scouts_ms, "max_scout_ms": max_scout_ms, "last_basket": ", ".join(n for n, _ in baskets),
        "mode": (f"Universo dinamico · {uinfo['total']} ticker ({uinfo['stocks']} USA · {uinfo['crypto']} crypto) · "
                 f"blocco {uinfo['chunk']}/{uinfo['chunks']}" + ("" if market_open else " · mercato USA chiuso: acquisti solo crypto"
                 + (" + preparazione azioni" if get_config()["closed_market_mode"] == "preparazione" else ""))
                 if uinfo else "Mercato USA aperto · rotazione 6 panieri" if market_open else "Mercato USA chiuso · focus crypto 24/7"),
        "universe": {k: v for k, v in uinfo.items() if k != "index"} if uinfo else None,
        "baskets": [{"name": n, "tickers": sum(1 for r in merged if r["sector"] == n),
                     "anomalies": sum(1 for r in merged if r["sector"] == n and r["anomalies"]),
                     "current": n in {b for b, _ in baskets}}
                    for n in names],
        "top": sorted(({"symbol": r["symbol"], "sector": r["sector"], "score": r["score"], "mtf": r["mtf_aligned"],
                        "rvol": r["rvol"], "vwap_dist": r["vwap_dist_pct"], "beta": r["beta"], "corr": r["corr"]}
                       for r in merged), key=lambda x: x["score"], reverse=True)[:12],
    }

    # Agents HR: esito dei veti dell'Agente #3 con i prezzi appena scansionati, poi salvataggio del registro
    _audit_safe(pitch_audit().resolve_vetoes, {r["symbol"]: r["ind"]["price"] for r in results})
    _audit_safe(pitch_audit().flush)

    new_pitches, skipped = [], []
    with _registry_lock:
        reg = load_scout_registry()
        active = {normalize_symbol(p["symbol"]) for p in reg["queue"]}
        for r in results:
            if not r["pitch"]:
                continue
            key = normalize_symbol(r["symbol"])
            if key in held_keys or key in pending or key in active:
                continue
            if reg["cooldown"].get(key, 0) > _now_epoch():
                skipped.append(r["symbol"])
                continue
            now = now_local()
            pitch = {**r, "id": uuid.uuid4().hex[:10], "status": SUBMITTED_PITCH,
                     "discovered_at": now.isoformat(timespec="seconds"), "updated_at": now.isoformat(timespec="seconds"),
                     "expires_epoch": _now_epoch() + PROPOSAL_TTL_MIN * 60}
            pitch.pop("pitch", None)
            reg["queue"].append(pitch)
            new_pitches.append(pitch)
            agent_say("Chief of Staff", f"{r['symbol']} registrato SUBMITTED_PITCH (TTL {PROPOSAL_TTL_MIN} min) → Comitato Rischi", "alert")
        reg["queue"] = reg["queue"][-QUEUE_MAX:]
        reg["channels"] = channels
        entry = {"scout_id": SCOUT_ID, "timestamp": channels["timestamp"], "tickers": len(results),
                 "pitches": [p["symbol"] for p in new_pitches]}
        reg["scouts"][SCOUT_ID] = entry
        reg["history"] = (reg["history"] + [entry])[-SCAN_HISTORY_MAX:]
        reg["radar"]["last_scan_epoch"] = _now_epoch()
        _save_registry(reg)

    where = (f"🌐 Blocco {uinfo['chunk']}/{uinfo['chunks']} ({len(tickers)} ticker, {len(results)} con dati)" if uinfo
             else f"{', '.join(n for n, _ in baskets)}{closed_note}")
    log(f"📡 [Sciame] {where}: {len(results)} micro-scout | dati {download_s}s, calcoli {scouts_ms}ms "
        f"(CPU max {max_scout_ms}ms/scout) | VIX {macro['vix']} (soglia anomalie {pitch_score}) | "
        + (f"schede → Chief of Staff: {', '.join(p['symbol'] + ' (' + ', '.join(p['anomalies']) + ')' for p in new_pitches)}"
           if new_pitches else "nessuna nuova anomalia")
        + (f" | in cooldown: {', '.join(skipped)}" if skipped else ""))
    if not new_pitches:
        return channels

    # Tier 3: revisione immediata di tutte le nuove schede
    _transition({p["id"] for p in new_pitches}, UNDER_REVIEW)
    ctx = _review_context(macro)
    with ThreadPoolExecutor(max_workers=min(8, len(new_pitches))) as pool:
        verdicts = dict(zip([p["id"] for p in new_pitches], pool.map(lambda p: risk_committee(p, ctx, fng), new_pitches)))

    approved = []
    with _registry_lock:
        reg = load_scout_registry()
        for p in list(reg["queue"]):
            v = verdicts.get(p["id"])
            if not v:
                continue
            p["review"] = {k: v[k] for k in ("gates", "vetoes", "score", "audit", "elapsed_ms")}
            p["ensemble"] = v.get("ensemble")
            p["trade_class"] = v.get("trade_class")
            p["updated_at"] = now_local().isoformat(timespec="seconds")
            for g in v["gates"]:
                agent_say(g["agent"], f"{p['symbol']} → {'VETO: ' + g['reason'] if g['veto'] else 'ok'} ({g['detail']})",
                          "veto" if g["veto"] else "info")
            if v["approved"]:
                p["status"], p["package"], p["score"] = APPROVED_BY_RISK, v["package"], v["score"]
                # La scheda approvata resta valida un TTL pieno da ora: non scade mentre aspetta il CIO
                p["expires_epoch"] = max(p.get("expires_epoch", 0), _now_epoch() + PROPOSAL_TTL_MIN * 60)
                approved.append(p["symbol"])
                agent_say("Chief of Staff", f"{p['symbol']} → APPROVED_BY_RISK, in attesa del CIO", "ok")
                log(f"🛡️ [Comitato Rischi] {p['symbol']} APPROVATO in {v['elapsed_ms']}ms → CIO "
                    f"(target ${v['package']['target_price']:,.4f}, stop {v['package']['stop_pct']:.1f}%)")
            else:
                reg["cooldown"][normalize_symbol(p["symbol"])] = _now_epoch() + REJECT_COOLDOWN_MIN * 60
                _close(reg, p, REJECTED_BY_RISK, " | ".join(v["vetoes"]))
                agent_say("Chief of Staff", f"{p['symbol']} → REJECTED_BY_RISK, cooldown {REJECT_COOLDOWN_MIN} min", "veto")
                log(f"🛡️ [RISK VETO] {p['symbol']} bocciato per: {' | '.join(v['vetoes'])} "
                    f"(cooldown {REJECT_COOLDOWN_MIN} min, feedback allo sciame)")
        _save_registry(reg)
    if approved and on_approved:
        on_approved()
    return channels


# ---------------------------------------------------------------- Tier 4: CIO
def cio_inbox():
    """Solo le schede APPROVED_BY_RISK ancora valide."""
    reg = run_orchestrator_service(log=lambda m: None)
    return [p for p in reg["queue"] if p["status"] == APPROVED_BY_RISK]


def latest_channels():
    """Canali di intelligence dell'ultimo giro (dalla memoria, sola lettura)."""
    return dict(_registry_view().get("channels") or {})


DESK_CIO_SYSTEM_PROMPT = (
    "Sei il CIO Portfolio Manager di una sala mercati istituzionale che gestisce un conto paper (simulato) Alpaca. "
    "Le tue risposte vengono lette da un programma: rispondi SOLO con un oggetto JSON valido, senza testo prima o dopo. "
    "Scrivi il campo reason in italiano."
)


# Groq gratuito: 8.000 token al minuto per modello, contando anche la risposta massima richiesta (errore 413 oltre).
# Il CIO con IA vede solo le schede migliori, con dettagli accorciati; il CIO quantitativo continua a vederle tutte.
CIO_PROMPT_MAX_PITCHES = 5          # come il massimo di posizioni: oltre non potrebbe comunque comprarle
CIO_PROMPT_TOKEN_BUDGET = 6000      # margine sotto gli 8.000: le notizie usano lo stesso budget al minuto
CIO_LLM_MAX_TOKENS = 1024           # la risposta è un JSON breve; i modelli che ragionano usano parte di questo budget
CIO_GATE_DETAIL_MAX = 160           # caratteri per controllo del Comitato Rischi nel prompt


def estimate_tokens(text):
    """Stima prudente dei token (circa 3 caratteri per token in italiano con numeri e simboli)."""
    return len(text) // 3 + 1


def build_desk_cio_prompt(pitches, holdings, account, channels, cfg):
    """Prompt del CIO con le CIO_PROMPT_MAX_PITCHES schede più forti, ridotte finché il totale sta nel budget di Groq."""
    ranked = sorted(pitches, key=lambda p: p.get("ensemble") or 0, reverse=True)[:CIO_PROMPT_MAX_PITCHES]
    while True:
        prompt = _desk_cio_prompt_text(ranked, holdings, account, channels, cfg)
        used = estimate_tokens(prompt + DESK_CIO_SYSTEM_PROMPT) + CIO_LLM_MAX_TOKENS
        if used <= CIO_PROMPT_TOKEN_BUDGET or len(ranked) <= 1:
            return prompt
        ranked = ranked[:-1]


def _desk_cio_prompt_text(pitches, holdings, account, channels, cfg):
    macro = channels.get("macro") or {}
    idx = ", ".join(f"{s} {v['trend']} (${v['price']:,.2f} vs EMA50 ${v['ema50']:,.2f})"
                    for s, v in (macro.get("indices") or {}).items()) or "N/D"
    fng = channels.get("fear_greed")
    pitch_lines = []
    for p in pitches:
        mtf = ", ".join(f"{tf} {'↑' if v and v['bullish'] else '↓'}{' RSI ' + str(v['rsi']) if v else ''}" for tf, v in p["mtf"].items())
        gates = "; ".join(f"{g['agent']}: {str(g['detail'])[:CIO_GATE_DETAIL_MAX]}" for g in (p.get("review") or {}).get("gates", []))
        pitch_lines.append(
            f"  - {p['symbol']} [{p['sector']}] ENSEMBLE {p.get('ensemble')} ({p.get('trade_class') or 'STANDARD'}), "
            f"score tecnico {p['score']}, anomalie: {', '.join(p['anomalies'])}\n"
            f"      Tesi: {str((p.get('package') or {}).get('buy_thesis') or 'N/D')[:300]}\n"
            f"      MTF: {mtf} | RVOL {p['rvol']}x | VWAP {_fmt_pct(p.get('vwap_dist_pct'))} | beta {p['beta']} corr {p['corr']}\n"
            f"      Comitato: {gates}\n"
            f"      Target ${p['package']['target_price']:,.4f}, stop {p['package']['stop_pct']:.1f}% "
            f"(scade tra {max(0, int((p['expires_epoch'] - _now_epoch()) / 60))} min)")
    hold_lines = [f"  - {h['symbol']}: valore ${h['market_value']:,.0f} ({h['weight_pct']:.1f}% del capitale), "
                  f"PnL {h['pnl_pct']:+.2f}%, tesi {'DEGRADATA' if h.get('degraded') else 'INTATTA'} ({h.get('thesis_note', 'N/D')})"
                  for h in holdings]
    fng_line = f"[4 Sentiment crypto] Fear & Greed {fng['value']} ({fng['label']})\n" if fng else ""
    return (
        "Sei il CIO Portfolio Manager. Analizza SOLO le schede approvate dal Comitato Rischi e decidi autonomamente "
        "la taglia dell'operazione.\n\n"
        f"[1 Macro & Volatilità] VIX {macro.get('vix')}"
        f"{' (CONTRAZIONE DEL RISCHIO)' if macro.get('risk_contraction') else ''} | {idx} | "
        f"regime azioni {macro.get('regime', {}).get('stock')}, crypto {macro.get('regime', {}).get('crypto')}\n"
        + fng_line +
        f"[Conto] Capitale ${account['equity']:,.0f} | esposizione ${account['exposure']:,.0f} | "
        f"liquidità investibile ${account['funds']:,.0f} | esposizione massima {max_exposure_pct(cfg):.0f}% | "
        f"posizioni {len(holdings)}/{RISK_MAX_POSITIONS}\n"
        f"Posizioni aperte:\n{chr(10).join(hold_lines) or '  (nessuna)'}\n"
        f"Schede approvate dal Comitato Rischi (canali 2 multi-timeframe, 3 order flow, 5 correlazioni):\n"
        f"{chr(10).join(pitch_lines) or '  (nessuna)'}\n\n"
        "Regole:\n"
        "- Scegli la scheda migliore. Taglia e stop li calcola il Portfolio Allocator dal budget di rischio: non devi "
        "deciderli.\n"
        f"- La convinzione è l'ENSEMBLE del Fusion Engine (Trend Score corretto da notizie e order flow). Sotto "
        f"{MIN_CONVICTION} rispondi HOLD.\n"
        f"- ROTATE solo per una scheda SUPER_CONVICTION (ensemble >= {SUPER_CONVICTION_SCORE}) e SOLO vendendo una posizione "
        "con tesi DEGRADATA. Mai vendere posizioni con tesi INTATTA, anche se piatte o aperte da tempo.\n"
        "- Non esiste SELL discrezionale: le uscite sono gestite dal Guardian (stop, Target, trailing, trend, uscite anticipate). "
        "HOLD se nessuna scheda merita capitale.\n\n"
        "Restituisci la risposta in formato JSON pulito:\n"
        '{\n  "action": "BUY" | "ROTATE" | "HOLD",\n  "buy_symbol": "TICKER",\n  "sell_symbol": "TICKER",\n'
        '  "conviction_score": 0-100,\n  "reason": "Motivazione che cita i 5 canali di intelligence"\n}\n'
        "Usa i ticker esattamente come scritti sopra e stringa vuota per i campi non usati."
    )


def parse_desk_decision(text):
    base = parse_broker_json(text)
    if not base:
        return None
    match = re.search(r"\{.*\}", text, re.DOTALL)
    data = json.loads(match.group(0)) if match else {}
    base["conviction_score"] = _clean_score(data.get("conviction_score"))
    base["sell_pct"] = _clean_number(data.get("sell_pct"))
    return base


CIO_LLM_TIMEOUT_S = 15     # per chiamata: il mandato del CIO è un JSON con ragionamento, non un giudizio da 2 s
CIO_LLM_BUDGET_S = 30      # budget totale del CIO su tutti i modelli (il ciclo tiene il lock delle vendite)


def ask_desk_cio(prompt, log=print):
    """Interroga il CIO (provider da configurazione, Groq di default). (decisione, motore) o (None, None).

    Groq con timeout di CIO_LLM_TIMEOUT_S per chiamata e budget totale CIO_LLM_BUDGET_S: il limite di 2 s
    dell'Agente #7 vale per le notizie e faceva cadere quasi sempre il CIO sul motore quantitativo di riserva.
    """
    provider = _resolve_provider(get_config()["ai_provider"], log)
    if provider == "quant":
        return None, None
    validate = lambda t: parse_desk_decision(t) is not None
    order = [_ask_groq, _ask_gemini] if provider in ("groq", "hybrid") else [_ask_gemini, _ask_groq]
    keys = {_ask_gemini: GEMINI_KEY, _ask_groq: GROQ_KEY}
    deadline = time.monotonic() + CIO_LLM_BUDGET_S
    for i, fn in enumerate(order):
        if not keys[fn]:
            continue
        if deadline - time.monotonic() < 5:
            log("⚠️ CIO: budget di tempo dell'IA esaurito, decide il motore quantitativo.")
            break
        kwargs = {"system": DESK_CIO_SYSTEM_PROMPT, "validate": validate}
        if fn is _ask_groq:
            kwargs.update(max_tokens=CIO_LLM_MAX_TOKENS, timeout=CIO_LLM_TIMEOUT_S, deadline=deadline)
        text = fn(prompt, log, **kwargs)
        if text:
            return parse_desk_decision(text), _last_model["groq" if fn is _ask_groq else "gemini"]
        if i == 0:
            log(f"🔁 {'Groq' if fn is _ask_groq else 'Gemini'} non ha risposto: provo l'altro motore.")
    return None, None


def pitch_conviction(p):
    """Convinzione di una scheda = Ensemble Score del Fusion Engine (lo score tecnico non può gonfiarla)."""
    return int(round(p.get("ensemble") if p.get("ensemble") is not None else 0))


def quant_desk_cio(pitches, holdings, account):
    """CIO quantitativo: sceglie la scheda con l'Ensemble più alto; la taglia la calcola il Portfolio Allocator."""
    if not pitches:
        return {"action": "HOLD", "buy_symbol": "", "sell_symbol": "", "reason": "[Quant] Nessuna scheda approvata"}
    best = max(pitches, key=pitch_conviction)
    conviction = pitch_conviction(best)
    if conviction < MIN_CONVICTION:
        return {"action": "HOLD", "buy_symbol": "", "sell_symbol": "", "reason": f"[Quant] Convinzione {conviction} < {MIN_CONVICTION}"}
    return {"action": "BUY", "buy_symbol": best["symbol"], "sell_symbol": "", "conviction_score": conviction,
            "reason": f"[Quant] {best['symbol']} scheda più convincente (score {best['score']}, ensemble {best.get('ensemble')})"}


def desk_limits(channels, account, cfg):
    """Limiti di rischio del momento: regime (SPY/VIX), drawdown del conto e tetti della configurazione."""
    macro = channels.get("macro") or {}
    trend = macro.get("trend_up") or {}
    trend_up, vix = bool(trend.get("stock", True)), macro.get("vix")
    if sleeves.enabled(cfg) and risk_limits(trend_up, vix)["regime"] > 0:
        # Tre portafogli (scelta dell'utente, 11/12/2026): niente freno di regime sulla quota dello swing, che può
        # investirla tutta anche con SPY sotto trend o VIX alto. Resta solo il blocco nel panico (sotto trend e VIX >= 30),
        # quando il Guardian vende comunque le posizioni.
        trend_up, vix = True, None
    limits = risk_limits(trend_up, vix, account.get("drawdown_pct") or 0.0)
    limits["gross_pct"] = min(limits["gross_pct"], max_exposure_pct(cfg))
    return limits


def validate_desk_decision(d, pitches, holdings, account, cfg, channels, sold_keys=()):
    """Trasforma la scelta del CIO in un mandato esecutivo: la taglia viene sempre dal Portfolio Allocator.

    - Nessun SELL discrezionale: le uscite sono solo quelle del Guardian (stop, Target, trailing, trend, uscite anticipate).
    - Il CIO sceglie il titolo, non la taglia: allocazione e stop proposti dall'IA vengono ignorati.
    - Budget di rischio esaurito: solo un SUPER_CONVICTION (Ensemble >= 90) può ruotare capitale, e SOLO da posizioni
      con tesi degradata (holdings[i]["degraded"]).
    - Nessuna nuova crypto tra le 22:00 e le 08:00 CET o con BTC sotto trend.
    Restituisce la decisione esecutiva con: buy_amount, allocation_pct effettiva, sell_pct, stop, note.
    """
    hold = lambda why: {"action": "HOLD", "buy_symbol": "", "sell_symbol": "", "reason": why, "notes": []}
    action = (d or {}).get("action", "HOLD")
    pitch_map = {normalize_symbol(p["symbol"]): p for p in pitches}
    hold_map = {normalize_symbol(h["yf_symbol"]): h for h in holdings if normalize_symbol(h["symbol"]) not in sold_keys}

    if action == "HOLD":
        return {**d, "notes": []}
    if action == "SELL":
        return hold(f"SELL discrezionale su {d.get('sell_symbol') or '?'} ignorato: le uscite sono solo quelle del Guardian "
                    "(nessun time-stop, nessuna chiusura di tesi valide)")

    pitch = pitch_map.get(normalize_symbol(d.get("buy_symbol", "")))
    if not pitch:
        return hold(f"{action} scartato: {d.get('buy_symbol') or '?'} non è una scheda APPROVED_BY_RISK")
    crypto = is_crypto(pitch["symbol"])
    if core_alloc.is_core(pitch["symbol"]) and float(cfg.get("core_spy_pct") or 0) > 0:
        return hold(f"{pitch['symbol']} è gestito dal core del portafoglio: il bot non lo compra")
    if is_tactical_symbol(pitch["symbol"]) and tactical_pct(cfg) > 0:
        return hold(f"{pitch['symbol']} è riservato al capitale tattico (day-trading / panico): lo swing non lo compra")
    if crypto and crypto_night_blocked():
        return hold(f"{pitch['symbol']}: blocco crypto overnight (22:00-08:00 CET), nessuna nuova apertura")
    if crypto and not ((channels.get("macro") or {}).get("trend_up") or {}).get("crypto", True):
        return hold(f"{pitch['symbol']}: BTC sotto trend, nessuna nuova apertura crypto")
    # La convinzione è l'Ensemble del Fusion Engine: il CIO non può alzarla
    ensemble = pitch_conviction(pitch)
    conviction = min(d.get("conviction_score") if d.get("conviction_score") is not None else ensemble, ensemble)
    if conviction < MIN_CONVICTION:
        return hold(f"Convinzione {conviction} sotto {MIN_CONVICTION}: nessuna operazione su {pitch['symbol']}")
    super_conviction = conviction >= SUPER_CONVICTION_SCORE
    stop = clamp_stop_pct(pitch["package"]["stop_pct"])
    limits = desk_limits(channels, account, cfg)
    open_risk = sum(h.get("open_risk") or 0.0 for h in hold_map.values())
    crypto_exposure = sum(abs(h["market_value"]) for h in hold_map.values() if is_crypto(h["yf_symbol"]))
    funds = account["funds_crypto"] if crypto else account["funds"]
    # Acquisti già inviati ma non ancora eseguiti contano come posizioni: senza, due cicli ravvicinati superavano il limite
    # (24/11/2026: 6 posizioni su 5, poi ogni nuovo acquisto bloccato per due settimane)
    positions_now = len(hold_map) + int(account.get("pending_positions") or 0)
    sized = size_trade(account["equity"], account["exposure"], funds, open_risk, positions_now, limits, abs(stop), rank=pitch.get("trend_rank"), crypto=crypto,
                       crypto_exposure=crypto_exposure)
    notes = [f"regime {limits['regime']:.2f}, drawdown x{limits['drawdown_scale']:.2f}, rischio aperto "
             f"{open_risk / account['equity'] * 100 if account['equity'] else 0:.2f}%/{limits['heat_pct']:.2f}%"]
    out = {**d, "action": "BUY", "buy_symbol": pitch["symbol"], "conviction_score": conviction, "dynamic_stop_loss_pct": stop,
           "notes": notes, "sell_symbol": "", "sell_pct": None, "trade_class": "SUPER_CONVICTION" if super_conviction else "STANDARD",
           "horizon": pitch.get("package", {}).get("horizon")}
    amount = min(sized["amount"], account["equity"] * cfg["max_allocation_pct"] / 100)
    if amount > 0:
        out.update(buy_amount=amount, target_amount=amount, allocation_pct=round(amount / account["equity"] * 100, 2))
        notes.append(sized["reason"])
        return out

    degraded = sorted((h for h in hold_map.values() if h.get("degraded")), key=lambda h: h["pnl_pct"])
    if super_conviction and degraded:
        h = next((x for x in degraded if normalize_symbol(x["yf_symbol"]) == normalize_symbol(d.get("sell_symbol") or "")),
                 degraded[0])
        amount = min(abs(h["market_value"]), account["equity"] * MAX_POSITION_PCT / 100, account["equity"] * cfg["max_allocation_pct"] / 100)
        notes.append(f"rotazione da {h['yf_symbol']}: tesi degradata ({h.get('thesis_note')})")
        out.update(action="ROTATE", sell_symbol=h["yf_symbol"], sell_pct=100, buy_amount=round(amount, 2), target_amount=round(amount, 2),
                   allocation_pct=round(amount / account["equity"] * 100, 2))
        return out
    return hold(f"{pitch['symbol']} (ensemble {conviction}): {sized['reason']}")


def account_after_buy(account, holdings, final, stop_pct_value):
    """Aggiorna conto e posizioni dopo un acquisto inviato: il mandato successivo dello stesso ciclo li vede già."""
    amount = final["buy_amount"]
    account.update(exposure=account["exposure"] + amount, funds=max(0.0, account["funds"] - amount),
                   funds_crypto=max(0.0, account["funds_crypto"] - amount))
    holdings.append({"symbol": final["buy_symbol"], "yf_symbol": final["buy_symbol"], "market_value": amount,
                     "weight_pct": final["allocation_pct"], "pnl_pct": 0.0, "score": None, "status": "OK", "degraded": False,
                     "thesis_note": "appena acquistata", "open_risk": amount * abs(stop_pct_value) / 100})


def close_position_pct(alpaca_symbol, pct):
    """Vendita parziale o totale di una posizione."""
    if pct >= 100:
        return alpaca_client.close_position(alpaca_symbol)
    from alpaca.trading.requests import ClosePositionRequest
    return alpaca_client.close_position(alpaca_symbol, close_options=ClosePositionRequest(percentage=str(int(pct))))


# ---------------------------------------------------------------- dopo il CIO / dashboard
def record_cio_outcome(selected_symbol, executed, decision_text, details=None):
    """La scheda acquistata diventa EXECUTED; le altre restano in coda fino al TTL con una nota.

    details: mandato del CIO (convinzione, allocazione, importo, motivazione) salvato nel registro di audit.
    """
    selected = normalize_symbol(selected_symbol) if selected_symbol else None
    with _registry_lock:
        reg = load_scout_registry()
        for p in list(reg["queue"]):
            if p["status"] != APPROVED_BY_RISK:
                continue
            if selected and normalize_symbol(p["symbol"]) == selected:
                if executed:
                    p["cio_details"] = details or {}
                    _close(reg, p, EXECUTED, f"eseguita dal CIO: {decision_text}")
                else:
                    p["cio_note"] = "selezionata dal CIO, ordine non eseguito (Advisor o ciclo di avvio)"
            else:
                p["cio_note"] = f"non selezionata dal CIO ({decision_text})"
        _save_registry(reg)


def radar_snapshot():
    """Canali di intelligence, coda delle schede, veti e cooldown per la dashboard (dalla memoria, senza copie)."""
    reg = _registry_view()
    now = _now_epoch()

    def item(p):
        review = p.get("review") or {}
        return {
            "symbol": p["symbol"], "sector": p.get("sector"), "status": p["status"], "score": p.get("score"),
            "anomalies": p.get("anomalies", []), "package": p.get("package"),
            "mtf_aligned": p.get("mtf_aligned"), "rvol": p.get("rvol"), "vwap_dist_pct": p.get("vwap_dist_pct"),
            "beta": p.get("beta"), "gates": review.get("gates", []), "vetoes": review.get("vetoes", []),
            "review_ms": review.get("elapsed_ms"), "note": p.get("note") or p.get("cio_note", ""),
            "discovered_at": p.get("discovered_at"), "updated_at": p.get("updated_at"),
            "ttl_seconds": max(0, int(p.get("expires_epoch", now) - now)) if p["status"] in ACTIVE_STATES else None,
        }

    return {
        "channels": reg.get("channels", {}),
        "pulse": reg["radar"].get("pulse") if not is_us_market_open() else None,
        "ttl_minutes": PROPOSAL_TTL_MIN,
        "next_scan_in": max(0, int(reg["radar"].get("last_scan_epoch", now) + RADAR_INTERVAL_SEC - now)),
        "queue": [item(p) for p in reg["queue"]],
        "recent": [item(p) for p in reg["recent"][:12]],
        "cooldown": [{"symbol": s, "minutes": int((u - now) / 60) + 1} for s, u in reg["cooldown"].items() if u > now],
    }


_PROCESS_START = time.time()


def _reason_key(reason):
    """Motivo di bocciatura raggruppabile: senza il prefisso dello stadio e con i numeri sostituiti da #."""
    r = re.sub(r"^(Scartata dallo Stage \d \([^)]*\)|Bocciata da .*? per|Agente #5)\s*:\s*", "", str(reason or ""))
    return re.sub(r"[-+]?\d+(?:[.,]\d+)?", "#", r).strip()[:110]


def _ago(epoch, now):
    if not epoch:
        return None
    m = int((now - epoch) / 60)
    return f"{m} min fa" if m < 120 else f"{m // 60} h {m % 60:02d} min fa"


def pipeline_diagnosis(window_sec=5 * 3600, eval_window_sec=3600):
    """Perché al CIO arrivano (o non arrivano) schede: imbuto della pipeline, motivi di scarto, collo di bottiglia.

    Solo dati già in memoria (registro, audit, ultime valutazioni): nessuna chiamata di rete, risposta immediata.
    """
    now = time.time()
    reg = _registry_view()
    radar = reg.get("radar") or {}
    out = {"last_scan": _ago(float(radar.get("last_scan_epoch") or 0), now)}

    # Ultima scheda arrivata al CIO (APPROVED_BY_RISK, eseguita o scaduta dopo l'approvazione)
    to_cio = [p for p in list(reg.get("queue") or []) + list(reg.get("recent") or [])
              if p.get("status") in (APPROVED_BY_RISK, EXECUTED) or (p.get("status") == EXPIRED and p.get("package"))]
    last = max(to_cio, key=lambda p: p.get("updated_at") or "", default=None)
    out["last_to_cio"] = (f"{last['symbol']} {last['status']} alle {str(last.get('updated_at'))[11:16]} "
                          f"del {str(last.get('updated_at'))[:10]}") if last else None
    out["waiting_cio"] = [p["symbol"] for p in reg.get("queue") or [] if p.get("status") == APPROVED_BY_RISK]
    hist = [h for h in reg.get("history") or []]
    out["scans_recent"] = len(hist)
    out["pitches_recent"] = sum(len(h.get("pitches") or []) for h in hist)

    # Bocciature delle ultime 5 ore per stadio, con i motivi più frequenti
    stages, total = {}, 0
    try:
        rows = pitch_audit().rejected(limit=5000)["rows"]
    except Exception:
        rows = []
    for r in rows:
        if now - float(r.get("ts") or 0) > window_sec:
            continue
        st = stages.setdefault(r["stage"], {"count": 0, "reasons": {}})
        st["count"] += 1
        # Raggruppati per tipo di motivo (numeri esclusi); come etichetta un esempio reale, il più recente
        k = _reason_key(r.get("reason"))
        n, example = st["reasons"].get(k, (0, None))
        st["reasons"][k] = (n + 1, example or re.sub(r"^(Scartata dallo Stage \d \([^)]*\)|Bocciata da .*? per)\s*:\s*",
                                                     "", str(r.get("reason") or ""))[:110])
        total += 1
    out["rejected_total"] = total
    out["rejected_by_stage"] = {k: {"count": v["count"],
                                    "top": [(ex, n) for n, ex in sorted(v["reasons"].values(), key=lambda x: -x[0])[:3]]}
                                for k, v in stages.items()}

    # Esiti dello Stage 3 nell'ultima ora (posizioni aperte escluse) e stato delle notizie
    core = _quant_engine_ref["core"]
    decisions, news_status, best = {}, {}, []
    if core is not None:
        held = set((core.portfolio_context or {}).get("held") or ())
        with core._eval_lock:
            evals = list(core.latest_evaluations.items())
        for key, ev in evals:
            if now - ev["evaluated_at"] > eval_window_sec or key in held:
                continue
            cio = ev["cio_result"]
            d = str(cio.get("veto") or cio.get("final_decision") or "?")
            decisions[d] = decisions.get(d, 0) + 1
            ns = (ev.get("stage_info", {}).get("news") or {}).get("status") or "N/D"
            news_status[ns] = news_status.get(ns, 0) + 1
            best.append((cio.get("cio_ensemble_score") or 0, ev["symbol"], d))
        wd = core.watchdog
        with wd._lock:
            out["funnel_since_start"] = dict(wd.stage_counts)
            out["groq_news"] = dict(wd.llm_stats)
    out["stage3_decisions_1h"] = decisions
    out["news_status_1h"] = news_status
    out["best_ensemble_1h"] = [f"{sym} {sc:.1f} ({d})" for sc, sym, d in sorted(best, reverse=True)[:5]]

    # Collo di bottiglia: il primo stadio dove il flusso si ferma
    buys = decisions.get("BUY", 0)
    rej = {k: v["count"] for k, v in out["rejected_by_stage"].items()}
    bottleneck = []
    if out["waiting_cio"]:
        bottleneck.append(f"ci sono schede già approvate in attesa del CIO: {', '.join(out['waiting_cio'])}")
    elif not out["last_scan"]:
        bottleneck.append("lo sciame non ha ancora completato una scansione (bot appena avviato o in pausa)")
    elif buys == 0:
        top = out["best_ensemble_1h"][0] if out["best_ensemble_1h"] else None
        bottleneck.append(f"nell'ultima ora nessun ticker ha ottenuto BUY dallo Stage 3 (serve Ensemble >= "
                          f"{PIPELINE_BUY_SCORE:.0f})" + (f"; il migliore è stato {top}" if top else
                                                          "; nessun ticker è arrivato allo Stage 3"))
        for stage in ("Stage 2", "Stage 3"):
            if rej.get(stage):
                reason, n = out["rejected_by_stage"][stage]["top"][0]
                bottleneck.append(f"{stage}: {rej[stage]} scarti in 5h, soprattutto '{reason}' ({n})")
    elif rej.get("Comitato Rischi"):
        reason, n = out["rejected_by_stage"]["Comitato Rischi"]["top"][0]
        bottleneck.append(f"lo Stage 3 dà BUY ({buys} nell'ultima ora) ma il Comitato Rischi le boccia: "
                          f"soprattutto '{reason}' ({n})")
    elif rej.get("Stage 1"):
        bottleneck.append("lo Stage 3 dà BUY ma le schede non vengono promosse (score tecnico basso o cooldown)")
    news_bad = sum(v for k, v in news_status.items() if k in ("NO_NEWS", "STALE"))
    if decisions and news_bad >= max(1, sum(news_status.values()) // 2):
        bottleneck.append(f"{news_bad} valutazioni su {sum(news_status.values())} senza notizie fresche (< 30 min): "
                          "senza catalizzatore il News Score resta neutro (50) e decide il Trend Score")
    out["bottleneck"] = bottleneck
    return out


def _chop_health():
    """Telemetria dell'Agente #7 per la pagella (senza azzerare i contatori della riga di audit)."""
    core = _quant_engine_ref["core"]
    if not core:
        return {}
    wd, now = core.watchdog, time.time()
    with wd._lock:
        lat = {s: (sum(v) / len(v) if v else None) for s, v in wd.latencies.items()}
        stale = sorted(m for m, ts in wd.heartbeats.items() if m in ("Scout", "Pipeline") and now - ts > wd.module_silence_s)
        heals = len(wd.heals)
    return {"latency_ms": lat, "restarts": core.swarm.restarts, "heals": heals, "stale": stale,
            "uptime_s": now - _PROCESS_START}


def audit_board(held_symbols=(), stage=None, limit=300):
    """📜 Audit Agenti & Revisioni: bocciate (5h), approvate/eseguite (permanenti) e pagella dei 7 Agenti."""
    audit = pitch_audit()
    held = {normalize_symbol(h) for h in held_symbols}

    def fallback_votes(symbol, _ts):
        return ((last_entry_execution(symbol) or {}).get("rationale") or {}).get("agents")

    executed = audit.executed_history()
    for e in executed:
        e["in_portfolio"] = normalize_symbol(e["symbol"]) in held
    # Posizioni aperte prima del registro di audit: report dal registro operazioni (executions.db)
    missing = held - {normalize_symbol(e["symbol"]) for e in executed}
    journal = list_executions(limit=500) if missing else []   # una sola lettura del registro, non una per posizione
    for key in missing:
        entry = next((x for x in journal if x["side"] == "BUY" and normalize_symbol(x["symbol"]) == key), None)
        if entry:
            r = entry.get("rationale") or {}
            executed.append({"symbol": entry["symbol"], "ts": 0, "time": entry["timestamp"], "in_portfolio": True,
                             "decision": f"{entry['operation']} · {entry.get('note') or ''}", "agents": r.get("agents") or {},
                             "cio": {**(r.get("desk_cio") or {}), "amount": entry.get("notional")},
                             "package": r.get("risk_package"), "risk_gates": [], "anomalies": [],
                             "origin": "registro operazioni"})
    executed.sort(key=lambda e: (not e["in_portfolio"], -e["ts"]))
    return {"rejected": audit.rejected(limit=limit, stage=stage), "executed": executed,
            "scorecard": audit.scorecard(read_json_file(TRADE_HISTORY_PATH, []), _chop_health(), fallback_votes)}


# ===========================================================================
# P&L del conto
# ===========================================================================
_initial_capital_cache = {"ts": 0.0, "value": None}


def initial_capital():
    """Capitale iniziale del conto: BOT_INITIAL_CAPITAL, altrimenti base_value dello storico Alpaca (cache 1h)."""
    env = os.getenv("BOT_INITIAL_CAPITAL")
    if env:
        try:
            return float(env)
        except ValueError:
            pass
    if time.time() - _initial_capital_cache["ts"] < 3600 and _initial_capital_cache["value"]:
        return _initial_capital_cache["value"]
    if not alpaca_client:
        return None
    try:
        from alpaca.trading.requests import GetPortfolioHistoryRequest
        hist = alpaca_client.get_portfolio_history(GetPortfolioHistoryRequest(period="all", timeframe="1D"))
        value = float(hist.base_value) if hist.base_value else None
    except Exception:
        value = None
    _initial_capital_cache.update(ts=time.time(), value=value)
    return value


def pnl_summary(equity, last_equity):
    """P&L netto dall'inizio e P&L del giorno, in $ e %."""
    base = initial_capital()
    out = {"initial_capital": base, "net_pnl_usd": None, "net_pnl_pct": None,
           "daily_pnl_usd": None, "daily_pnl_pct": None}
    if base:
        out["net_pnl_usd"] = round(equity - base, 2)
        out["net_pnl_pct"] = round((equity / base - 1) * 100, 3)
    if last_equity:
        out["daily_pnl_usd"] = round(equity - last_equity, 2)
        out["daily_pnl_pct"] = round((equity / last_equity - 1) * 100, 3)
    return out


def performance_stats(trades):
    """Registro delle performance: numero di trade, win rate, PnL realizzato e permanenza media."""
    trades = [t for t in (trades or []) if isinstance(t, dict) and "pnl" in t]
    if not trades:
        return {"trades": 0, "win_rate": None, "pnl": 0.0, "avg_held_min": None, "best": None, "worst": None}
    wins = sum(1 for t in trades if t["pnl"] > 0)
    held = [t["held_min"] for t in trades if t.get("held_min") is not None]
    best = max(trades, key=lambda t: t["pnl"])
    worst = min(trades, key=lambda t: t["pnl"])
    return {
        "trades": len(trades), "win_rate": round(wins / len(trades) * 100, 1),
        "pnl": round(sum(t["pnl"] for t in trades), 2),
        "avg_held_min": round(sum(held) / len(held), 1) if held else None,
        "best": {"symbol": best["symbol"], "pnl": best["pnl"]}, "worst": {"symbol": worst["symbol"], "pnl": worst["pnl"]},
    }



FOREIGN_INDICES = {"^STOXX50E": "Europa (Euro Stoxx 50)", "^GDAXI": "Germania (DAX)", "^FTSE": "Regno Unito (FTSE 100)",
                   "^N225": "Giappone (Nikkei 225)", "^HSI": "Hong Kong (Hang Seng)"}


def foreign_markets_snapshot():
    """Variazione del giorno delle principali borse estere (solo informazione: Alpaca non le negozia)."""
    out = []
    for sym, df in _daily_frames(list(FOREIGN_INDICES)).items():
        close = df["Close"].dropna() if df is not None and "Close" in df else None
        if close is None or len(close) < 2 or not close.iloc[-2]:
            continue
        out.append({"symbol": sym, "name": FOREIGN_INDICES[sym], "price": round(float(close.iloc[-1]), 2),
                    "change_pct": round((float(close.iloc[-1]) / float(close.iloc[-2]) - 1) * 100, 2)})
    return out


def run_closed_market_pulse(log=print, force=False):
    """Mercato USA chiuso: scansione silenziosa (ogni 15 min) dei 5 panieri azionari/commodities.

    Confronta l'ultimo prezzo pre/post-market con l'ultima chiusura regolare. Nessuna scheda viene creata.
    Scrive nei log solo un riepilogo all'ora, oppure subito se un ticker si muove oltre PULSE_MOVE_ALERT_PCT
    (ogni ticker viene segnalato al massimo una volta per sessione).
    """
    if is_us_market_open():
        return None
    with _registry_lock:
        reg = load_scout_registry()
        radar = reg["radar"]
        if not force and _now_epoch() - float(radar.get("last_pulse_epoch", 0)) < CLOSED_PULSE_SEC:
            return None
        radar["last_pulse_epoch"] = _now_epoch()
        _save_registry(reg)

    tickers = [t for name, ts in swarm_baskets(True) if name != "Crypto High-Vol" for t in ts if not is_crypto(t)]
    tickers = list(dict.fromkeys(tickers))
    intraday = _download(tickers, "5d", "15m", prepost=True)
    daily = _daily_frames(tickers)
    moves = []
    for t in tickers:
        bars, d = intraday.get(t), daily.get(t)
        if bars is None or d is None or not len(bars) or not len(d):
            continue
        last, close = float(bars["Close"].iloc[-1]), float(d["Close"].iloc[-1])
        if close:
            moves.append((t, round((last / close - 1) * 100, 2), last))
    moves.sort(key=lambda m: abs(m[1]), reverse=True)
    try:
        foreign = foreign_markets_snapshot()
    except Exception:
        foreign = []

    with _registry_lock:
        reg = load_scout_registry()
        radar = reg["radar"]
        session = dt.datetime.now(_ET).strftime("%Y-%m-%d")
        if radar.get("pulse_session") != session:
            radar.update(pulse_session=session, pulse_reported=[])
        reported = set(radar.get("pulse_reported", []))
        alerts = [m for m in moves if abs(m[1]) > PULSE_MOVE_ALERT_PCT and m[0] not in reported]
        summary_due = _now_epoch() - float(radar.get("last_pulse_log_epoch", 0)) >= PULSE_SUMMARY_SEC
        if alerts:
            radar["pulse_reported"] = sorted(reported | {m[0] for m in alerts})
        if alerts or summary_due:
            radar["last_pulse_log_epoch"] = _now_epoch()
        radar["pulse"] = {"timestamp": now_local().isoformat(timespec="seconds"), "tickers": len(moves),
                          "top_moves": [{"symbol": t, "move_pct": mv, "price": round(px, 4)} for t, mv, px in moves[:8]],
                          "foreign": foreign}
        _save_registry(reg)

    if alerts:
        text = ", ".join(f"{t} {mv:+.2f}%" for t, mv, _ in alerts)
        log(f"🌙 [Pulse mercati chiusi] Movimento pre/post-market oltre {PULSE_MOVE_ALERT_PCT}%: {text}")
        agent_say("Pulse", f"Pre/post-market oltre {PULSE_MOVE_ALERT_PCT}%: {text} (nessuna scheda: mercato chiuso)", "alert")
    elif summary_due and moves:
        top = ", ".join(f"{t} {mv:+.2f}%" for t, mv, _ in moves[:5])
        log(f"🌙 [Pulse mercati chiusi] {len(moves)} ticker azionari/commodities monitorati, maggiori variazioni: {top}")
        if foreign:
            log("🌍 [Borse estere] " + ", ".join(f"{m['name']} {m['change_pct']:+.2f}%" for m in foreign)
                + " (solo informazione: Alpaca negozia azioni USA e crypto)")
        agent_say("Pulse", f"Riepilogo orario: {len(moves)} ticker monitorati · {top}", "muted")
    return moves


# ===========================================================================
# PONTE SCIAME -> 5 AGENTI QUANTITATIVI (quant_core.py)
#   Ogni Scout converte la propria scansione nel payload standard
#   {"symbol", "df_ohlcv", "order_book", "macro_inputs", "account_balance"} e lo inserisce
#   in una asyncio.Queue consumata da QuantitativeTradingCore.process_scout_stream().
#   Il piano dell'Agente #5 è consultivo: gli ordini restano al CIO del desk (run_trading_cycle),
#   che usa la valutazione dei 5 agenti come rationale delle operazioni.
# ===========================================================================
_quant_lock = threading.Lock()        # un solo ciclo della pipeline a 3 Stage alla volta
_quant_init_lock = threading.Lock()   # solo per la creazione dell'orchestratore: mai tenuto durante un ciclo
_quant_engine_ref = {"core": None}
_balance_cache = {"ts": 0.0, "value": None}


QUANT_SWARM_SIZE = 100
NEWS_CACHE_SEC = 900
NEUTRAL_FEAR_GREED = 50.0   # Fear & Greed neutro: quello di alternative.me vale solo per le crypto
_news_cache = {}


def quant_engine():
    """Istanza unica dell'orchestratore (100 Scout, 7 agenti, CHOP); import pigro: scipy solo quando serve.

    Usa un lock dedicato alla creazione: prima prendeva _quant_lock, tenuto per tutto il ciclo dello sciame, e il
    Guardian (che chiama quant_engine() a ogni giro) restava bloccato anche per decine di secondi.
    """
    core = _quant_engine_ref["core"]
    if core is not None:
        return core
    with _quant_init_lock:
        if _quant_engine_ref["core"] is None:
            from quant_core import QuantitativeTradingCore
            from agents.agent_04_macro import NewsRadar
            radar = NewsRadar(finnhub_key=FINNHUB_KEY, polygon_key=os.getenv("POLYGON_API_KEY"),
                              sec_user_agent=os.getenv("SEC_USER_AGENT"))
            _quant_engine_ref["core"] = QuantitativeTradingCore(portfolio_max_slots=RISK_MAX_POSITIONS, num_workers=4,
                                                                swarm_size=QUANT_SWARM_SIZE, news_radar=radar,
                                                                news_llm=groq_news_llm if GROQ_KEY else None,
                                                                events_provider=events_for_agents)
        return _quant_engine_ref["core"]


def events_for_agents(yf_symbol):
    """Stage 2 · calendario per il blackout dell'Agente #4: trimestrale entro 24h (cache di 15 minuti per ticker).

    I titoli arrivano dal News Radar multi-canale (Finnhub, Polygon, RSS, SEC) valutato da Groq in quant_core.
    """
    cached = _news_cache.get(yf_symbol)
    if cached and time.time() - cached[0] < NEWS_CACHE_SEC:
        return cached[1]
    events = []
    earnings = earnings_within(yf_symbol)
    if earnings:
        # Yahoo fornisce solo il giorno (le trimestrali escono prima dell'apertura o dopo la chiusura):
        # evento di giornata, blackout dal giorno prima al giorno stesso come il veto del Comitato Rischi
        events.append({"date": earnings, "all_day": True, "event_name": f"Trimestrale {yf_symbol}"})
    _news_cache[yf_symbol] = (time.time(), events)
    return events


def equity_drawdown_pct(equity, state):
    """Drawdown del conto dal massimo storico (% <= 0): il massimo è salvato nello stato del boardroom."""
    peak = max(float(state.get(EQUITY_PEAK_KEY) or 0), initial_capital() or 0.0, equity or 0.0)
    state[EQUITY_PEAK_KEY] = peak
    return (equity / peak - 1) * 100 if peak else 0.0


def account_balance_for_agents():
    """Capitale del conto per il sizing dell'Agente #3 (cache 60s; riserva: capitale iniziale o 10.000)."""
    if time.time() - _balance_cache["ts"] < 60 and _balance_cache["value"]:
        return _balance_cache["value"]
    value = None
    if alpaca_client:
        try:
            value = float(alpaca_client.get_account().equity)
        except Exception:
            value = None
    value = value or initial_capital() or 10000.0
    _balance_cache.update(ts=time.time(), value=value)
    return value


def crypto_order_books(yf_symbols, depth=10):
    """Snapshot L2 Alpaca delle crypto ({yf_symbol: {"bids": [[p, s]], "asks": [[p, s]]}}), una sola richiesta."""
    crypto = [s for s in yf_symbols if is_crypto(s)]
    if not crypto:
        return {}
    try:
        from alpaca.data.historical import CryptoHistoricalDataClient
        from alpaca.data.requests import CryptoLatestOrderbookRequest
        client = with_http_timeout(CryptoHistoricalDataClient(ALPACA_KEY, ALPACA_SECRET)
                                   if ALPACA_KEY and ALPACA_SECRET else CryptoHistoricalDataClient())
        books = client.get_crypto_latest_orderbook(CryptoLatestOrderbookRequest(
            symbol_or_symbols=[to_alpaca_symbol(s) for s in crypto]))
    except Exception as e:
        _warn_throttled("orderbook", f"⚠️ [Agenti Quant] Order book Alpaca non disponibile ({e}): OFI stimato dalle barre",
                        print, every=3600)
        return {}
    out = {}
    for s in crypto:
        book = books.get(to_alpaca_symbol(s))
        if book is not None:
            out[s] = {"bids": [[float(q.price), float(q.size)] for q in book.bids[:depth]],
                      "asks": [[float(q.price), float(q.size)] for q in book.asks[:depth]]}
    return out


def stream_scouts_to_agents(scout_frames, macro, fng, held_keys=(), log=print, order_books=None, force=(),
                            pending=(), exposure_usd=None, positions_count=None, scout_meta=None, blocking=True):
    """Sciame di 100 Scout -> asyncio.Queue -> pipeline a 3 Stage (7 agenti). Restituisce il piano dell'Agente #5.

    scout_frames: [(scout_id, yf_symbol, DataFrame 1h di yfinance), ...] (si usano solo le candele chiuse)
    force: simboli da portare comunque fino allo Stage 3 (posizioni aperte e schede proposte dallo sciame classico)
    order_books: snapshot L2 già pronti (None = richiesta ad Alpaca per le crypto).
    blocking=False: se un altro ciclo della pipeline è in corso si rinuncia subito (restituisce None) invece di
    attenderlo; quel ciclo valuta comunque le posizioni aperte (forzate fino allo Stage 3).
    """
    import asyncio
    from quant_core import build_scout_payload
    scout_frames = [(sid, sym, completed_bars(f)) for sid, sym, f in scout_frames if f is not None and len(f)]
    if not scout_frames:
        return []
    engine = quant_engine()
    macro_inputs = {"vix_level": (macro or {}).get("vix") or 16.5,
                    "news_sentiment": 0.0, "central_bank_speech": "", "upcoming_events": []}
    # Il Fear & Greed di alternative.me misura SOLO il mercato crypto: per le azioni l'Agente #4 usa il valore neutro
    crypto_fng = float((fng or {}).get("value", NEUTRAL_FEAR_GREED))
    fng_for = lambda sym: crypto_fng if is_crypto(sym) else NEUTRAL_FEAR_GREED
    books = crypto_order_books([sym for _, sym, _ in scout_frames]) if order_books is None else order_books
    balance = account_balance_for_agents()
    forced = {normalize_symbol(f) for f in force}
    # Agente #3: stop e sizing sull'ATR GIORNALIERO, lo stesso del gate Risk & ATR e del Guardian (cache 1 ora)
    scout_meta = {sym: dict((scout_meta or {}).get(sym) or {}) for _, sym, _ in scout_frames}
    for _, sym, _ in scout_frames:
        if not scout_meta[sym].get("atr_pct"):
            scout_meta[sym]["atr_pct"] = guardian_atr(sym)
    payloads = [build_scout_payload(sym, frame, order_book=books.get(sym),
                                    macro_inputs={**macro_inputs, "fear_greed_index": fng_for(sym)},
                                    account_balance=balance, scout_id=f"{scout_id:02d}",
                                    force_full=normalize_symbol(sym) in forced, scout_meta=scout_meta.get(sym),
                                    is_crypto=is_crypto(sym))
                for scout_id, sym, frame in scout_frames]
    held = {normalize_symbol(h) for h in held_keys}
    exposure_pct = (exposure_usd / balance * 100) if exposure_usd is not None and balance else 0.0
    # Circuit breaker dell'Agente #3: perdita reale del giorno (frazione positiva); con il blocco di 24 ore attivo
    # vale almeno il limite, così l'Agente #3 resta allineato al Drawdown Controller
    dd_pct, dd_blocked = current_drawdown()
    daily_drawdown = max(-dd_pct, MAX_DAILY_DRAWDOWN_PCT if dd_blocked else 0.0) / 100

    if not _quant_lock.acquire(blocking=blocking):
        return None
    cycle_start = time.time()
    try:
        # Agente #6 e slot dell'Agente #5 riflettono le posizioni reali su Alpaca
        engine.portfolio_context = {"held": held, "pending": {normalize_symbol(x) for x in pending},
                                    "exposure_pct": exposure_pct, "daily_drawdown": daily_drawdown,
                                    "positions": positions_count if positions_count is not None else len(held),
                                    "max_exposure_pct": max_exposure_pct(get_config())}
        engine.active_portfolio = {k: engine.active_portfolio.get(k) or {"symbol": k, "side": "BUY", "cio_ensemble_score": 50.0,
                                                                         "strength": 50.0, "details": {}}
                                   for k in held}
        before = dict(engine.watchdog.stage_counts)
        plan = asyncio.run(engine.run_swarm_cycle(payloads))
        after = dict(engine.watchdog.stage_counts)
    finally:
        _quant_lock.release()
    got = {k: after[k] - before.get(k, 0) for k in after}
    agent_say("Pipeline", f"{len(payloads)} ticker · {engine.swarm.active_last_cycle} Scout al lavoro → Stage 1 passano "
                          f"{got['stage1_pass']}/{got['received']} → Stage 2 passano {got['stage2_pass']} → "
                          f"Stage 3 valutati {got['stage3_done']}", "muted" if not got["stage3_done"] else "info")
    for _, sym, frame in scout_frames:
        if normalize_symbol(sym) not in held:
            _audit_safe(_audit_stages, engine, sym, frame, cycle_start, (scout_meta or {}).get(sym))
        r = engine.rationale_for(sym, max_age_sec=120)
        if r:
            cio = r["agent_05_cio"]
            comp, nv = cio.get("components") or {}, r["agent_04_macro"].get("news") or {}
            agent_say("Agente #5 CIO", f"{sym} → ensemble {cio['score']}/100 [{cio.get('trade_class')} · {cio.get('horizon')}] "
                                       f"→ {cio['decision']} (Q {comp.get('quant')} · News {comp.get('news')} "
                                       f"[Groq {nv.get('status')}, impact {nv.get('impact_score')}] · OFI {comp.get('ofi')})",
                      "veto" if str(cio["decision"]).startswith("VETO") else ("ok" if cio["decision"] in ("BUY", "SELL") else "info"))
    if plan:
        log("👑 [Agente #5] Stage 3 approvati: " + ", ".join(
            f"{o['action']} {o['data']['symbol']} {o['data']['cio_result']['final_decision']} "
            f"({o['data']['cio_result']['cio_ensemble_score']})" for o in plan))
    return plan


_STAGE3_VETO_AGENTS = {"VETO RISK": (3, "Agente #3 · Risk"), "VETO MACRO": (4, "Agente #4 · Macro/News"),
                       "VETO GUARDIAN": (6, "Agente #6 · Guardian")}


def _audit_stages(engine, sym, frame, cycle_start, meta):
    """Esito della pipeline a 3 Stage per un ticker non in portafoglio: le bocciature vanno nel registro (5h)."""
    audit = pitch_audit()
    price = float(frame["Close"].iloc[-1]) if "Close" in frame else None
    score = (meta or {}).get("score")
    filtered = engine.stage_filtered.get(normalize_symbol(sym))
    if filtered and filtered.get("at", 0) >= cycle_start:
        if filtered["stage"] == 1:
            audit.record_review(sym, "Stage 1", "REJECTED", f"Scartata dallo Stage 1 (Fast-Quant): {filtered['reason']}",
                                "Stage 1 · Fast-Quant (#1 + Scout)", 1, score=score, price=price)
        else:
            audit.record_review(sym, "Stage 2", "REJECTED", f"Scartata dallo Stage 2 (Deep Filter): {filtered['reason']}",
                                "Stage 2 · Deep Filter (#1 #2 #4)", 2, score=score, price=price)
        return
    r = engine.rationale_for(sym, max_age_sec=120)
    if not r or r["evaluated_at"] < cycle_start:
        return
    cio = r["agent_05_cio"]
    decision = str(cio.get("decision") or "")
    if decision == "BUY":
        return
    first_veto = next((v for v in _STAGE3_VETO_AGENTS if decision.startswith(v)), None)
    agent_no, agent = _STAGE3_VETO_AGENTS[first_veto] if first_veto else (5, "Agente #5 · CIO")
    reason = (f"Bocciata da {agent} per: {cio.get('reason') or decision}" if first_veto
              else f"Agente #5: ensemble {cio.get('score')}/100 → {decision} (soglia BUY {engine.agent_cio.buy_threshold:.0f})")
    stop_price = _clean_number((r["agent_03_risk"] or {}).get("stop_loss_price"))
    stop_pct = (stop_price / price - 1) * 100 if stop_price and price and stop_price < price else None
    audit.record_review(sym, "Stage 3", "REJECTED", reason, agent, agent_no, score=cio.get("score"), price=price,
                        stop_pct=stop_pct, agents=r)


def refresh_held_evaluations(held_yf, log=print, exposure_usd=None, positions_count=None):
    """Valuta subito con i 7 agenti le posizioni aperte (uscite anticipate dell'Agente #6 e tesi degradate), senza filtri di Stage.

    Non attende mai lo sciame: se un ciclo della pipeline è in corso lo salta, perché quel ciclo valuta già le
    posizioni aperte (forzate fino allo Stage 3). Così Guardian e CIO non restano bloccati.
    exposure_usd e positions_count: capitale investito e numero di posizioni, perché l'Agente #3 valuti i limiti
    reali (senza, vedeva esposizione 0%).
    """
    held_yf = list(dict.fromkeys(held_yf))
    if not held_yf or _quant_lock.locked():
        return
    frames = _download(held_yf, "3mo", "1h")
    try:
        stream_scouts_to_agents([(0, s, frames.get(s)) for s in held_yf], latest_channels().get("macro") or {},
                                crypto_fear_greed(), held_keys=held_yf, log=log, force=held_yf, blocking=False,
                                exposure_usd=exposure_usd, positions_count=positions_count)
    except Exception as e:
        log(f"⚠️ [Agente #6] Valutazione delle posizioni aperte non riuscita: {type(e).__name__}: {e}")


def chop_audit(log=print, force=False):
    """Agente #7: auto-healing e riga di audit dello sciame (al massimo ogni 30 secondi)."""
    engine = quant_engine()
    return engine.watchdog.maybe_audit(log, swarm=engine.swarm, engine=engine, force=force,
                                       heal_workers=not _quant_lock.locked())


def quant_rationale(symbol, max_age_sec=1800):
    """Punteggi dei 5 agenti sull'ultima valutazione del simbolo (None se non disponibile)."""
    core = _quant_engine_ref["core"]
    return core.rationale_for(symbol, max_age_sec=max_age_sec) if core else None


# ===========================================================================
# REGISTRO OPERAZIONI PERSISTENTE (executions.db)
#   Ogni operazione inviata dal bot (BUY, SELL, ASSET SWAP, STOP LOSS, TAKE PROFIT, MANUAL SELL)
#   viene registrata con il rationale dei 5 agenti e il flag executed_offline: True se nessuno
#   aveva la dashboard aperta al momento dell'esecuzione.
# ===========================================================================
import sqlite3

EXECUTIONS_DB_PATH = os.path.join(DATA_DIR, "executions.db")
_db_ready = {"path": None}   # tabella già creata per questo file: niente CREATE TABLE a ogni connessione
USER_OFFLINE_AFTER_SEC = 120   # la dashboard interroga /api/data ogni secondo: 2 minuti senza richieste = offline
_presence = {"last_seen": 0.0}
_db_lock = threading.Lock()


def mark_user_seen():
    _presence["last_seen"] = time.time()


def user_offline():
    return time.time() - _presence["last_seen"] > USER_OFFLINE_AFTER_SEC


def _db():
    os.makedirs(os.path.dirname(EXECUTIONS_DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(EXECUTIONS_DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    if _db_ready["path"] == EXECUTIONS_DB_PATH and os.path.exists(EXECUTIONS_DB_PATH):
        return conn
    conn.execute("""CREATE TABLE IF NOT EXISTS executions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT NOT NULL,
        symbol TEXT NOT NULL,
        operation TEXT NOT NULL,
        side TEXT NOT NULL,
        price REAL,
        quantity REAL,
        notional REAL,
        realized_pnl REAL,
        rationale TEXT,
        executed_offline INTEGER NOT NULL DEFAULT 0,
        order_id TEXT,
        source TEXT,
        note TEXT)""")
    _db_ready["path"] = EXECUTIONS_DB_PATH
    return conn


def record_execution(symbol, operation, side, price=None, quantity=None, notional=None, realized_pnl=None,
                     rationale=None, order_id=None, source="auto", note="", log=print):
    """Registra un'operazione inviata (side BUY/SELL). Le operazioni manuali (dalla dashboard) non sono mai offline."""
    offline = source != "manual" and user_offline()
    if notional is None and price and quantity:
        notional = price * quantity
    row = (now_local().isoformat(timespec="seconds"), symbol, operation, side,
           None if price is None else round(float(price), 6), None if quantity is None else round(float(quantity), 8),
           None if notional is None else round(float(notional), 2),
           None if realized_pnl is None else round(float(realized_pnl), 2),
           json.dumps(rationale, default=str) if rationale else None, int(offline),
           str(order_id) if order_id else None, source, note)
    if side == "SELL":
        _audit_safe(pitch_audit().record_exit, symbol, operation, note, realized_pnl=realized_pnl, price=price)
    try:
        with _db_lock, _db() as conn:
            conn.execute("INSERT INTO executions (timestamp, symbol, operation, side, price, quantity, notional, realized_pnl, "
                         "rationale, executed_offline, order_id, source, note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
    except sqlite3.Error as e:
        log(f"[!] Registro operazioni non aggiornato ({operation} {symbol}): {e}")
        return False
    return True


def _row_dict(row):
    d = dict(row)
    d["executed_offline"] = bool(d["executed_offline"])
    try:
        d["rationale"] = json.loads(d["rationale"]) if d["rationale"] else None
    except ValueError:
        pass
    return d


def list_executions(offline_only=False, limit=200):
    try:
        with _db_lock, _db() as conn:
            rows = conn.execute("SELECT * FROM executions" + (" WHERE executed_offline = 1" if offline_only else "")
                                + " ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    except sqlite3.Error:
        return []
    return [_row_dict(r) for r in rows]


def last_entry_execution(symbol):
    """Ultimo acquisto registrato per il simbolo (con il rationale dei 5 agenti al momento dell'ingresso)."""
    key = normalize_symbol(symbol)
    try:
        with _db_lock, _db() as conn:
            rows = conn.execute("SELECT * FROM executions WHERE side = 'BUY' ORDER BY id DESC LIMIT 500").fetchall()
    except sqlite3.Error:
        return None
    for r in rows:
        if normalize_symbol(r["symbol"]) == key:
            return _row_dict(r)
    return None


# ===========================================================================
# CICLO DI TEST SIMULATO:  python trading_core.py
#   Universo reale dal Dynamic Universe Screener (solo elenchi pubblici; se la rete manca si usa la cache o
#   i panieri statici) e prezzi SINTETICI. Percorre tutti i blocchi della rotazione con il flusso di produzione:
#   run_scout_swarm (100 Scout + Stage 1-3) -> Comitato Rischi -> APPROVED_BY_RISK -> CIO del desk -> ordine SIMULATO,
#   poi il ciclo di vita di una posizione nel Guardian (buy_thesis -> hold_rationale -> Target 3R -> runner -> exit_reason).
#   News Radar e Groq SIMULATI (MSFT: Groq lento per provare il timeout di 2 s). Nessun ordine inviato; registro e
#   guardian_positions.json in una cartella temporanea. SIM_VERBOSE=1 mostra ogni riga degli agenti.
# ===========================================================================
if __name__ == "__main__":
    import logging
    import tempfile
    import zlib
    import numpy as np

    if not os.getenv("SIM_VERBOSE"):
        logging.getLogger("quant_core").setLevel(logging.WARNING)
    _now = pd.Timestamp.now(tz="UTC")
    UPTREND = {"NVDA", "AMD", "SOL-USD", "LINK-USD", "TSLA", "GLD", "MSFT", "AAPL", "ETH-USD"}
    SPIKE = {"NVDA", "SOL-USD", "TSLA", "AMD"}

    def _frame(sym, interval, bars):
        seed = zlib.crc32(f"{sym}/{interval}".encode())
        rng = np.random.default_rng(seed)
        kind = "flat15" if sym == "^VIX" else ("up" if sym in UPTREND or sym in ("SPY", "QQQ", "BTC-USD") or seed % 9 == 0 else "flat")
        drift, noise = {"up": (0.0009, 0.005), "flat": (0.0, 0.006), "flat15": (0.0, 0.0)}[kind]
        close = 100 * np.exp(np.cumsum(rng.normal(drift, noise, bars))) if kind != "flat15" else np.full(bars, 15.3)
        vol = rng.integers(900, 1100, bars).astype(float)
        if interval == "1h" and (sym in SPIKE or seed % 23 == 0):
            vol[-2] *= 3.2                       # ultima candela CHIUSA (la -1 è in formazione)
        freq = {"15m": "15min", "1h": "h", "1d": "D"}[interval]
        index = pd.date_range(end=_now.floor(freq), periods=bars, freq=freq)
        open_ = np.concatenate(([close[0]], close[:-1]))
        return pd.DataFrame({"Open": open_, "High": np.maximum(open_, close) * 1.001,
                             "Low": np.minimum(open_, close) * 0.999, "Close": close, "Volume": vol}, index=index)

    # Rete simulata per i prezzi (lo screener usa invece gli elenchi reali)
    _download = lambda tickers, period, interval, prepost=False, track_missing=False: {
        t: _frame(t, interval, {"15m": 300, "1h": 400, "1d": 260}[interval]) for t in tickers}
    _daily_frames = lambda tickers: {t: _frame(t, "1d", 260) for t in tickers}
    is_us_market_open = lambda: True
    crypto_fear_greed = lambda: {"value": 55, "label": "Greed"}
    get_recent_news = lambda sym, limit=3: "Nessuna notizia rilevante recente."
    earnings_within = lambda sym, hours=EARNINGS_VETO_HOURS: "2026-10-08" if sym == "TSLA" else None
    is_tradable = lambda sym: True
    crypto_order_books = lambda syms, depth=10: {}
    _review_context = lambda macro: {"drawdown_pct": -0.5, "drawdown_blocked": False, "market_open": True,
                                     "macro": macro, "stats": {}}
    SCOUT_REGISTRY_PATH = os.path.join(tempfile.mkdtemp(prefix="sim-registry-"), "scout_registry.json")
    AUDIT_LOG_PATH = os.path.join(os.path.dirname(SCOUT_REGISTRY_PATH), "data", "pitch_audit_log.json")
    GUARDIAN_STATE_PATH = os.path.join(os.path.dirname(SCOUT_REGISTRY_PATH), "guardian_positions.json")
    last_entry_execution = lambda sym: None

    # News Radar e Groq simulati: catalizzatore fresco sui titoli in trend, notizie vecchie o assenti sugli altri
    from agents.agent_04_macro import NewsRadar

    def _sim_headlines(sym, crypto):
        if sym.upper() in UPTREND:
            return [{"title": f"{sym} beats estimates and raises full-year guidance", "published": time.time() - 240,
                     "source": "SIM Finnhub"}]
        if zlib.crc32(sym.encode()) % 4 == 0:
            return [{"title": f"{sym} shares drift in a quiet session", "published": time.time() - 3 * 3600, "source": "SIM RSS"}]
        return []

    def _sim_groq(system, prompt):
        if "Ticker: MSFT" in prompt:
            time.sleep(GROQ_TIMEOUT_S + 0.5)     # oltre il limite dell'Agente #7: News Score neutro
        bullish = "beats estimates" in prompt
        return json.dumps({"impact_score": 0.85 if bullish else 0.05, "novelty_index_minutes": 4,
                           "catalyst_type": "EARNINGS" if bullish else "MACRO",
                           "thesis_summary": "Utili sopra le attese e guidance annuale rialzata" if bullish
                           else "Nessun catalizzatore concreto"})

    quant_engine().news_radar = NewsRadar(fetchers={"sim": _sim_headlines})
    quant_engine().news_llm = _sim_groq
    _balance_cache.update(ts=time.time(), value=100000.0)
    say = lambda m: print(m, flush=True)

    print(f"=== Ciclo simulato: Dynamic Universe Screener + {QUANT_SWARM_SIZE} Scout -> 3 Stage -> Comitato Rischi -> CIO ===",
          flush=True)
    seen, approved_total = {}, []
    t0 = time.time()
    while True:
        before = universe_screener().cycles
        run_scout_swarm(held_keys={"AMZN"}, pending=set(), log=say, rotate=True, exposure_usd=20000.0, positions_count=1,
                        on_approved=lambda: say("📣 Schede APPROVED_BY_RISK: CIO svegliato"))
        for sym, r in _last_scout_results.items():
            seen[sym] = r
        if universe_screener().cycles > before:      # giro completo dell'universo
            break

    snap = universe_screener().snapshot()
    stocks = {s["symbol"] for s in snap["stocks"]}
    crypto = {c["symbol"] for c in snap["crypto"]}
    print(f"\n--- Copertura: {len(seen)} ticker elaborati dagli Scout in {time.time() - t0:.0f}s "
          f"({len(stocks & set(seen))}/{len(stocks)} azioni USA · {len(crypto & set(seen))}/{len(crypto)} crypto) ---", flush=True)
    for sym in ("NVDA", "TSLA", "AAPL", "AMD", "MSFT", "BTC-USD", "ETH-USD", "SOL-USD"):
        r = seen.get(sym)
        print(f"  {sym:8s} " + (f"score {r['score']:3d} · RVOL {r['rvol']}x · MTF {r['mtf_aligned']}/3 · anomalie: "
                                f"{', '.join(r['anomalies']) or '-'}" if r else "NON elaborato"), flush=True)

    reg = load_scout_registry()
    print("\n--- Registro del Chief of Staff ---", flush=True)
    for p in reg["queue"] + reg["recent"]:
        print(f"  {p['symbol']:9s} {p['status']:17s} origine {p.get('origin', 'Sciame classico'):15s} score {p['score']} "
              f"ensemble {p.get('ensemble')} | {p.get('note', '')[:100]}", flush=True)

    inbox = cio_inbox()
    account = {"equity": 100000.0, "exposure": 20000.0, "funds": 80000.0, "funds_crypto": 80000.0}
    holdings = [{"symbol": "AMZN", "yf_symbol": "AMZN", "market_value": 20000.0, "weight_pct": 20.0,
                 "pnl_pct": 0.7, "score": 83, "status": "OK", "degraded": False, "thesis_note": "tesi intatta"}]
    while inbox:
        decision = quant_desk_cio(inbox, holdings, account)
        final = validate_desk_decision(decision, inbox, holdings, account, get_config(), latest_channels())
        if final["action"] != "BUY":
            print(f"💼 [CIO] {final['action']}: {final['reason']}", flush=True)
            break
        print(f"✅ [Execution Desk · SIMULATO] BUY {final['buy_symbol']} ${final['buy_amount']:,.2f} "
              f"(convinzione {final['conviction_score']}, allocazione {final['allocation_pct']}%, stop {final['dynamic_stop_loss_pct']}%)"
              + (f" — {'; '.join(final['notes'])}" if final.get("notes") else ""), flush=True)
        record_cio_outcome(final["buy_symbol"], True, f"BUY {final['buy_symbol']}",
                           details={"source": "Quant (simulato)", "conviction": final["conviction_score"],
                                    "allocation_pct": final["allocation_pct"], "amount": final["buy_amount"],
                                    "stop_pct": final["dynamic_stop_loss_pct"], "reason": final["reason"]})
        account["funds"] -= final["buy_amount"]
        account["funds_crypto"] -= final["buy_amount"]
        holdings.append({"symbol": final["buy_symbol"], "yf_symbol": final["buy_symbol"], "market_value": final["buy_amount"],
                         "weight_pct": final["allocation_pct"], "pnl_pct": 0.0, "score": None, "status": "OK",
                         "degraded": False, "thesis_note": "tesi intatta"})
        account["exposure"] += final["buy_amount"]
        inbox = cio_inbox()
    chop_audit(log=say, force=True)

    # Ciclo di vita di una posizione nel Guardian: ingresso -> piatto (nessun time-stop) -> Target 3R -> runner -> trailing
    print("\n--- 🧿 Agente #6 Guardian · posizione simulata ---", flush=True)
    sim_sym = next((h["yf_symbol"] for h in holdings[1:]), "NVDA")
    q_sim = quant_rationale(sim_sym, max_age_sec=None)
    entry_px = 100.0
    guardian_register_entry(sim_sym, buy_thesis_for(sim_sym, entry_px, q_sim), q=q_sim, price=entry_px, vix=15.3)
    guardian_atr = lambda sym: 3.0
    _peak_since = lambda sym, opened: None
    opened = now_local() - dt.timedelta(hours=5)
    pos = {"symbol": sim_sym, "yf_symbol": sim_sym, "is_crypto": is_crypto(sim_sym), "qty": 100.0, "avg_entry_price": entry_px}
    for label, px in (("piatta da 5 ore", 100.2), ("Target 3R", 104.0), ("runner in corsa", 112.0), ("ritracciamento", 106.5)):
        pos.update(current_price=px, market_value=px * pos["qty"], unrealized_plpc=(px / entry_px - 1) * 100)
        g = guardian_watch([pos], {normalize_symbol(sim_sym): {"opened_at": opened, "stop_pct": -2.0}}, get_config(), True)[normalize_symbol(sim_sym)]
        st = guardian_snapshot()["positions"][normalize_symbol(sim_sym)]
        print(f"  [{label} · ${px}] azione {g['action']} | stop effettivo {g['effective_stop_pct']:+.2f}%", flush=True)
        print(f"     hold_rationale: {st['hold_rationale']}", flush=True)
        if g["hit"]:
            reason = guardian_record_exit(pos, g["action"], g["reason"], pct=g["sell_pct"], stop_price=g.get("trigger"))
            print(f"     exit_reason: {reason}", flush=True)
            if g["sell_pct"] < 100:
                pos["qty"] *= (100 - g["sell_pct"]) / 100
    print(f"  buy_thesis: {guardian_snapshot()['positions'][normalize_symbol(sim_sym)]['buy_thesis']}", flush=True)
    guardian_prune(set())
    closed = guardian_snapshot()["closed"][-1]
    print(f"  chiusa → exit_reason in {GUARDIAN_STATE_PATH}: {closed['exit_reason']}", flush=True)

    pitch_audit().flush(force=True)
    board = audit_board(held_symbols=[h["symbol"] for h in holdings])
    rej = board["rejected"]
    print(f"\n--- 📜 Audit Agenti & Revisioni ({AUDIT_LOG_PATH}) ---", flush=True)
    print(f"  Bocciate/scadute consultabili per {rej['retention_hours']:.0f}h: {rej['total']} "
          f"({', '.join(f'{k} {v}' for k, v in sorted(rej['by_stage'].items()))})", flush=True)
    for r in rej["rows"][:8]:
        print(f"    {r['time'][11:19]} {r['symbol']:9s} [{r['stage']}] score {r['score']} · {r['veto_agent']} · {r['reason'][:110]}",
              flush=True)
    print(f"  Approvate & eseguite (permanenti): {len(board['executed'])}", flush=True)
    for e in board["executed"][:5]:
        a = e.get("agents") or {}
        votes = " · ".join(f"#{i} {(a.get(k) or {}).get('score', (a.get(k) or {}).get('approved'))}" for i, k in enumerate(
            ("agent_01_quant", "agent_02_micro", "agent_03_risk", "agent_04_macro", "agent_05_cio", "agent_06_guardian"), 1))
        print(f"    {e['symbol']:9s} {'in portafoglio' if e['in_portfolio'] else 'chiusa':14s} {e['decision']} | voti {votes} "
              f"| CIO convinzione {e['cio'].get('conviction')}", flush=True)
    print("  Pagella Agenti:", flush=True)
    for a in board["scorecard"]["agents"]:
        print(f"    {a['rank']}. {a['name']:28s} {a['metric']} — {a['detail']}", flush=True)
    quant_engine().shutdown()
