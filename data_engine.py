# THX MULTI V5.1 - 11 PAIRS SPOT - DATA ENGINE PATCHED IN
# No max trade, No max loss, No max DCA - Seamless
# Bot go fetch Bybit min for all 11 and log total needed
import os, time, threading, traceback, datetime, math
import requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from bybit_client import bybit_get, bybit_post

def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)

def env(k, d="0"):
    return os.getenv(k, d)

# ---------- 1. PAIRS IN PRIORITY ORDER ----------
PRIORITY = [
    ("XAUTUSDT", "XAUT", 12.0, 25.0, 35.0),
    ("BTCUSDT", "BTC", 300.0, 600.0, 800.0),
    ("ETHUSDT", "ETH", 15.0, 30.0, 40.0),
    ("PAXGUSDT", "PAXG", 12.0, 25.0, 35.0),
    ("SOLUSDT", "SOL", 1.5, 3.0, 4.0),
    ("BNBUSDT", "BNB", 6.0, 12.0, 15.0),
    ("XRPUSDT", "XRP", 0.02, 0.04, 0.05),
    ("LINKUSDT", "LINK", 0.12, 0.25, 0.30),
    ("HYPEUSDT", "HYPE", 0.8, 1.6, 2.0),
    ("ZECUSDT", "ZEC", 12.0, 25.0, 30.0),
    ("DOGEUSDT", "DOGE", 0.001, 0.002, 0.0025),
]
SYMBOLS = [s for s,_,_,_,_ in PRIORITY]
CFG = {s: {"coin": c, "tp1": t1, "tp2": t2, "dca_drop": d} for s,c,t1,t2,d in PRIORITY}

POLL_SEC = 7
COOLDOWN_AFTER_TP = 60

# ---------- 2. AUTO-FETCH BYBIT MIN + LOG TOTAL NEEDED ----------
RULES = {}
def fetch_all_mins():
    log("========== FETCHING BYBIT MINIMUMS FOR ALL 11 ==========")
    total_need = 0.0
    for sym in SYMBOLS:
        try:
            r = bybit_get("/v5/market/instruments-info", {"category": "spot", "symbol": sym})
            item = r["result"]["list"][0]
            lot = item["lotSizeFilter"]
            min_amt = float(lot["minOrderAmt"])
            base_prec = float(lot["basePrecision"])
            tick = float(item["priceFilter"]["tickSize"])
        except Exception as e:
            log(f"[MIN-FAIL] {sym} {e} - fallback $10")
            min_amt, base_prec, tick = 10.0, 0.001, 0.01
        RULES[sym] = {"min_amt": min_amt, "base_prec": base_prec, "tick": tick}
        total_need += min_amt
        log(f"[BYBIT MIN] {sym} min=${min_amt:.2f} basePrec={base_prec} tick={tick}")
    log(f"========== TOTAL NEEDED TO TRADE ALL 11 = ${total_need:.2f} ==========")
    log(f"[TOP-UP GUIDE] Balance < ${total_need:.2f}? Bot go trade top ones wey fit. Add ${total_need:.2f} to trade ALL.")
    return total_need

TOTAL_NEED = fetch_all_mins()

# ---------- BALANCE / PRICE ----------
def _coin_balance(coin):
    try:
        r = bybit_get("/v5/account/wallet-balance", {"accountType": "UNIFIED", "coin": coin})
        c = r["result"]["list"][0]["coin"][0]
        return float(c.get("availableToWithdraw") or c.get("availableBalance") or c.get("walletBalance") or 0)
    except Exception:
        return 0.0

def usdt_bal(): return _coin_balance("USDT")
def coin_bal(coin): return _coin_balance(coin)

def get_price(sym):
    try:
        r = bybit_get("/v5/market/tickers", {"category": "spot", "symbol": sym})
        return float(r["result"]["list"][0]["lastPrice"])
    except Exception: return 0.0

def get_klines(sym, interval, limit):
    try:
        r = bybit_get("/v5/market/kline", {"category": "spot", "symbol": sym, "interval": interval, "limit": str(limit)})
        return r.get("result", {}).get("list", [])
    except Exception: return []

def get_range_1h(sym):
    lst = get_klines(sym, "60", 1)
    if not lst: return 0, "NORMAL"
    high, low = float(lst[0][2]), float(lst[0][3])
    rng = high - low
    pct = rng / low * 100 if low > 0 else 0
    # FIXED: % not $60 - so XRP/DOGE fit too
    if pct > 1.5: return rng, "VOLATILE"
    if pct < 0.4: return rng, "CALM"
    return rng, "NORMAL"

