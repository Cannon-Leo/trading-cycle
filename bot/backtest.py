"""Replay the exact same rules over past candles to see if they have an edge before any real money.

Usage: python -m bot.backtest BTCUSDT 4h"""
import sys
from collections import defaultdict

import yaml

from . import analysis as A, binance as B, manager as M, signals as S

WINDOW = 300


def replay(df, htf_frames, cfg, symbol="TEST", tf="4h", min_notional=5.0):
    """df: setup timeframe candles; htf_frames: {interval: candles}. Returns closed trades."""
    open_t, done = [], []
    for i in range(WINDOW, len(df)):
        win = df.iloc[i - WINDOW + 1:i + 1].reset_index(drop=True)
        k = df.iloc[i]
        for t in list(open_t):
            if k["ct"] <= t["last_ct"]:
                continue
            M.step(t, k, cfg)
            t["last_ct"] = int(k["ct"])
            if t["status"] in ("closed", "discarded"):
                open_t.remove(t)
                done.append(t)
        trends = []
        for h, hdf in htf_frames.items():
            past = hdf[hdf["ct"] <= k["ct"]].tail(200).reset_index(drop=True)
            trends.append(A.structure(past)["trend"] if len(past) > 20 else "range")
        for s in S.find_setups(symbol, tf, win, trends, cfg, min_notional):
            s["last_ct"] = s["created"]
            s["risk_pct"] = cfg["risk"]["risk_pct"]
            open_t.append(s)
    return done


def report(trades):
    closed = [t for t in trades if t["status"] == "closed"]
    if not closed:
        return "No closed trades in this sample. Try more pairs or the other timeframe."
    # Fees: about 0.1% per side on Binance spot, expressed in R for each trade's stop distance.
    rs = [t["result_r"] - 0.2 / t["paper"]["stop_dist_pct"] for t in closed]
    eq, peak, dd = 0, 0, 0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = min(dd, eq - peak)
    lines = [f"Closed trades: {len(rs)} · discarded: {sum(t['status'] == 'discarded' for t in trades)}",
             f"Win rate: {100 * sum(r > 0 for r in rs) / len(rs):.0f}%",
             f"Average result: {sum(rs) / len(rs):+.2f}R per trade after fees (this is the edge, if positive)",
             f"Total: {sum(rs):+.1f}R · worst drawdown: {dd:.1f}R",
             "By setup:"]
    by = defaultdict(list)
    for t in closed:
        by[t["setup"]].append(t["result_r"] - 0.2 / t["paper"]["stop_dist_pct"])
    for name, v in sorted(by.items(), key=lambda x: -len(x[1])):
        lines.append(f"  {name}: {len(v)} trades, {sum(v) / len(v):+.2f}R avg")
    return "\n".join(lines)


if __name__ == "__main__":
    sym, tf = sys.argv[1], sys.argv[2]
    with open("config.yaml") as f:
        cfg = yaml.safe_load(f)
    df = B.klines(sym, tf, 1000)
    htf = {h: B.klines(sym, h, 1000) for h in cfg["timeframes"][tf]}
    print(f"{sym} {tf}, {len(df)} candles")
    print(report(replay(df, htf, cfg, sym, tf, B.min_notional([sym]).get(sym, 5.0))))
