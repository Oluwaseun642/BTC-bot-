# THX GOLD V4.2 - XAUTUSDT SPOT - DATA ENGINE - RAPID TP $12 / $25 - DCA $10.00 per $35 DROP
import os, time, threading, traceback, datetime, math
import requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from bybit_client import bybit_get, bybit_post

def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)

def env(k, d="0"):
    return os.getenv(k, d)

# ---------- GOLD CONFIG ----------
SYMBOL = "XAUTUSDT"
COIN = "XAUT"
TP1_UP = 12.0   # +$12 up -> sell 50%
TP2_UP = 25.0   # +$25 up -> sell remaining 50%
TP_FULL_UP = 35.0
MIN_QTY = 0.001          # XAUT min qty - 3 decimals
MIN_ORDER_USDT = 10.00   # PATCHED V4.2: $4.00 -> $10.00 - Bybit 170140 fix
DCA_USDT = 10.00         # PATCHED V4.2: Buy $10.00 every $35 fall
DCA_DROP = 35.0
MAX_DCA_PER_DAY = 8
POLL_SEC = 7
COOLDOWN_AFTER_TP = 60

# ---------- BALANCE / PRICE ----------
def _coin_balance(coin):
    try:
        r = bybit_get("/v5/account/wallet-balance", {"accountType": "UNIFIED", "coin": coin})
        c = r["result"]["list"][0]["coin"][0]
        return float(c.get("availableToWithdraw") or c.get("availableBalance") or c.get("walletBalance") or 0)
    except Exception:
        return 0.0

def usdt_bal():
    return _coin_balance("USDT")

def gold_bal():
    return _coin_balance(COIN)

def get_price():
    try:
        r = bybit_get("/v5/market/tickers", {"category": "spot", "symbol": SYMBOL})
        return float(r["result"]["list"][0]["lastPrice"])
    except Exception:
        return 0.0

def has_open_futures():
    try:
        for sym in ["XAUTUSDT", "BTCUSDT"]:
            r = bybit_get("/v5/position/list", {"category": "linear", "symbol": sym})
            for p in r.get("result", {}).get("list", []):
                if float(p.get("size", 0)) != 0:
                    return True
        return False
    except Exception:
        return False

def get_range_1h():
    try:
        r = bybit_get("/v5/market/kline", {"category": "spot", "symbol": SYMBOL, "interval": "60", "limit": "1"})
        lst = r.get("result", {}).get("list", [])
        if not lst:
            return 0, "NORMAL"
        rng = float(lst[0][2]) - float(lst[0][3])
        if rng > 60:
            return rng, "VOLATILE"
        if rng < 20:
            return rng, "CALM"
        return rng, "NORMAL"
    except Exception:
        return 0, "NORMAL"

def get_trend_5m():
    try:
        r = bybit_get("/v5/market/kline", {"category": "spot", "symbol": SYMBOL, "interval": "1", "limit": "5"})
        lst = r.get("result", {}).get("list", [])
        if len(lst) < 2:
            return "FLAT", 0.0
        new = float(lst[0][4])
        old = float(lst[-1][4])
        diff = new - old
        if diff > 8:
            return "LONG", diff
        if diff < -8:
            return "SHORT", diff
        return "FLAT", diff
    except Exception:
        return "FLAT", 0.0

# ---------- DATA ENGINE ----------
def data_engine(price, avg_price, pnl_usd_up, trend, trend_diff, rng, regime, balance, total_gold, dca_count_today):
    hour = datetime.datetime.now(datetime.timezone.utc).hour + 1
    session = "ASIA"
    session_boost = 0
    if 9 <= hour < 13:
        session = "LONDON"
        session_boost = 10
    elif 14 <= hour < 19:
        session = "NEW_YORK"
        session_boost = 15
    elif 8 <= hour < 20:
        session = "LONDON_NY"
        session_boost = 5

    news_mode = False
    if regime == "VOLATILE" and rng > 60:
        news_mode = True

    if total_gold > 0 and avg_price > 0:
        up = price - avg_price
        if up >= TP2_UP:
            return "TP2", 95, f"Price +${up:.2f} >= TP2 ${TP2_UP} | {session} | NewsMode={news_mode}"
        if up >= TP1_UP:
            if trend == "LONG" and trend_diff > 15 and not news_mode:
                return "HOLD_FOR_TP2", 80, f"+${up:.2f} but LONG momentum strong, hold for TP2 | {session}"
            return "TP1", 90, f"Price +${up:.2f} >= TP1 ${TP1_UP} | Sell 50% | {session}"

    if trend == "SHORT":
        conf = 55 + session_boost
        return "WAIT_SHORT", conf, f"Trend SHORT {trend_diff:.2f} | Wait for $35 drop ladder | {session} NewsMode={news_mode}"
    if trend == "LONG":
        conf = 85 + session_boost
        if conf > 95:
            conf = 95
        return "BUY", conf, f"Trend LONG {trend_diff:.2f} | {session} | Range ${rng:.0f} {regime} NewsMode={news_mode}"
    conf = 70 + session_boost
    return "BUY", conf, f"Trend FLAT | {session} | Range ${rng:.0f} {regime} NewsMode={news_mode}"

