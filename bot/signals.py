"""Turn patterns into full setups with the Trading Trident: trigger, stop, target, plus R:R and size."""
from . import analysis as A

REVERSALS = {"Double top", "Double bottom", "Head and shoulders", "Inverse head and shoulders"}


def _level_at(lv, c, side, a):
    """Key level the signal candle reacted from (support for longs, resistance for shorts)."""
    best = None
    for L in lv:
        p = L["price"]
        if side == "long":
            near = abs(p - c["l"]) <= 0.4 * a or (c["l"] <= p <= min(c["o"], c["c"]))
        else:
            near = abs(p - c["h"]) <= 0.4 * a or (max(c["o"], c["c"]) <= p <= c["h"])
        if near and (best is None or L["touches"] > best["touches"]):
            best = L
    return best


def _target(lv, st, entry, side, risk):
    """Next support or resistance in the trade direction, far enough to matter."""
    srs = [L["price"] for L in lv if L["kind"] == "sr"]
    if side == "long":
        above = sorted(p for p in srs if p > entry + 0.5 * risk)
        if above:
            return above[0]
        return st.get("last_high") if st.get("last_high", 0) > entry else None
    below = sorted((p for p in srs if p < entry - 0.5 * risk), reverse=True)
    if below:
        return below[0]
    return st.get("last_low") if st.get("last_low", 1e18) < entry else None


def _rr(entry, stop, target):
    risk = abs(entry - stop)
    return 0 if risk == 0 or target is None else abs(target - entry) / risk


def sizing(entry, stop, balance, risk_pct, min_notional):
    """Rulebook section 2: position size = risk amount / stop distance (as a fraction)."""
    risk_amt = balance * risk_pct / 100
    dist = abs(entry - stop) / entry
    size = risk_amt / dist if dist else 0
    return {
        "balance": balance,
        "risk_amt": round(risk_amt, 4),
        "size": round(size, 2),
        "leverage": round(size / balance, 1) if size > balance else 1,
        "tradable": bool(size >= min_notional),
        "min_notional": min_notional,
        "stop_dist_pct": round(dist * 100, 2),
        # Stop distance that would let this balance meet the exchange minimum at this risk.
        "max_stop_pct_for_min": round(risk_amt / min_notional * 100, 2) if min_notional else None,
    }


def score(side, rr, strength, level, trend, htf_trends):
    """0 to 100 quality score. Grade A >= 70, B >= 50, else C."""
    pts = min(rr, 4) / 4 * 30
    pts += (strength if side == "long" else 1 - strength) * 20
    if level is None:
        pts += 15  # neckline of a reversal pattern
    elif level["kind"] == "sr":
        pts += {1: 8, 2: 15}.get(level["touches"], 20)
    else:
        pts += 12
    want = "up" if side == "long" else "down"
    if htf_trends:
        pts += 20 * sum(1 if t == want else 0.5 for t in htf_trends) / len(htf_trends)
    pts += 10 if trend == want else 5
    pts = round(pts)
    return pts, "A" if pts >= 70 else "B" if pts >= 50 else "C"


def find_setups(symbol, tf, df, htf_trends, cfg, min_notional=5.0):
    a = A.atr(df).iloc[-1]
    if a != a or a <= 0:  # NaN guard
        return []
    st = A.structure(df)
    lv = A.levels(df, a)
    c = df.iloc[-1]
    out = []
    for pat in A.patterns(df, a):
        side = pat["side"]
        # Top down rule: every higher timeframe must not trend against the trade.
        if any((t == "up" and side == "short") or (t == "down" and side == "long") for t in htf_trends):
            continue
        level = None
        if pat["name"] not in REVERSALS:
            # Candle signals must go with the setup timeframe trend (or a range edge) and sit on a level.
            if (st["trend"] == "up" and side == "short") or (st["trend"] == "down" and side == "long"):
                continue
            level = _level_at(lv, c, side, a)
            if level is None:
                continue
        buf = 0.2 * a
        stop = pat["stop_ref"] - buf if side == "long" else pat["stop_ref"] + buf
        entry = c["c"]
        risk = abs(entry - stop)
        target = pat.get("target") or _target(lv, st, entry, side, risk)
        entry_type = "Enter at candle close"
        rr = _rr(entry, stop, target)
        alt = pat.get("entry_alt")
        if rr < cfg["risk"]["min_rr"] and alt and _rr(alt, stop, target) >= cfg["risk"]["min_rr"]:
            entry, rr, entry_type = alt, _rr(alt, stop, target), "Limit at 50% of the pin bar"
        if rr < cfg["risk"]["min_rr"]:
            continue
        ref = level["price"] if level else pat.get("neckline")
        pts, grade = score(side, rr, A.strength(c), level, st["trend"], htf_trends)
        out.append({
            "id": f"{symbol}-{tf}-{int(c['ct'])}-{pat['name'].replace(' ', '')}-{side}",
            "symbol": symbol, "tf": tf, "setup": pat["name"], "side": side,
            "entry": float(entry), "stop": float(stop), "target": float(target), "rr": round(rr, 2),
            "entry_type": entry_type,
            "status": "pending" if entry != c["c"] else "active",
            "level": float(ref) if ref is not None else None,
            "level_kind": level["kind"] if level else "neckline",
            "strength": round(A.strength(c), 2),
            "trend": st["trend"], "htf": htf_trends, "score": int(pts), "grade": grade,
            "atr": float(a),
            "created": int(c["ct"]), "candles": 0,
            "paper": sizing(entry, stop, cfg["account"]["paper_balance"], cfg["risk"]["risk_pct"], min_notional),
            "live": sizing(entry, stop, cfg["account"]["live_balance"], cfg["risk"]["risk_pct"], min_notional),
        })
    return out
