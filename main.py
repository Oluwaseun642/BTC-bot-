# THX SPOT V2 - REAL - TP +1% - DCA 50/50 - VOLATILE/CALM - FUTURES-AWARE - NO CUT LOSS
import os, time, threading, traceback
import requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from bybit_client import bybit_get, bybit_post

def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)

def env(k, d="0"):
    return os.getenv(k, d)

TP = 1.01
MIN_QTY = 0.0001          # Bybit BTCUSDT Spot minimum quantity
MIN_ORDER_USDT = 6.50     # 0.0001 BTC at ~$60k + fee buffer. Do not buy below this.
POLL_SEC = 7
WICK_RECOVER = 50.0

# ---------- BALANCE / PRICE ----------

def _coin_balance(coin):
    try:
        r = bybit_get("/v5/account/wallet-balance", {"accountType": "UNIFIED", "coin": coin})
        c = r["result"]["list"][0]["coin"][0]
        # FIX: Use available balance, not walletBalance (walletBalance includes locked funds)
        return float(c.get("availableToWithdraw") or c.get("availableBalance") or c.get("walletBalance") or 0)
    except Exception:
        return 0.0

def usdt_bal():
    return _coin_balance("USDT")

def btc_bal():
    return _coin_balance("BTC")

def get_price():
    try:
        r = bybit_get("/v5/market/tickers", {"category": "spot", "symbol": "BTCUSDT"})
        return float(r["result"]["list"][0]["lastPrice"])
    except Exception:
        return 0.0

def has_open_futures():
    try:
        r = bybit_get("/v5/position/list", {"category": "linear", "symbol": "BTCUSDT"})
        for p in r.get("result", {}).get("list", []):
            if float(p.get("size", 0)) != 0:
                return True
        return False
    except Exception:
        return False

def get_range_1h():
    try:
        r = bybit_get("/v5/market/kline", {"category": "spot", "symbol": "BTCUSDT", "interval": "1", "limit": "60"})
        lst = r.get("result", {}).get("list", [])
        if not lst:
            return 0, "NORMAL"
        highs = [float(c[2]) for c in lst]
        lows = [float(c[3]) for c in lst]
        rng = max(highs) - min(lows)
        if rng > 800:
            return rng, "VOLATILE"
        if rng < 400:
            return rng, "CALM"
        return rng, "NORMAL"
    except Exception:
        return 0, "NORMAL"

# ---------- ORDERS ----------

def spot_buy(usdt_amount):
    """Returns True only if Bybit actually accepted the order."""
    price = get_price()
    if price <= 0:
        return False
    # FIX: Enforce Bybit minimum order value before calling API
    if usdt_amount < MIN_ORDER_USDT:
        log(f"[SKIP-BUY] ${usdt_amount:.2f} below Bybit min ~${MIN_ORDER_USDT:.2f} for BTC")
        return False
    qty = round(usdt_amount / price, 6)
    # FIX: Old code used 0.00001, Bybit requires 0.0001
    if qty < MIN_QTY:
        log(f"[SKIP-BUY] Qty {qty} below Bybit min {MIN_QTY}")
        return False
    r = bybit_post("/v5/order/create", {
        "category": "spot", "symbol": "BTCUSDT", "side": "Buy",
        "orderType": "Market", "qty": str(qty)
    })
    # FIX: Old code never checked retCode, so failed orders looked like success
    if str(r.get("retCode")) != "0":
        log(f"[SPOT-BUY FAILED] ${usdt_amount:.2f} -> {qty} BTC @ ~{price:.0f} resp={str(r)[:200]}")
        return False
    log(f"[SPOT-BUY] ${usdt_amount:.2f} -> {qty} BTC @ ~{price:.0f}")
    return True

def spot_sell_all():
    """Returns True only if Bybit actually accepted the order."""
    qty = btc_bal()
    if qty < MIN_QTY:
        log(f"[SKIP-SELL] BTC {qty:.6f} below Bybit min {MIN_QTY}")
        return False
    r = bybit_post("/v5/order/create", {
        "category": "spot", "symbol": "BTCUSDT", "side": "Sell",
        "orderType": "Market", "qty": str(round(qty, 6))
    })
    if str(r.get("retCode")) != "0":
        log(f"[SPOT-SELL FAILED] {qty} BTC resp={str(r)[:200]}")
        return False
    log(f"[SPOT-SELL] {qty} BTC sold")
    return True

# ---------- KEEP-ALIVE SERVER ----------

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
total_btc = 0.0
total_spent = 0.0
session_high = 0.0
session_low = 999999.0
last_pileup_buy = 0.0

def reset_position(price):
    global avg_price, total_btc, total_spent, session_high, session_low, last_pileup_buy
    avg_price = 0.0
    total_btc = 0.0
    total_spent = 0.0
    session_high = price
    session_low = price
    last_pileup_buy = 0.0

