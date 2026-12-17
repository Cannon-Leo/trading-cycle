import numpy as np
import pandas as pd
import yaml

from bot import analysis as A, backtest as BT, manager as M, signals as S, main as MAIN, binance as B

CFG = yaml.safe_load(open("config.yaml"))


def candles(rows, start=0):
    df = pd.DataFrame(rows, columns=["o", "h", "l", "c"]).astype(float)
    df["v"] = 1.0
    df["t"] = [(start + i) * 3600_000 for i in range(len(df))]
    df["ct"] = df["t"] + 3600_000 - 1
    return df


def walk(n, seed, drift=0.0):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(drift, 0.01, n)))
    o = np.r_[100, c[:-1]]
    h = np.maximum(o, c) * (1 + rng.uniform(0, 0.006, n))
    l = np.minimum(o, c) * (1 - rng.uniform(0, 0.006, n))
    return candles(np.c_[o, h, l, c])


def test_pin_bar_and_engulfing_shapes():
    df = candles([[10, 10.2, 9.8, 10], [10, 10.1, 9.9, 10], [10, 10.1, 9.0, 10.05]])
    assert any(p["name"] == "Pin bar" and p["side"] == "long" for p in A.patterns(df, 0.5))
    df = candles([[10, 10.1, 9.9, 10], [10.2, 10.25, 9.95, 10.0], [9.98, 10.4, 9.97, 10.38]])
    assert any(p["name"] == "Bullish engulfing" for p in A.patterns(df, 0.5))


def test_sizing_seven_dollars():
    s = S.sizing(100, 97, 7, 1.0, 5.0)        # 3% stop
    assert s["risk_amt"] == 0.07 and abs(s["size"] - 2.33) < 0.01 and not s["tradable"]
    assert s["max_stop_pct_for_min"] == 1.4
    p = S.sizing(100, 97, 1000, 1.0, 5.0)
    assert abs(p["size"] - 333.33) < 0.01 and p["tradable"]


def trade(**kw):
    t = {"side": "long", "entry": 100.0, "stop": 98.0, "target": 106.0, "status": "active", "candles": 0,
         "setup": "Pin bar", "level": 99.0, "atr": 1.0}
    t.update(kw)
    return t


def k(o, h, l, c):
    return {"o": o, "h": h, "l": l, "c": c}


def test_tp1_break_even_then_target():
    t = trade()
    a = M.step(t, k(100, 102.2, 99.5, 101.8), CFG)
    assert [x[0] for x in a] == ["TAKE PROFIT 1", "BREAK EVEN"] and t["stop"] == 100
    a = M.step(t, k(102, 106.5, 101.5, 106), CFG)
    assert a[0][0] == "TAKE PROFIT 2" and t["result_r"] == round(0.3 + 0.7 * 3, 2)


def test_stop_and_break_even_stop():
    t = trade()
    assert M.step(t, k(100, 100.5, 97.5, 98), CFG)[0][0] == "STOP HIT" and t["result_r"] == -1
    t = trade()
    M.step(t, k(100, 102.2, 99.5, 101.8), CFG)
    assert M.step(t, k(101, 101, 99.8, 100.2), CFG)[0][0] == "STOP HIT" and t["result_r"] == 0.3


def test_leave_on_level_loss_and_time_stop():
    t = trade()
    a = M.step(t, k(100, 100.2, 98.5, 98.7), CFG)
    assert a[0][0] == "LEAVE TRADE" and -1 < t["result_r"] < 0
    t = trade(level=None)
    for _ in range(CFG["risk"]["time_stop_candles"]):
        a = M.step(t, k(100, 100.5, 99.5, 100.1), CFG)
    assert a[0][0] == "LEAVE TRADE" and t["exit_reason"] == "time stop"


def test_pending_limit_expires_or_discards():
    t = trade(status="pending", entry=99.0)
    a = M.step(t, k(100, 107, 99.5, 106), CFG)
    assert a[0][0] == "DISCARD"
    t = trade(status="pending", entry=99.0)
    for _ in range(CFG["risk"]["pending_expiry_candles"]):
        a = M.step(t, k(100, 100.5, 99.5, 100), CFG)
    assert a[0][0] == "DISCARD"


