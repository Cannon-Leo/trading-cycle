"""Alert text and Telegram delivery."""
import os
import requests

ICON = {"SETUP FOUND": "🟦", "FILLED": "🟦", "DISCARD": "⬜", "BREAK EVEN": "🟨", "TAKE PROFIT 1": "🟩",
        "TAKE PROFIT 2": "🟩", "PROTECT PROFIT": "🟧", "LEAVE TRADE": "🟥", "STOP HIT": "🟥", "WARNING": "⚠️"}


KIND = {"sr": "support/resistance", "ma21": "21 MA", "neckline": "neckline"}


def fmt_setup(s, warnings):
    p, l = s["paper"], s["live"]
    lines = [
        f"{ICON['SETUP FOUND']} SETUP FOUND · {s['symbol']} {s['tf']} · {s['side'].upper()} · Grade {s['grade']} ({s['score']}/100)",
        f"{s['setup']} at {KIND.get(s['level_kind'], s['level_kind'].replace('fib', 'Fib '))} {s['level']:g}" if s["level"] is not None else s["setup"],
        f"Trend {s['tf']}: {s['trend']} · higher TF: {', '.join(s['htf']) or 'n/a'} · close strength {s['strength']}",
        f"{s['entry_type']}: {s['entry']:g}",
        f"Stop: {s['stop']:g} ({p['stop_dist_pct']}%)",
        f"Target: {s['target']:g} · R:R {s['rr']}",
        f"Paper ${p['balance']:g}: risk ${p['risk_amt']:g}, size ${p['size']:g}" + (f" (needs {p['leverage']}x, risk unchanged)" if p['leverage'] > 1 else ""),
    ]
    if l["tradable"]:
        lines.append(f"Your ${l['balance']:g}: risk ${l['risk_amt']:g}, size ${l['size']:g}")
    else:
        lines.append(f"Your ${l['balance']:g}: size ${l['size']:g} is below the ${l['min_notional']:g} exchange minimum "
                     f"(would need a stop within {l['max_stop_pct_for_min']}%). Paper only.")
    lines.append("Plan: 30% off at +1R, stop to entry, rest at target.")
    for w in warnings:
        lines.append(f"{ICON['WARNING']} {w}")
    return "\n".join(lines)


def fmt_update(t, alert, note):
    return f"{ICON.get(alert, '•')} {alert} · {t['symbol']} {t['tf']} {t['side'].upper()} ({t['setup']})\n{note}"


def send(text):
    token, chat = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print(text + "\n" + "-" * 40)
        return
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      json={"chat_id": chat, "text": text}, timeout=15)
    if r.status_code != 200:
        print("Telegram error", r.status_code, r.text[:200])