BAL = usdt_bal()
log(f"START SMART SPOT V2 Bal ${BAL:.2f} | TP +1% | DCA 50/50 | Min Order ${MIN_ORDER_USDT:.2f} | Futures-Aware")

# ---------- MAIN LOOP ----------

while True:
    try:
        if env("PAUSE_BOT") == "1":
            time.sleep(POLL_SEC)
            continue

        price = get_price()
        if price == 0:
            time.sleep(POLL_SEC)
            continue

        BAL = usdt_bal()
        BTC = btc_bal()
        rng, regime = get_range_1h()
        in_futures = has_open_futures()

        if session_high == 0:
            session_high = price
            session_low = price
        session_high = max(session_high, price)
        session_low = min(session_low, price)

        # Wick detection
        wick_need = 200.0 if regime == "CALM" else 400.0 if regime == "VOLATILE" else 250.0
        is_wick = False
        if session_high - session_low >= wick_need and price - session_low >= WICK_RECOVER:
            if abs(price - last_pileup_buy) > 100:
                is_wick = True

        # Sync state with real wallet (fixes old race condition: only adopt manual BTC once)
        if BTC >= MIN_QTY and total_btc == 0:
            avg_price = price
            total_btc = BTC
            total_spent = BTC * price
        if BTC < MIN_QTY and total_btc > 0:
            reset_position(price)

        # Futures active: do not open new Spot buys, but still manage existing Spot position
        if in_futures and total_btc == 0:
            log(f"[FUTURES-ACTIVE] Waiting | Regime {regime} Range ${rng:.0f} Price {price:.0f}")
            time.sleep(POLL_SEC)
            continue

        # --- HAVE POSITION ---
        if total_btc > 0 and avg_price > 0:
            pnl_pct = (price - avg_price) / avg_price * 100

            if price >= avg_price * TP:
                log(f"[TP +1%] Avg {avg_price:.0f} Price {price:.0f} PnL +{pnl_pct:.2f}% Regime {regime} - SELL ALL")
                if spot_sell_all():
                    reset_position(price)

            elif is_wick and BAL >= MIN_ORDER_USDT:
                # PILE-UP: use remaining 50% reserve
                buy_usdt = BAL
                before = BTC
                if spot_buy(buy_usdt):
                    time.sleep(2)
                    after = btc_bal()
                    bought = max(0, after - before)
                    if bought > 0:
                        total_spent += buy_usdt
                        total_btc += bought
                        avg_price = total_spent / total_btc
                        last_pileup_buy = price
                        session_high = price
                        session_low = price
                        log(f"[PILE-UP {regime}] Wick ${wick_need:.0f} Bought ${buy_usdt:.2f} @ {price:.0f} Avg now {avg_price:.0f}")

            else:
                log(f"[HOLD] Avg {avg_price:.0f} Price {price:.0f} PnL {pnl_pct:.2f}% BTC {total_btc:.6f} Bal ${BAL:.2f} Regime {regime} Range ${rng:.0f} Wick {'YES' if is_wick else 'no'}")

            time.sleep(POLL_SEC)
            continue

        # --- NO POSITION ---
        if regime == "VOLATILE" and not is_wick:
            log(f"[WAIT-VOLATILE] Range ${rng:.0f} too hot, wait for ${wick_need:.0f} wick | Price {price:.0f} Bal ${BAL:.2f}")
            time.sleep(POLL_SEC)
            continue

        # DCA 50/50 - KEPT AS YOU ASKED
        # With $5.13, 50% = $2.57, which is below Bybit min, so bot will now SKIP cleanly
        # instead of spamming failed orders. Once you add funds to $13+, 50% = $6.50+ and it will buy.
        buy_usdt = BAL * 0.5
        if buy_usdt >= MIN_ORDER_USDT:
            before = BTC
            if spot_buy(buy_usdt):
                time.sleep(2)
                after = btc_bal()
                bought = max(0, after - before)
                if bought > 0:
                    total_spent += buy_usdt
                    total_btc += bought
                    avg_price = total_spent / total_btc if total_btc > 0 else price
                    log(f"[ENTER {regime}] Bought ${buy_usdt:.2f} (50%) @ {price:.0f} Avg {avg_price:.0f} Reserve ${BAL - buy_usdt:.2f} for pile-up")
        else:
            log(f"[WAIT-MONEY] Bal ${BAL:.2f} | 50% = ${buy_usdt:.2f} below min ${MIN_ORDER_USDT:.2f} | Need Bal >= $13.00 for 50/50 | Price {price:.0f} Regime {regime}")

        time.sleep(POLL_SEC)

    except Exception as e:
        log(f"[ERR] {e}")
        traceback.print_exc()
        time.sleep(POLL_SEC)