def test_setups_respect_rules_on_random_data():
    df = walk(1300, 1)
    htf = {"1d": walk(400, 2), "1w": walk(400, 3)}
    done = BT.replay(df, htf, CFG, "TEST", "4h")
    assert done, "expected some setups on 1000 replayed candles"
    for t in done:
        assert t["rr"] >= CFG["risk"]["min_rr"]
        if t["side"] == "long":
            assert t["initial_stop"] < t["entry"] < t["target"]
        else:
            assert t["initial_stop"] > t["entry"] > t["target"]
    print(BT.report(done))


def test_full_scan_sends_alerts(monkeypatch, tmp_path):
    frames = {"1h": walk(400, 7), "4h": walk(400, 8), "1d": walk(300, 9), "1w": walk(300, 10)}
    monkeypatch.setattr(B, "klines", lambda s, i, limit=500: frames[i].tail(limit).reset_index(drop=True))
    monkeypatch.setattr(B, "top_liquid_usdt", lambda n: ["XRPUSDT"])
    monkeypatch.setattr(B, "min_notional", lambda s: {x: 5.0 for x in s})
    monkeypatch.setattr(MAIN, "STATE", str(tmp_path / "state.json"))
    monkeypatch.setattr(MAIN, "JOURNAL", str(tmp_path / "journal.csv"))
    sent = []
    monkeypatch.setattr(MAIN.N, "send", sent.append)
    cfg = dict(CFG, risk=dict(CFG["risk"], risk_pct=3.0))
    MAIN.run(cfg)
    MAIN.run(cfg)  # second run must not repeat setups
    assert (tmp_path / "state.json").exists()
    setups = [m for m in sent if m.startswith("🟦 SETUP")]
    assert len(setups) == len(set(setups))
    for m in setups:
        assert "above the 2.0% ceiling" in m


def test_only_best_setups_sent(monkeypatch, tmp_path):
    frames = {"1h": walk(400, 7), "4h": walk(400, 8), "1d": walk(300, 9), "1w": walk(300, 10)}
    monkeypatch.setattr(B, "klines", lambda s, i, limit=500: frames[i].tail(limit).reset_index(drop=True))
    monkeypatch.setattr(B, "top_liquid_usdt", lambda n: [])
    monkeypatch.setattr(B, "min_notional", lambda s: {x: 5.0 for x in s})
    monkeypatch.setattr(MAIN, "STATE", str(tmp_path / "s.json"))
    base = S.find_setups  # keep a real setup shape
    df = None
    for seed in range(400):
        got = base("X", "4h", walk(300, seed), ["range"], CFG, 5.0)
        if got:
            df = got[0]
            break
    def fake(sym, tf, d, h, c, m):
        out = []
        for n, (sc, g) in enumerate([(90, "A"), (40, "C"), (65, "B"), (75, "A"), (55, "B")]):
            out.append(dict(df, id=f"{sym}{tf}{n}", score=sc, grade=g))
        return out
    monkeypatch.setattr(S, "find_setups", fake)
    sent = []
    monkeypatch.setattr(MAIN.N, "send", sent.append)
    MAIN.run(CFG)
    scores = [int(m.split("(")[1].split("/")[0]) for m in sent if "SETUP FOUND" in m]
    assert scores == [90, 90, 90] or scores == sorted(scores, reverse=True)
    assert len(scores) == 3 and min(scores) >= 50


def test_online_once_and_summary(monkeypatch, tmp_path):
    frames = {"1h": walk(400, 7), "4h": walk(400, 8), "1d": walk(300, 9), "1w": walk(300, 10)}
    monkeypatch.setattr(B, "klines", lambda s, i, limit=500: frames[i].tail(limit).reset_index(drop=True))
    monkeypatch.setattr(B, "top_liquid_usdt", lambda n: [])
    monkeypatch.setattr(B, "min_notional", lambda s: {x: 5.0 for x in s})
    monkeypatch.setattr(MAIN, "STATE", str(tmp_path / "s.json"))
    sent = []
    monkeypatch.setattr(MAIN.N, "send", sent.append)
    MAIN.run(CFG)
    MAIN.run(CFG)
    assert sum("Bot online" in m for m in sent) == 1
    st = MAIN.load(str(tmp_path / "s.json"), {})
    today = next(iter(st["days"]))
    assert st["days"][today]["scans"] == 2
    text = MAIN.summary(st, today, ["BTCUSDT"], CFG)
    assert "DAILY SUMMARY" in text and "Scans: 2" in text