# ---------- ORDERS ----------
def ceil_qty(qty):
    # Round UP to 3 decimals for BUY - so $10 no go drop to $8.50
    return math.ceil(qty * 1000) / 1000

def floor_qty(qty):
    # Round DOWN to 3 decimals for SELL - so we no sell pass wetin we get
    return math.floor(qty * 1000) / 1000

def spot_buy(usdt_amount):
    price = get_price()
    if price <= 0:
        return False
    if usdt_amount < MIN_ORDER_USDT:
        log(f"[SKIP-BUY] ${usdt_amount:.2f} below min ${MIN_ORDER_USDT:.2f}")
        return False
    qty = ceil_qty(usdt_amount / price)
    if qty < MIN_QTY:
        log(f"[SKIP-BUY] Qty {qty} below min {MIN_QTY}")
        return False
    # Double check value after ceil
    if qty * price < MIN_ORDER_USDT:
        qty = ceil_qty((MIN_ORDER_USDT + 0.5) / price)
    r = bybit_post("/v5/order/create", {
        "category": "spot", "symbol": SYMBOL, "side": "Buy",
        "orderType": "Market", "qty": str(qty)
    })
    if str(r.get("retCode")) != "0":
        log(f"[SPOT-BUY FAILED] ${usdt_amount:.2f} qty {qty} resp={str(r)[:250]}")
        return False
    log(f"[SPOT-BUY] ${usdt_amount:.2f} -> {qty} XAUT @ ~{price:.2f}")
    return True

def spot_sell_qty(qty_to_sell):
    qty = floor_qty(qty_to_sell)
    if qty < MIN_QTY:
        log(f"[SKIP-SELL] Qty {qty} below min {MIN_QTY}")
        return False
    r = bybit_post("/v5/order/create", {
        "category": "spot", "symbol": SYMBOL, "side": "Sell",
        "orderType": "Market", "qty": str(qty)
    })
    if str(r.get("retCode")) != "0":
        log(f"[SPOT-SELL FAILED] {qty} XAUT resp={str(r)[:250]}")
        return False
    log(f"[SPOT-SELL] {qty} XAUT sold")
    return True

def spot_sell_all():
    qty = gold_bal()
    return spot_sell_qty(qty)

# ---------- KEEP-ALIVE ----------
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")
    def log_message(self, *a):
        pass

threading.Thread(
    target=lambda: HTTPServer(("0.0.0.0", int(os.getenv("PORT", "10000"))), H).serve_forever(),
    daemon=True
).start()

def ping():
    url = os.getenv("RENDER_EXTERNAL_URL", "http://localhost:10000")
    while True:
        try:
            requests.get(url, timeout=5)
        except Exception:
            pass
        time.sleep(60)

threading.Thread(target=ping, daemon=True).start()

# ---------- STATE ----------
avg_price = 0.0
total_gold = 0.0
total_spent = 0.0
last_buy_price = 0.0
last_tp_time = 0.0
tp1_done = False
dca_today = 0
current_day = datetime.datetime.now().day

def reset_position():
    global avg_price, total_gold, total_spent, last_buy_price, tp1_done
    avg_price = 0.0
    total_gold = 0.0
    total_spent = 0.0
    last_buy_price = 0.0
    tp1_done = False

BAL = usdt_bal()
log(f"START GOLD V4.2 Bal ${BAL:.2f} | XAUTUSDT SPOT | DATA ENGINE | DCA $10.00 per $35 drop | TP1 +$12 50% TP2 +$25 rest | Cooldown 60s | No SL | News Trading ON")

