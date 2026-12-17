"""Public Binance spot market data. No API key, no trading endpoints."""
import requests
import pandas as pd

# data-api.binance.vision serves public market data only; api.binance.com is the fallback.
HOSTS = ["https://data-api.binance.vision", "https://api.binance.com"]
STABLES = {"USDC", "FDUSD", "TUSD", "BUSD", "DAI", "USDP", "EUR", "USD1", "PYUSD", "AEUR", "XUSD"}
LEVERAGED = ("UP", "DOWN", "BULL", "BEAR")


def _get(path, params=None):
    last = None
    for host in HOSTS:
        try:
            r = requests.get(host + path, params=params, timeout=15)
            if r.status_code == 200:
                return r.json()
            last = f"{host} HTTP {r.status_code}"
        except requests.RequestException as e:
            last = f"{host} {e}"
    raise RuntimeError(f"Binance request failed: {last}")


def klines(symbol, interval, limit=500):
    """Closed candles only (the still forming candle is dropped)."""
    raw = _get("/api/v3/klines", {"symbol": symbol, "interval": interval, "limit": min(limit + 1, 1000)})
    df = pd.DataFrame(raw, columns=["t", "o", "h", "l", "c", "v", "ct", "q", "n", "tb", "tq", "x"])
    df = df[["t", "o", "h", "l", "c", "v", "ct"]].astype(float)
    df[["t", "ct"]] = df[["t", "ct"]].astype("int64")
    return df.iloc[:-1].reset_index(drop=True)


def min_notional(symbols):
    """Smallest order value per symbol, read from the exchange filters."""
    info = _get("/api/v3/exchangeInfo", {"symbols": str(list(symbols)).replace("'", '"').replace(" ", "")})
    out = {}
    for s in info["symbols"]:
        for f in s["filters"]:
            if f["filterType"] in ("NOTIONAL", "MIN_NOTIONAL"):
                out[s["symbol"]] = float(f.get("minNotional", 5))
    return out


def top_liquid_usdt(count):
    """Most traded USDT spot pairs by 24h quote volume. Liquidity, not a profit forecast."""
    rows = _get("/api/v3/ticker/24hr")
    picks = []
    for r in rows:
        s = r["symbol"]
        if not s.endswith("USDT"):
            continue
        base = s[:-4]
        if base in STABLES or base.endswith(LEVERAGED):
            continue
        picks.append((float(r["quoteVolume"]), s))
    picks.sort(reverse=True)
    return [s for _, s in picks[:count]]
