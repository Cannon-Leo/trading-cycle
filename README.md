# Crypto alert bot

Scans Binance pairs with the rules in the "Crypto alert bot rulebook" doc and sends Telegram alerts:
SETUP FOUND, DISCARD, BREAK EVEN, TAKE PROFIT 1 and 2, PROTECT PROFIT, LEAVE TRADE, STOP HIT.

It only reads public prices. It holds no exchange keys and never places orders. You trade by hand.

## How it decides
- Top down: 4H setups need Daily and Weekly to agree, 1H setups need Daily.
- Setups: pin bar, engulfing, inside bar breakout and false breakout (on a key level, with the trend),
  double top/bottom, head and shoulders and inverse (on the neckline break).
- Every setup has a structural stop, the next level as target, and must offer at least 2:1.
- Position size = risk amount / stop distance, shown for the paper balance and for your real balance.
- Soft limits (daily losses, daily loss %, open trades, risk above 2%) never block an alert. They add a ⚠️ warning.
- Pairs: your list in `config.yaml` plus the most liquid USDT pairs. Liquidity is not a profit forecast;
  the backtest is what tells you which pairs and setups actually pay.

## Setup (about 15 minutes, all in the browser)
1. **Telegram bot:** in Telegram, message `@BotFather`, send `/newbot`, follow the steps, copy the token.
   Send any message to your new bot, then open
   `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` and copy the number after `"chat":{"id":`.
2. **GitHub repo:** create a new **public** repo (public repos get unlimited free Actions minutes; a private one
   would run out at a 15 minute schedule). Upload every file from this folder, keeping the folders.
3. **Secrets:** repo Settings, Secrets and variables, Actions, New repository secret:
   `TELEGRAM_TOKEN` and `TELEGRAM_CHAT_ID`.
4. **Start:** Actions tab, enable workflows, open "scan", press "Run workflow". After that it runs every 15 minutes.

Tracked trades live in `state/state.json`, and every finished trade is added to `state/journal.csv`.

## Backtest before trusting it
Run on your own computer (PowerShell, inside this folder):

```powershell
python -m pip install -r requirements.txt
python -m bot.backtest BTCUSDT 4h
python -m bot.backtest ETHUSDT 1h
```

The line to watch is **Average result after fees**. Positive across many pairs and both timeframes is a
sign of an edge. Negative means the rules need work before any money goes in.

## Change settings
Everything is in `config.yaml`: your pairs, risk %, limits, balances, timeframes.