def get_trend_5m(sym):
    lst = get_klines(sym, "1", 5)
    if len(lst) < 2: return "FLAT", 0.0
    new, old = float(lst[0][4]), float(lst[-1][4])
    pct = (new - old) / old * 100 if old > 0 else 0
    # FIXED: % not $8 - so $0.05 coins fit too
    if pct > 0.25: return "LONG", pct
    if pct < -0.25: return "SHORT", pct
    return "FLAT", pct

def has_open_futures():
    try:
        for sym in ["XAUTUSDT", "BTCUSDT"]:
            r = bybit_get("/v5/position/list", {"category": "linear", "symbol": sym})
            for p in r.get("result", {}).get("list", []):
                if float(p.get("size", 0)) != 0: return True
        return False
    except Exception: return False

# ---------- DATA ENGINE PATCHED IN - PILE-UP + NEWS + WORLDWIDE ----------
def get_session():
    hour = datetime.datetime.now(datetime.timezone.utc).hour + 1
    if 9 <= hour < 13: return "LONDON", 10
    if 14 <= hour < 19: return "NEW_YORK", 15
    if 8 <= hour < 20: return "LONDON_NY", 5
    return "ASIA", 0

def worldwide_direction():
    # BTC dump + GOLD pump = RISK_OFF, favour GOLD/PAXG, avoid BTC/alts
    # BTC pump + GOLD flat/long = RISK_ON, favour BTC/ETH/SOL
    try:
        btc_trend, _ = get_trend_5m("BTCUSDT")
        gold_trend, _ = get_trend_5m("XAUTUSDT")
        if btc_trend == "SHORT" and gold_trend == "LONG": return "RISK_OFF"
        if btc_trend == "LONG": return "RISK_ON"
    except Exception: pass
    return "MIXED"

def pile_up_hunter(sym):
    # Catch wicks: price touch same low 2+ times in 5 mins and bounce = hunter signal
    # Only valid if wick go give TP over fees - checked in main loop via fee check
    try:
        lst = get_klines(sym, "1", 5)
        if len(lst) < 3: return False
        lows = [float(c[3]) for c in lst]
        low = min(lows)
        touches = sum(1 for x in lows if abs(x - low) / low < 0.0005) if low > 0 else 0
        last_close = float(lst[0][4])
        bounce = last_close > low  # bouncing off low
        return touches >= 2 and bounce
    except Exception: return False

def news_pump_detector(sym, rng, regime, trend, session):
    # VOLATILE + LONG + LONDON/NY = pump/news likely
    if regime == "VOLATILE" and trend == "LONG" and session in ("LONDON", "NEW_YORK", "LONDON_NY"):
        return "PUMP", 95
    if regime == "VOLATILE" and trend == "SHORT":
        return "DUMP", 20
    return "NORMAL", 70

def data_engine(sym, price, avg_price, trend, trend_diff, rng, regime, balance, total_qty):
    session, boost = get_session()
    world = worldwide_direction()
    pump, pump_conf = news_pump_detector(sym, rng, regime, trend, session)
    hunter = pile_up_hunter(sym)

    # Worldwide filter: no trade against global direction
    if world == "RISK_OFF" and sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT", "DOGEUSDT", "HYPEUSDT", "ZECUSDT", "LINKUSDT"):
        if trend == "SHORT":
            return "WAIT_SHORT", 30, f"RISK_OFF Worldwide BTC dump + GOLD pump | {sym} SHORT - wait | {session} Pump={pump} Hunter={hunter}"
    if world == "RISK_OFF" and sym in ("XAUTUSDT", "PAXGUSDT"):
        boost += 10  # favour gold in risk-off

    if pump == "PUMP":
        return "BUY", 95, f"PUMP News {session} | Hunter={hunter} | World={world} | Range {regime} Trend {trend} {trend_diff:.3f}%"
    if pump == "DUMP":
        return "WAIT_SHORT", 30, f"DUMP News {session} | Hunter={hunter} | World={world} | Trend {trend}"

    if trend == "SHORT":
        # Hunter can override SHORT if wick bounce - e go catch bottom wick
        if hunter:
            return "BUY", 75, f"HUNTER Bottom wick touches 2+ + bounce | {session} World={world} | Trend SHORT but pile-up"
        return "WAIT_SHORT", 55 + boost, f"SHORT {trend_diff:.3f}% | {session} World={world} Hunter={hunter}"
    if trend == "LONG":
        return "BUY", min(95, 85 + boost), f"LONG {trend_diff:.3f}% | {session} World={world} Hunter={hunter} Range {regime}"
    # FLAT + Hunter = buy the pile-up
    if hunter:
        return "BUY", 80, f"HUNTER Pile-up FLAT + bounce | {session} World={world}"
    return "BUY", 70 + boost, f"FLAT | {session} World={world} Hunter={hunter} Range {regime}"

