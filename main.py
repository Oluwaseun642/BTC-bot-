# THX SPOT V1 SMART - TP +1% - DCA 50/50 - VOLATILE/CALM - FUTURES-AWARE - NO CUT LOSS
import os, time, threading, traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from bybit_client import bybit_get, bybit_post

def log(m): print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)
def env(k, d="0"): return os.getenv(k, d)

TP = 1.01
WICK_DROP = 200.0
WICK_RECOVER = 50.0

def usdt_bal():
    r = bybit_get("/v5/account/wallet-balance", {"accountType": "UNIFIED", "coin": "USDT"})
    try: return float(r["result"]["list"][0]["coin"][0]["walletBalance"])
    except: return 0.0

def btc_bal():
    r = bybit_get("/v5/account/wallet-balance", {"accountType": "UNIFIED", "coin": "BTC"})
    try: return float(r["result"]["list"][0]["coin"][0]["walletBalance"])
    except: return 0.0

def get_price_only():
    try:
        r = bybit_get("/v5/market/tickers", {"category": "spot", "symbol": "BTCUSDT"})
        return float(r["result"]["list"][0]["lastPrice"])
    except: return 0.0

def has_open_futures():
    # Check if you dey trade futures manually - if yes, spot bot go pause buy
    try:
        r = bybit_get("/v5/position/list", {"category": "linear", "symbol": "BTCUSDT"})
        lst = r.get("result", {}).get("list", [])
        for p in lst:
            if float(p.get("size", 0)) != 0:
                return True
        return False
    except: return False

def get_range_1h():
    # Get last 60 x 1m candles to know volatility
    try:
        r = bybit_get("/v5/market/kline", {"category": "spot", "symbol": "BTCUSDT", "interval": "1", "limit": "60"})
        lst = r.get("result", {}).get("list", [])
        if not lst: return 0, "NORMAL"
        highs = [float(c[2]) for c in lst]; lows = [float(c[3]) for c in lst]
        rng = max(highs) - min(lows)
        if rng > 800: return rng, "VOLATILE"
        if rng < 400: return rng, "CALM"
        return rng, "NORMAL"
    except: return 0, "NORMAL"

def spot_buy(usdt_amount):
    price = get_price_only()
    if price <= 0 or usdt_amount < 1.0: return None
    qty = round(usdt_amount / price, 6)
    if qty < 0.00001: return None
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": "BTCUSDT", "side": "Buy", "orderType": "Market", "qty": str(qty)})
    log(f"[SPOT-BUY] ${usdt_amount:.2f} -> {qty} BTC @ ~{price:.0f} resp={str(r)[:150]}")
    return r

def spot_sell_all():
    qty = btc_bal()
    if qty < 0.00001: return None
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": "BTCUSDT", "side": "Sell", "orderType": "Market", "qty": str(round(qty, 6))})
    log(f"[SPOT-SELL] {qty} BTC resp={str(r)[:150]}")
    return r

class H(BaseHTTPRequestHandler):
    def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
threading.Thread(target=lambda: HTTPServer(("0.0.0.0", int(os.getenv("PORT", "10000"))), H).serve_forever(), daemon=True).start()

def ping():
    import requests
    while True:
        try: requests.get(os.getenv("RENDER_EXTERNAL_URL", "http://localhost:10000"), timeout=5)
        except: pass
        time.sleep(60)
threading.Thread(target=ping, daemon=True).start()

avg_price = 0.0
total_btc = 0.0
total_spent = 0.0
session_high = 0.0
session_low = 999999.0
last_pileup_buy = 0.0

BAL = usdt_bal()
log(f"START SMART SPOT Bal ${BAL:.2f} | TP +1% | DCA 50/50 | Volatile/Calm | Futures-Aware")

