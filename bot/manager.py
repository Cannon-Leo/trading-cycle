"""Trade management alerts (rulebook section 8), applied candle by candle to each tracked setup.

Result is tracked in R (1R = the risk at entry). Plan: 30% off at +1R and stop to entry,
rest at the target. Inside one candle the stop is assumed to hit first (conservative)."""

TP1_SHARE = 0.3


def _close(t, r_rest, reason):
    t["status"] = "closed"
    t["exit_reason"] = reason
    rest = 1 - TP1_SHARE if t.get("tp1") else 1
    t["result_r"] = round(t.get("banked_r", 0) + rest * r_rest, 2)


def step(t, k, cfg):
    """Feed one closed candle k (dict with o,h,l,c,ct) to trade t. Returns a list of (alert, note)."""
    alerts = []
    long = t["side"] == "long"
    e, s, tgt = t["entry"], t["stop"], t["target"]
    risk = abs(t["entry"] - t["initial_stop"]) if "initial_stop" in t else abs(e - s)
    t.setdefault("initial_stop", s)
    R = lambda px: ((px - e) if long else (e - px)) / risk
    hit_stop = k["l"] <= s if long else k["h"] >= s
    hit_tgt = k["h"] >= tgt if long else k["l"] <= tgt
    t["candles"] += 1

    if t["status"] == "pending":
        filled = k["l"] <= e if long else k["h"] >= e
        if filled and hit_stop:
            t["status"] = "active"
            _close(t, -1, "stop")
            alerts.append(("STOP HIT", "Limit filled and stop hit in the same candle. Result -1R."))
        elif hit_tgt and not filled:
            t["status"] = "discarded"
            alerts.append(("DISCARD", "Price ran to the target without filling your limit entry. Do not chase it."))
        elif filled:
            t["status"] = "active"
            t["candles"] = 0
            alerts.append(("FILLED", f"Limit entry {e:g} reached. Trade is live, stop {s:g}."))
        elif t["candles"] >= cfg["risk"]["pending_expiry_candles"]:
            t["status"] = "discarded"
            alerts.append(("DISCARD", f"Limit entry not filled in {t['candles']} candles. Setup expired."))
        return alerts

    if t["status"] != "active":
        return alerts

    if hit_stop:
        if t.get("be"):
            _close(t, 0, "break even stop")
            alerts.append(("STOP HIT", f"Break even stop hit. Result {t['result_r']:+}R (TP1 was banked)."))
        else:
            _close(t, -1, "stop")
            alerts.append(("STOP HIT", "Stop hit. Result -1R. That is the plan working, not a failure."))
        return alerts

    if not t.get("tp1") and R(k["h"] if long else k["l"]) >= 1:
        t["tp1"] = True
        t["banked_r"] = TP1_SHARE * 1
        t["be"] = True
        t["stop"] = e
        alerts.append(("TAKE PROFIT 1", f"+1R reached. Take {int(TP1_SHARE*100)}% off near {e + (risk if long else -risk):g}."))
        alerts.append(("BREAK EVEN", f"Move your stop to entry {e:g}. This trade can no longer lose money."))

    if hit_tgt:
        _close(t, R(tgt), "target")
        alerts.append(("TAKE PROFIT 2", f"Target {tgt:g} reached. Close the rest. Result {t['result_r']:+}R."))
        return alerts

    # Idea invalidated: candle closes back through the level the trade was built on.
    lvl = t.get("level")
    if lvl is not None:
        buf = 0.1 * t["atr"]
        broken = k["c"] < lvl - buf if long else k["c"] > lvl + buf
        if broken:
            _close(t, R(k["c"]), "level lost")
            alerts.append(("LEAVE TRADE", f"Candle closed back through the level {lvl:g}. The idea is wrong; exit near {k['c']:g} ({t['result_r']:+}R) instead of waiting for the full stop."))
            return alerts

    if not t.get("tp1") and t["candles"] >= cfg["risk"]["time_stop_candles"]:
        _close(t, R(k["c"]), "time stop")
        alerts.append(("LEAVE TRADE", f"No +1R after {t['candles']} candles. Time stop: exit near {k['c']:g} ({t['result_r']:+}R)."))
        return alerts

    # Evolving R: in profit, reversing, and remaining reward is under half of the profit at risk.
    if t.get("tp1") and not t.get("protect_sent"):
        reward_left = abs(tgt - k["c"])
        at_risk = abs(k["c"] - t["stop"])
        reversing = k["c"] < k["o"] if long else k["c"] > k["o"]
        if at_risk > 0 and reversing and reward_left / at_risk < 0.5:
            t["protect_sent"] = True
            alerts.append(("PROTECT PROFIT", f"Close to target but turning. Consider closing now near {k['c']:g} ({R(k['c']):+.2f}R on the rest)."))
    return alerts
