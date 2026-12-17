"""Price action building blocks from the rulebook: ATR, swings, structure, levels, candle strength, patterns."""
import numpy as np
import pandas as pd

PIVOT = 3  # candles on each side to confirm a swing point


def atr(df, n=14):
    pc = df["c"].shift(1)
    tr = pd.concat([df["h"] - df["l"], (df["h"] - pc).abs(), (df["l"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()


def swings(df, k=PIVOT):
    """Confirmed swing highs and lows as lists of (index, price)."""
    h, l = df["h"].values, df["l"].values
    highs, lows = [], []
    for i in range(k, len(df) - k):
        if h[i] == h[i - k:i + k + 1].max():
            highs.append((i, h[i]))
        if l[i] == l[i - k:i + k + 1].min():
            lows.append((i, l[i]))
    return highs, lows


def structure(df):
    """'up' = higher highs and higher lows, 'down' = lower highs and lower lows, else 'range'.
    Also flags a turning point: price closing through the last swing low (uptrend) or high (downtrend)."""
    highs, lows = swings(df)
    if len(highs) < 2 or len(lows) < 2:
        return {"trend": "range", "turning": False}
    hh = highs[-1][1] > highs[-2][1]
    hl = lows[-1][1] > lows[-2][1]
    trend = "up" if hh and hl else "down" if (not hh and not hl) else "range"
    close = df["c"].iloc[-1]
    turning = (trend == "up" and close < lows[-1][1]) or (trend == "down" and close > highs[-1][1])
    return {"trend": trend, "turning": turning, "last_high": highs[-1][1], "last_low": lows[-1][1]}


def levels(df, a):
    """Horizontal support/resistance from clustered swing points, plus MA21 and Fib retracements."""
    highs, lows = swings(df)
    pts = sorted(p for _, p in highs + lows)
    tol = 0.3 * a
    clusters = []
    for p in pts:
        if clusters and p - clusters[-1][-1] <= tol:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    out = [{"price": float(np.mean(c)), "touches": len(c), "kind": "sr"} for c in clusters]
    ma = df["c"].rolling(21).mean().iloc[-1]
    if not np.isnan(ma):
        out.append({"price": float(ma), "touches": 1, "kind": "ma21"})
    if highs and lows:
        hi, lo = max(p for _, p in highs[-4:]), min(p for _, p in lows[-4:])
        for f in (0.382, 0.5, 0.618):
            out.append({"price": hi - (hi - lo) * f, "touches": 1, "kind": f"fib{f}"})
            out.append({"price": lo + (hi - lo) * f, "touches": 1, "kind": f"fib{f}"})
    return out


def strength(c):
    """Where the candle closed inside its own range: 1.0 = at the high (buyers won), 0.0 = at the low."""
    rng = c["h"] - c["l"]
    return 0.5 if rng == 0 else (c["c"] - c["l"]) / rng


def _body(c):
    return abs(c["c"] - c["o"])


def patterns(df, a):
    """Signals on the last closed candle. Each: dict(name, side, stop_ref, entry_alt?, neckline?, target?)."""
    out = []
    c, p, m = df.iloc[-1], df.iloc[-2], df.iloc[-3]
    rng = c["h"] - c["l"]
    if rng <= 0:
        return out
    up_wick = c["h"] - max(c["o"], c["c"])
    lo_wick = min(c["o"], c["c"]) - c["l"]
    s = strength(c)

    # Pin bar: long tail at least 2x the body and 60% of the range, close away from the tail.
    if lo_wick >= 2 * _body(c) and lo_wick >= 0.6 * rng and s >= 0.6:
        out.append({"name": "Pin bar", "side": "long", "stop_ref": c["l"], "entry_alt": c["l"] + rng * 0.5})
    if up_wick >= 2 * _body(c) and up_wick >= 0.6 * rng and s <= 0.4:
        out.append({"name": "Pin bar", "side": "short", "stop_ref": c["h"], "entry_alt": c["h"] - rng * 0.5})

    # Engulfing: body swallows the previous opposite body, strong close.
    if p["c"] < p["o"] and c["c"] > c["o"] and c["o"] <= p["c"] and c["c"] >= p["o"] and s >= 0.7:
        out.append({"name": "Bullish engulfing", "side": "long", "stop_ref": min(c["l"], p["l"])})
    if p["c"] > p["o"] and c["c"] < c["o"] and c["o"] >= p["c"] and c["c"] <= p["o"] and s <= 0.3:
        out.append({"name": "Bearish engulfing", "side": "short", "stop_ref": max(c["h"], p["h"])})

    # Inside bar (p inside mother m), then breakout or false breakout on c.
    if p["h"] <= m["h"] and p["l"] >= m["l"]:
        if c["c"] > m["h"] and s >= 0.6:
            out.append({"name": "Inside bar breakout", "side": "long", "stop_ref": m["l"]})
        elif c["c"] < m["l"] and s <= 0.4:
            out.append({"name": "Inside bar breakout", "side": "short", "stop_ref": m["h"]})
        elif c["l"] < m["l"] and m["l"] < c["c"] < m["h"] and s >= 0.5:
            out.append({"name": "Inside bar false breakout", "side": "long", "stop_ref": c["l"]})
        elif c["h"] > m["h"] and m["l"] < c["c"] < m["h"] and s <= 0.5:
            out.append({"name": "Inside bar false breakout", "side": "short", "stop_ref": c["h"]})

    out += _reversals(df, a)
    return out


def _reversals(df, a):
    """Double top/bottom and head and shoulders: signal only on the candle that closes through the neckline."""
    out = []
    highs, lows = swings(df)
    c, prev = df["c"].iloc[-1], df["c"].iloc[-2]
    tol = 0.5 * a
    # Double top: two highs at the same level, close breaks the low between them.
    if len(highs) >= 2:
        (i1, h1), (i2, h2) = highs[-2], highs[-1]
        mids = [p for i, p in lows if i1 < i < i2]
        if abs(h1 - h2) <= tol and mids:
            neck = min(mids)
            if prev >= neck > c:
                out.append({"name": "Double top", "side": "short", "stop_ref": max(h1, h2),
                            "neckline": neck, "target": neck - (max(h1, h2) - neck)})
    if len(lows) >= 2:
        (i1, l1), (i2, l2) = lows[-2], lows[-1]
        mids = [p for i, p in highs if i1 < i < i2]
        if abs(l1 - l2) <= tol and mids:
            neck = max(mids)
            if prev <= neck < c:
                out.append({"name": "Double bottom", "side": "long", "stop_ref": min(l1, l2),
                            "neckline": neck, "target": neck + (neck - min(l1, l2))})
    # Head and shoulders: middle high above two similar shoulders; neckline from the two lows between.
    if len(highs) >= 3:
        (a1, ls), (a2, hd), (a3, rs) = highs[-3:]
        l_a = [p for i, p in lows if a1 < i < a2]
        l_b = [p for i, p in lows if a2 < i < a3]
        if hd > ls and hd > rs and abs(ls - rs) <= 2 * tol and l_a and l_b:
            neck = min(l_a[-1], l_b[-1])
            if prev >= neck > c:
                prior = [p for i, p in lows if i < a1]
                tgt = min(prior) if prior and min(prior) < neck else neck - (hd - neck)
                out.append({"name": "Head and shoulders", "side": "short", "stop_ref": rs,
                            "neckline": neck, "target": tgt})
    if len(lows) >= 3:
        (a1, ls), (a2, hd), (a3, rs) = lows[-3:]
        h_a = [p for i, p in highs if a1 < i < a2]
        h_b = [p for i, p in highs if a2 < i < a3]
        if hd < ls and hd < rs and abs(ls - rs) <= 2 * tol and h_a and h_b:
            neck = max(h_a[-1], h_b[-1])
            if prev <= neck < c:
                prior = [p for i, p in highs if i < a1]
                tgt = max(prior) if prior and max(prior) > neck else neck + (neck - hd)
                out.append({"name": "Inverse head and shoulders", "side": "long", "stop_ref": rs,
                            "neckline": neck, "target": tgt})
    return out
