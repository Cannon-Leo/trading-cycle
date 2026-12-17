"""One scan: manage tracked trades, look for new setups, send alerts, save state. Run it every 15 minutes."""
import csv
import json
import os
from datetime import datetime, timezone, timedelta

import yaml

from . import analysis as A, binance as B, manager as M, notify as N, signals as S

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state", "state.json")
JOURNAL = os.path.join(ROOT, "state", "journal.csv")
WAT = timezone(timedelta(hours=1))


def load_env(path=os.path.join(ROOT, ".env")):
    """Local runs: read TELEGRAM_TOKEN and TELEGRAM_CHAT_ID from .env. On GitHub, repo secrets are used."""
    if not os.path.exists(path):
        return
    for line in open(path):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            if v.strip():
                os.environ.setdefault(k.strip(), v.strip())


def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def journal(t):
    new = not os.path.exists(JOURNAL)
    with open(JOURNAL, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["opened", "closed", "pair", "tf", "setup", "side", "entry", "stop", "target", "rr",
                        "risk_pct", "result_r", "exit_reason"])
        w.writerow([datetime.fromtimestamp(t["created"] / 1000, WAT).isoformat(timespec="minutes"),
                    datetime.now(WAT).isoformat(timespec="minutes"), t["symbol"], t["tf"], t["setup"], t["side"],
                    t["entry"], t["initial_stop"], t["target"], t["rr"], t["risk_pct"], t.get("result_r", ""),
                    t.get("exit_reason", t["status"])])


def warnings_for(cfg, state, today):
    r, w = cfg["risk"], []
    if r["risk_pct"] > r["danger_risk_pct"]:
        w.append(f"Risk is {r['risk_pct']}% per trade, above the {r['danger_risk_pct']}% ceiling. Five losses in a row would cost about {round(100 - 100 * (1 - r['risk_pct']/100) ** 5, 1)}%.")
    elif r["risk_pct"] > 1:
        w.append(f"Risk is {r['risk_pct']}%, above the 1% rulebook default.")
    d = state["days"].get(today, {"losses": 0, "pnl_pct": 0.0})
    if d["losses"] >= r["daily_max_losses"]:
        w.append(f"Daily limit passed: {d['losses']} losses today. Rulebook says stop for today.")
    if d["pnl_pct"] <= -r["daily_max_loss_pct"]:
        w.append(f"Daily loss limit passed: {d['pnl_pct']:.1f}% today. Rulebook says stop for today.")
    open_n = sum(1 for t in state["trades"].values() if t["status"] in ("active", "pending"))
    if open_n >= r["max_open_trades"]:
        w.append(f"You already have {open_n} open trades (limit {r['max_open_trades']}).")
    return w


def day(state, today):
    return state["days"].setdefault(today, {"losses": 0, "pnl_pct": 0.0})


def summary(state, today, pairs, cfg):
    d = day(state, today)
    open_t = [t for t in state["trades"].values() if t["status"] in ("active", "pending")]
    closed = [t for t in state["trades"].values() if t["status"] == "closed"
              and datetime.fromtimestamp(t["last_ct"] / 1000, WAT).strftime("%Y-%m-%d") == today]
    lines = [f"📊 DAILY SUMMARY · {today}",
             f"Scans: {d.get('scans', 0)} · pairs: {len(pairs)} · timeframes: {', '.join(cfg['timeframes'])}",
             f"Setups sent: {d.get('setups', 0)}",
             f"Open trades: {len(open_t)}" + "".join(f"\n  {t['symbol']} {t['tf']} {t['side']} ({t['setup']})" for t in open_t),
             f"Closed today: {len(closed)} · result {sum(t['result_r'] for t in closed):+.2f}R · losses {d['losses']}"]
    return "\n".join(lines)


def run(cfg):
    state = load(STATE, {"trades": {}, "days": {}})
    now = datetime.now(WAT)
    today = now.strftime("%Y-%m-%d")
    if not state.get("online_sent"):
        N.send("✅ Bot online. Scanning every 15 minutes. You will get a daily summary around 9pm.")
        state["online_sent"] = True
    pairs = list(dict.fromkeys(cfg["pairs"]["mine"] + (B.top_liquid_usdt(cfg["pairs"]["auto_count"]) if cfg["pairs"]["auto"] else [])))
    mins = B.min_notional(pairs)
    found = []
    for sym in pairs:
        trend_cache = {}
        for tf, htfs in cfg["timeframes"].items():
            try:
                df = B.klines(sym, tf, 300)
                for h in htfs:
                    if h not in trend_cache:
                        trend_cache[h] = A.structure(B.klines(sym, h, 200))["trend"]
            except Exception as e:  # one bad pair must not stop the scan
                print(f"skip {sym} {tf}: {e}")
                continue
            # 1) manage tracked trades with every candle that closed since the last scan
            for t in [t for t in state["trades"].values() if t["symbol"] == sym and t["tf"] == tf
                      and t["status"] in ("active", "pending")]:
                for _, k in df[df["ct"] > t["last_ct"]].iterrows():
                    for alert, note in M.step(t, k, cfg):
                        N.send(N.fmt_update(t, alert, note))
                    t["last_ct"] = int(k["ct"])
                    if t["status"] in ("closed", "discarded"):
                        if t["status"] == "closed":
                            d = day(state, today)
                            d["pnl_pct"] += t["result_r"] * t["risk_pct"]
                            d["losses"] += t["result_r"] < 0
                        journal(t)
                        break
            # 2) new setups on the last closed candle
            for s in S.find_setups(sym, tf, df, [trend_cache[h] for h in htfs], cfg, mins.get(sym, 5.0)):
                if s["id"] not in state["trades"]:
                    s["htf"] = [f"{h} {trend_cache[h]}" for h in htfs]
                    found.append(s)
    # 3) send only the best new setups: grade filter, highest score first, capped per scan
    grades = "ABC"[:"ABC".index(cfg["alerts"]["min_grade"]) + 1]
    best = sorted((s for s in found if s["grade"] in grades), key=lambda s: -s["score"])
    cap = cfg["alerts"]["max_per_scan"]
    for s in best[:cap] if cap else best:
        w = warnings_for(cfg, state, today)
        s.update(last_ct=s["created"], risk_pct=cfg["risk"]["risk_pct"], warnings=w)
        state["trades"][s["id"]] = s
        N.send(N.fmt_setup(s, w))
        day(state, today)["setups"] = day(state, today).get("setups", 0) + 1
    day(state, today)["scans"] = day(state, today).get("scans", 0) + 1
    if now.hour >= 21 and state.get("last_summary") != today:
        N.send(summary(state, today, pairs, cfg))
        state["last_summary"] = today
    # keep state small: drop finished trades older than 14 days
    cutoff = (datetime.now(timezone.utc) - timedelta(days=14)).timestamp() * 1000
    state["trades"] = {k: t for k, t in state["trades"].items()
                       if t["status"] in ("active", "pending") or t["created"] > cutoff}
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w") as f:
        json.dump(state, f, indent=1)


if __name__ == "__main__":
    load_env()
    with open(os.path.join(ROOT, "config.yaml")) as f:
        run(yaml.safe_load(f))