# ---------- ORDERS ----------
def ceil_qty(qty, base_prec):
    if base_prec >= 1: return math.ceil(qty)
    dec = -int(math.floor(math.log10(base_prec)))
    return math.ceil(qty * (10**dec)) / (10**dec)

def floor_qty(qty, base_prec):
    if base_prec >= 1: return math.floor(qty)
    dec = -int(math.floor(math.log10(base_prec)))
    return math.floor(qty * (10**dec)) / (10**dec)

def spot_buy(sym, usdt_amount):
    rule = RULES[sym]
    price = get_price(sym)
    if price <= 0: return False
    if usdt_amount < rule["min_amt"]:
        log(f"[SKIP-BUY] {sym} ${usdt_amount:.2f} below Bybit min ${rule['min_amt']:.2f}")
        return False
    qty = ceil_qty(usdt_amount / price, rule["base_prec"])
    if qty * price < rule["min_amt"]:
        qty = ceil_qty((rule["min_amt"] + 0.5) / price, rule["base_prec"])
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": sym, "side": "Buy", "orderType": "Market", "qty": str(qty)})
    if str(r.get("retCode")) != "0":
        log(f"[BUY FAILED] {sym} ${usdt_amount:.2f} qty {qty} resp={str(r)[:250]}")
        return False
    log(f"[BUY] {sym} ${usdt_amount:.2f} -> {qty} @ ~{price:.4f}")
    return True

def spot_sell_qty(sym, qty_to_sell):
    rule = RULES[sym]
    qty = floor_qty(qty_to_sell, rule["base_prec"])
    if qty <= 0: return False
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": sym, "side": "Sell", "orderType": "Market", "qty": str(qty)})
    if str(r.get("retCode")) != "0":
        log(f"[SELL FAILED] {sym} {qty} resp={str(r)[:250]}")
        return False
    log(f"[SELL] {sym} {qty} sold")
    return True

# ---------- KEEP-ALIVE ----------
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
threading.Thread(target=lambda: HTTPServer(("0.0.0.0", int(os.getenv("PORT", "10000"))), H).serve_forever(), daemon=True).start()
def ping():
    url = os.getenv("RENDER_EXTERNAL_URL", "http://localhost:10000")
    while True:
        try: requests.get(url, timeout=5)
        except Exception: pass
        time.sleep(60)
threading.Thread(target=ping, daemon=True).start()

# ---------- STATE PER COIN ----------
STATE = {s: {"avg": 0.0, "qty": 0.0, "spent": 0.0, "last_buy": 0.0, "tp1_done": False, "last_tp": 0.0} for s in SYMBOLS}
def reset_state(sym):
    STATE[sym] = {"avg": 0.0, "qty": 0.0, "spent": 0.0, "last_buy": 0.0, "tp1_done": False, "last_tp": STATE[sym]["last_tp"]}

BAL = usdt_bal()
log(f"START MULTI V5.1 Bal ${BAL:.2f} | 11 PAIRS SPOT | Need ${TOTAL_NEED:.2f} to trade ALL | No Max Trade / No Max Loss / No Max DCA | Data Engine Patched: Hunter + News + Worldwide")