while True:
    try:
        if env("PAUSE_BOT") == "1":
            time.sleep(7); continue
        price = get_price_only()
        if price == 0:
            time.sleep(7); continue
        BAL = usdt_bal(); BTC = btc_bal()
        rng, regime = get_range_1h()
        in_futures = has_open_futures()

        if session_high == 0: session_high = price; session_low = price
        session_high = max(session_high, price); session_low = min(session_low, price)
        is_wick = False
        # Calm days: $200 wick na pile-up. Volatile days: need $400 wick to avoid fake
        wick_need = 200.0 if regime == "CALM" else 400.0 if regime == "VOLATILE" else 250.0
        if session_high - session_low >= wick_need and price - session_low >= 50:
            if abs(price - last_pileup_buy) > 100: is_wick = True

        if BTC > 0.00001 and total_btc == 0:
            avg_price = price; total_btc = BTC; total_spent = BTC * price
        if BTC < 0.00001 and total_btc > 0:
            avg_price = 0; total_btc = 0; total_spent = 0; session_high = price; session_low = price; last_pileup_buy = 0

        # If you dey trade futures, no use USDT for spot buy, but still manage existing spot (TP sell)
        if in_futures and total_btc == 0:
            log(f"[FUTURES-ACTIVE] You dey trade futures, Spot bot dey wait | Regime {regime} Range ${rng:.0f} Price {price:.0f}")
            time.sleep(7); continue

        if total_btc > 0 and avg_price > 0:
            pnl_pct = (price - avg_price) / avg_price * 100
            if price >= avg_price * TP:
                log(f"[TP +1%] Avg {avg_price:.0f} Price {price:.0f} PnL +{pnl_pct:.2f}% Regime {regime} - SELL ALL")
                spot_sell_all(); avg_price = 0; total_btc = 0; total_spent = 0; session_high = price; session_low = price; last_pileup_buy = 0
            elif is_wick and BAL >= 1.0:
                # DCA: use remaining balance for pile-up
                buy_usdt = BAL  # remaining 50% if we did 50/50 enter
                before = BTC
                spot_buy(buy_usdt); time.sleep(2)
                after = btc_bal(); bought = max(0, after - before)
                if bought > 0:
                    total_spent += buy_usdt; total_btc += bought; avg_price = total_spent / total_btc
                    last_pileup_buy = price; session_high = price; session_low = price
                    log(f"[PILE-UP {regime}] Wick ${wick_need:.0f} Bought ${buy_usdt:.2f} @ {price:.0f} Avg now {avg_price:.0f}")
            else:
                log(f"[HOLD] Avg {avg_price:.0f} Price {price:.0f} PnL {pnl_pct:.2f}% BTC {total_btc:.6f} Bal ${BAL:.2f} Regime {regime} Range ${rng:.0f} Wick {'YES' if is_wick else 'no'} Futures {'YES' if in_futures else 'no'}")
            time.sleep(7); continue

        # NO POSITION
        if BAL >= 1.0:
            # VOLATILE: no buy immediately, wait for wick (dump/pump day, dangerous)
            # CALM/NORMAL: buy immediately, hunters active
            if regime == "VOLATILE" and not is_wick:
                log(f"[WAIT-VOLATILE] Range ${rng:.0f} too hot, wait for $400 wick | Price {price:.0f} Bal ${BAL:.2f}")
                time.sleep(7); continue
            # DCA 50/50: buy 50% now, keep 50% for pile-up
            buy_usdt = BAL * 0.5 if BAL >= 2 else BAL
            # Dynamic Qty: buy_usdt / price, as BAL grows, qty grows
            if buy_usdt >= 1.0:
                before = BTC
                spot_buy(buy_usdt); time.sleep(2)
                after = btc_bal(); bought = max(0, after - before)
                if bought > 0:
                    total_spent += buy_usdt; total_btc += bought; avg_price = total_spent / total_btc if total_btc > 0 else price
                    log(f"[ENTER {regime}] Bought ${buy_usdt:.2f} (50%) @ {price:.0f} Avg {avg_price:.0f} Reserve ${BAL-buy_usdt:.2f} for pile-up")
            time.sleep(7); continue

        log(f"[WAIT-MONEY] Bal ${BAL:.2f} need >=$1 | Price {price:.0f} Regime {regime}")
        time.sleep(7)
    except Exception as e:
        log(f"[ERR] {e}"); traceback.print_exc(); time.sleep(7)