# ---------- MAIN LOOP ----------
while True:
    try:
        if env("PAUSE_BOT") == "1":
            time.sleep(POLL_SEC)
            continue

        today = datetime.datetime.now().day
        if today != current_day:
            current_day = today
            dca_today = 0
            log(f"[NEW DAY] DCA count reset")

        price = get_price()
        if price == 0:
            time.sleep(POLL_SEC)
            continue

        BAL = usdt_bal()
        GOLD = gold_bal()
        rng, regime = get_range_1h()
        trend, trend_diff = get_trend_5m()
        in_futures = has_open_futures()

        if GOLD >= MIN_QTY and total_gold == 0:
            avg_price = price
            total_gold = GOLD
            total_spent = GOLD * price
            last_buy_price = price
            tp1_done = False
        if GOLD < MIN_QTY and total_gold > 0:
            reset_position()

        if in_futures and total_gold == 0:
            log(f"[FUTURES-ACTIVE] Waiting | Price {price:.2f}")
            time.sleep(POLL_SEC)
            continue

        if time.time() - last_tp_time < COOLDOWN_AFTER_TP and last_tp_time != 0:
            remain = int(COOLDOWN_AFTER_TP - (time.time() - last_tp_time))
            log(f"[COOLDOWN] {remain}s left | Trend {trend} {trend_diff:.2f} | Price {price:.2f} | DATA ENGINE checking LONG/SHORT")
            time.sleep(POLL_SEC)
            continue

        pnl_up = (price - avg_price) if avg_price > 0 else 0
        decision, conf, reason = data_engine(price, avg_price, pnl_up, trend, trend_diff, rng, regime, BAL, total_gold, dca_today)
        log(f"[DATA ENGINE] {decision} Conf {conf}% | {reason}")

        if total_gold > 0 and avg_price > 0:
            up = price - avg_price

            if decision == "TP2":
                log(f"[TP2 +${up:.2f}] Avg {avg_price:.2f} Price {price:.2f} - SELL REST")
                if spot_sell_all():
                    reset_position()
                    last_tp_time = time.time()

            elif decision == "TP1" and not tp1_done:
                sell_qty = total_gold * 0.5
                if total_gold - sell_qty < MIN_QTY:
                    sell_qty = total_gold
                    log(f"[TP1 PATCH] Remaining < min qty, sell ALL instead of 50%")
                elif sell_qty * price < MIN_ORDER_USDT:
                    sell_qty = total_gold
                    log(f"[TP1 PATCH] 50% sell ${sell_qty * price:.2f} < min ${MIN_ORDER_USDT:.2f}, sell ALL instead")
                before = GOLD
                if spot_sell_qty(sell_qty):
                    time.sleep(2)
                    after = gold_bal()
                    sold = max(0, before - after)
                    if sold > 0:
                        if sold >= total_gold - 0.0001:
                            reset_position()
                            last_tp_time = time.time()
                            log(f"[TP1 ALL SOLD] Sold all via TP1 patch @ {price:.2f}")
                        else:
                            total_gold -= sold
                            total_spent = total_gold * avg_price
                            tp1_done = True
                            log(f"[TP1 DONE] Sold 50% @ {price:.2f} | Remaining {total_gold:.4f} XAUT | Avg still {avg_price:.2f} | Waiting TP2 +$25")

            elif decision == "HOLD_FOR_TP2":
                log(f"[HOLD FOR TP2] Up +${up:.2f} Avg {avg_price:.2f} Price {price:.2f} Trend LONG - Waiting TP2")

            elif last_buy_price > 0 and price <= last_buy_price - DCA_DROP and BAL >= MIN_ORDER_USDT and dca_today < MAX_DCA_PER_DAY and decision == "BUY":
                before = GOLD
                if spot_buy(DCA_USDT):
                    time.sleep(2)
                    after = gold_bal()
                    bought = max(0, after - before)
                    if bought > 0:
                        total_spent += DCA_USDT
                        total_gold += bought
                        avg_price = total_spent / total_gold
                        last_buy_price = price
                        dca_today += 1
                        tp1_done = False
                        log(f"[DCA $10.00] Fell $35 | Bought @ {price:.2f} Avg now {avg_price:.2f} DCA today {dca_today}/{MAX_DCA_PER_DAY}")

            elif dca_today >= MAX_DCA_PER_DAY:
                log(f"[HOLD] Max DCA today reached {dca_today}/{MAX_DCA_PER_DAY} | Avg {avg_price:.2f} Price {price:.2f} Up +${up:.2f}")

            else:
                log(f"[HOLD] Avg {avg_price:.2f} Price {price:.2f} Up +${up:.2f} GOLD {total_gold:.4f} Bal ${BAL:.2f} Next DCA at {last_buy_price - DCA_DROP:.2f} TP1 at {avg_price + TP1_UP:.2f}")

            time.sleep(POLL_SEC)
            continue

        if decision == "BUY" and conf >= 60 and BAL >= MIN_ORDER_USDT:
            before = GOLD
            if spot_buy(DCA_USDT):
                time.sleep(2)
                after = gold_bal()
                bought = max(0, after - before)
                if bought > 0:
                    total_spent += DCA_USDT
                    total_gold += bought
                    avg_price = total_spent / total_gold if total_gold > 0 else price
                    last_buy_price = price
                    dca_today += 1
                    log(f"[ENTER] DATA ENGINE BUY Conf {conf}% Bought ${DCA_USDT:.2f} @ {price:.2f} Avg {avg_price:.2f}")
        elif decision == "WAIT_SHORT":
            log(f"[WAIT] DATA ENGINE says WAIT_SHORT | Trend {trend} | Price {price:.2f} Bal ${BAL:.2f}")
        else:
            log(f"[WAIT] Conf {conf}% low or Bal ${BAL:.2f} below min | Price {price:.2f} Decision {decision}")

        time.sleep(POLL_SEC)

    except Exception as e:
        log(f"[ERR] {e}")
        traceback.print_exc()
        time.sleep(POLL_SEC)