# ---------- MAIN LOOP ----------
while True:
    try:
        if env("PAUSE_BOT") == "1":
            time.sleep(POLL_SEC); continue
        BAL = usdt_bal()
        in_futures = has_open_futures()
        share = BAL / len(SYMBOLS) if BAL > 0 else 0

        for sym in SYMBOLS:
            cfg = CFG[sym]; rule = RULES[sym]; st = STATE[sym]; coin = cfg["coin"]
            price = get_price(sym)
            if price == 0: continue
            held = coin_bal(coin)
            if held >= rule["base_prec"] and st["qty"] == 0:
                st["avg"] = price; st["qty"] = held; st["spent"] = held * price; st["last_buy"] = price; st["tp1_done"] = False
            if held < rule["base_prec"] and st["qty"] > 0:
                reset_state(sym); st = STATE[sym]
            if in_futures and st["qty"] == 0: continue
            if time.time() - st["last_tp"] < COOLDOWN_AFTER_TP and st["last_tp"] != 0: continue

            rng, regime = get_range_1h(sym)
            trend, tdiff = get_trend_5m(sym)
            decision, conf, reason = data_engine(sym, price, st["avg"], trend, tdiff, rng, regime, BAL, st["qty"])

            if st["qty"] > 0 and st["avg"] > 0:
                up = price - st["avg"]
                if up >= cfg["tp2"]: decision = "TP2"
                elif up >= cfg["tp1"]: decision = "TP1"
                log(f"[DATA] {sym} {decision} Conf {conf}% | {reason} | Up +${up:.4f} Avg {st['avg']:.4f} Price {price:.4f}")
                if decision == "TP2":
                    fee = st["spent"] * 0.002
                    if up * st["qty"] < fee:
                        log(f"[HOLD TP2] {sym} profit ${up*st['qty']:.4f} < fee ${fee:.4f} - hold, no sell at loss"); continue
                    if spot_sell_qty(sym, held):
                        reset_state(sym); STATE[sym]["last_tp"] = time.time()
                elif decision == "TP1" and not st["tp1_done"]:
                    fee = st["spent"] * 0.002
                    profit_50 = up * st["qty"] * 0.5
                    # Pile-Up rule: TP must pass fee + $0.01, else hold for TP2
                    if profit_50 < fee + 0.01:
                        log(f"[HOLD TP1] {sym} 50% profit ${profit_50:.4f} < fee+0.01 ${fee+0.01:.4f} - hold for TP2"); continue
                    sell_qty = st["qty"] * 0.5
                    if st["qty"] - sell_qty < rule["base_prec"] or sell_qty * price < rule["min_amt"]:
                        sell_qty = st["qty"]; log(f"[TP1 PATCH] {sym} sell ALL - 50% below min")
                    before = held
                    if spot_sell_qty(sym, sell_qty):
                        time.sleep(2); after = coin_bal(coin); sold = max(0, before - after)
                        if sold > 0:
                            if sold >= st["qty"] - 0.0001:
                                reset_state(sym); STATE[sym]["last_tp"] = time.time()
                            else:
                                st["qty"] -= sold; st["spent"] = st["qty"] * st["avg"]; st["tp1_done"] = True
                elif st["last_buy"] > 0 and price <= st["last_buy"] - cfg["dca_drop"]:
                    use = max(share, rule["min_amt"]); use = min(use, BAL)
                    if BAL < rule["min_amt"]:
                        log(f"[SKIP DCA] {sym} Bal ${BAL:.2f} < min ${rule['min_amt']:.2f} - queue"); continue
                    if use < rule["min_amt"]: continue
                    if decision == "BUY" or trend != "SHORT":
                        before = held
                        if spot_buy(sym, use):
                            time.sleep(2); after = coin_bal(coin); bought = max(0, after - before)
                            if bought > 0:
                                st["spent"] += use; st["qty"] += bought; st["avg"] = st["spent"] / st["qty"]; st["last_buy"] = price; st["tp1_done"] = False
                                log(f"[DCA] {sym} Fell ${cfg['dca_drop']} Bought ${use:.2f} @ {price:.4f} Avg {st['avg']:.4f} - NO MAX")
                else:
                    log(f"[HOLD] {sym} Avg {st['avg']:.4f} Price {price:.4f} Up +${up:.4f} Next DCA {st['last_buy']-cfg['dca_drop']:.4f} TP1 {st['avg']+cfg['tp1']:.4f}")
                continue

            if decision == "BUY" and conf >= 60:
                if BAL < rule["min_amt"]:
                    log(f"[SKIP ENTER] {sym} Bal ${BAL:.2f} < min ${rule['min_amt']:.2f} - using money for accessible ones, queue this"); continue
                use = max(share, rule["min_amt"]); use = min(use, BAL)
                if use < rule["min_amt"]: continue
                before = held
                if spot_buy(sym, use):
                    time.sleep(2); after = coin_bal(coin); bought = max(0, after - before)
                    if bought > 0:
                        st["spent"] += use; st["qty"] += bought; st["avg"] = st["spent"]/st["qty"] if st["qty"]>0 else price; st["last_buy"] = price
                        log(f"[ENTER] {sym} BUY Conf {conf}% ${use:.2f} @ {price:.4f} Avg {st['avg']:.4f}")
            elif decision == "WAIT_SHORT":
                log(f"[WAIT] {sym} WAIT_SHORT | Price {price:.4f} Bal ${BAL:.2f}")
            else:
                log(f"[WAIT] {sym} Conf {conf}% Bal ${BAL:.2f} Price {price:.4f} Decision {decision}")
        time.sleep(POLL_SEC)
    except Exception as e:
        log(f"[ERR] {e}"); traceback.print_exc(); time.sleep(POLL_SEC)
