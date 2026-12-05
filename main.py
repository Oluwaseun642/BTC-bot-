# THX MULTI V6.4 - MAIN.PY - HANDS ONLY - SPLIT FROM V5
# NO brain inside. Brain na data_engine.py V19.4 (No Flip).
# NO flip. NO dead code. NO hardcoded SHORT - direction na live from data_engine.
# PATCH V6.4: (1) JOB2 scan ALL 11, no break on WAIT_SHORT (2) Alive: POLL 5s, Cooldown 30s, catch PILE/HUNTER pump + rapid TP over fees
import os, time, threading, traceback, datetime, math
import requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from bybit_client import bybit_get, bybit_post
from data_engine import get_signal, get_price_and_candles

def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)

def env(k, d="0"):
    return os.getenv(k, d)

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
SYMBOLS = [s for s, _, _, _, _ in PRIORITY]
CFG = {s: {"coin": c, "tp1": t1, "tp2": t2, "dca_drop": d} for s, c, t1, t2, d in PRIORITY}

POLL_SEC = 5
COOLDOWN_AFTER_TP = 30
ENTER_PCT = 0.60
TP1_PCT = 0.005
TP2_PCT = 0.01
DCA_PCT = 0.008
FEE_PCT = 0.002
MIN_LOG_EVERY = 120
LAST_MIN_LOG = 0
MAX_OPEN = 3

RULES = {}
LAST_PRICE = {}

def _coin_balance(coin):
    try:
        r = bybit_get("/v5/account/wallet-balance", {"accountType": "UNIFIED", "coin": coin})
        c = r["result"]["list"][0]["coin"][0]
        return float(c.get("availableToWithdraw") or c.get("availableBalance") or c.get("walletBalance") or 0)
    except Exception:
        return 0.0

def usdt_bal(): return _coin_balance("USDT")
def coin_bal(coin): return _coin_balance(coin)

def fetch_all_mins():
    log("========== SYNCING BYBIT MIN - ONE BY ONE ==========")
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
        time.sleep(0.2)
    bal_now = usdt_bal()
    need_add = max(0, total_need - bal_now)
    log(f"========== TOTAL NEEDED TO TRADE ALL 11 = ${total_need:.2f} ==========")
    log(f"[BALANCE] You get ${bal_now:.2f} | Need ${total_need:.2f} | Add ${need_add:.2f} USDT to trade ALL")
    if need_add > 0:
        log(f"[TOP-UP GUIDE] Buy ${need_add:.2f} USDT (P2P / Deposit) to unlock all 11. Bot go trade accessible ones now.")
    else:
        log(f"[TOP-UP GUIDE] Balance don reach. Bot go trade ALL 11.")
    return total_need

TOTAL_NEED = fetch_all_mins()

def log_mins_balance():
    bal_now = usdt_bal()
    total_need = sum(RULES[s]["min_amt"] for s in SYMBOLS)
    need_add_total = max(0, total_need - bal_now)
    log(f"========== MIN CHECK - EVERY 2 MIN ==========")
    for sym in SYMBOLS:
        rule = RULES[sym]
        min_usdt = rule["min_amt"]
        price = get_price(sym)
        min_qty = (min_usdt / price) if price > 0 else 0
        need_this_coin = max(0, min_usdt - bal_now)
        status = "UNLOCKED ✅" if bal_now >= min_usdt else f"LOCKED 🔒 Add ${need_this_coin:.2f}"
        log(f"[MIN] {sym} min=${min_usdt:.2f} | Price ${price:.4f} | MinQty {min_qty:.6f} | You get ${bal_now:.2f} | Need ${min_usdt:.2f} | Add ${need_this_coin:.2f} | {status}")
    log(f"========== TOTAL NEEDED TO TRADE ALL 11 = ${total_need:.2f} ==========")
    log(f"[BALANCE] You get ${bal_now:.2f} | Need ${total_need:.2f} | Add ${need_add_total:.2f} USDT to trade ALL")
    if need_add_total > 0:
        log(f"[TOP-UP GUIDE] Add ${need_add_total:.2f} USDT to unlock all 11. For now bot go trade the UNLOCKED ones.")
    else:
        log(f"[TOP-UP GUIDE] Balance don reach. Bot go trade ALL 11.")
    return total_need

def get_price(sym):
    try:
        r = bybit_get("/v5/market/tickers", {"category": "spot", "symbol": sym})
        p = float(r["result"]["list"][0]["lastPrice"])
        if p > 0:
            LAST_PRICE[sym] = p
            return p
    except Exception:
        pass
    return LAST_PRICE.get(sym, 0.0)

def get_spread_pct(sym):
    try:
        r = bybit_get("/v5/market/orderbook", {"category": "spot", "symbol": sym, "limit": "1"})
        b = float(r["result"]["b"][0][0]); a = float(r["result"]["a"][0][0])
        mid = (a + b) / 2
        return (a - b) / mid if mid > 0 else 0.001
    except Exception:
        return 0.001

def has_open_futures():
    try:
        for sym in ["XAUTUSDT", "BTCUSDT"]:
            r = bybit_get("/v5/position/list", {"category": "linear", "symbol": sym})
            for p in r.get("result", {}).get("list", []):
                if float(p.get("size", 0)) != 0: return True
        return False
    except Exception:
        return False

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

STATE = {s: {"avg": 0.0, "qty": 0.0, "spent": 0.0, "last_buy": 0.0, "tp1_done": False, "last_tp": 0.0} for s in SYMBOLS}
def reset_state(sym):
    STATE[sym] = {"avg": 0.0, "qty": 0.0, "spent": 0.0, "last_buy": 0.0, "tp1_done": False, "last_tp": STATE[sym]["last_tp"]}

DAY_PROFIT = 0.0; DAY_TRADES = 0; DAY_FEES = 0.0; CUR_DAY = datetime.datetime.now().day
BAL = usdt_bal()
log(f"START MULTI V6.4 Bal ${BAL:.2f} | 11 PAIRS SPOT | Need ${TOTAL_NEED:.2f} to trade ALL | Max {MAX_OPEN} open | POLL 5s | Cooldown 30s | Scan ALL 11, no break on SHORT | PILE/HUNTER awake + Rapid TP over fees | Data Engine V19.4 No Flip")

while True:
    try:
        if env("PAUSE_BOT") == "1":
            time.sleep(POLL_SEC); continue
        today = datetime.datetime.now().day
        if today != CUR_DAY:
            log(f"[DAILY PROFIT] Yesterday Profit ${DAY_PROFIT:.2f} Trades {DAY_TRADES} Fees ${DAY_FEES:.2f}")
            CUR_DAY = today; DAY_PROFIT = 0; DAY_TRADES = 0; DAY_FEES = 0
        BAL = usdt_bal()
        if time.time() - LAST_MIN_LOG > MIN_LOG_EVERY:
            LAST_MIN_LOG = time.time()
            log_mins_balance()
        in_futures = has_open_futures()
        remaining = BAL

        scored = []
        for sym in SYMBOLS:
            st = STATE[sym]
            if in_futures and st["qty"] == 0: continue
            if time.time() - st["last_tp"] < COOLDOWN_AFTER_TP and st["last_tp"] != 0: continue
            price = get_price(sym)
            if price == 0: continue
            try:
                _, candles = get_price_and_candles(sym)
                sig = get_signal(price, candles, symbol=sym)
            except Exception as e:
                log(f"[SIG-FAIL] {sym} {e}"); continue
            direction = sig.get("direction", "NONE")
            cert = sig.get("cert", 0)
            trap_dir = sig.get("trap_dir", "NONE"); trap_mode = sig.get("trap_mode", "NONE")
            sweep_done = sig.get("sweep_done", False); sweep_dir = sig.get("sweep_dir", "NONE")
            if sweep_done and sweep_dir in ("LONG", "SHORT"):
                direction = sweep_dir; cert = 85.0
            elif trap_mode in ("SWEEP", "HUNTER", "PILE") and trap_dir in ("LONG", "SHORT"):
                direction = trap_dir; cert = max(cert, 75)
                if trap_mode == "PILE":
                    log(f"[PILE-ALERT] {sym} PILE {trap_dir} Cert {cert}% - pile-uppers pumping, awake!")
            decision = "BUY" if direction == "LONG" else "WAIT_SHORT" if direction == "SHORT" else "WAIT"
            reason = f"{direction} Cert {cert}% Hunt {sig.get('hunt_dir')} {sig.get('hunt_score')}/9 {sig.get('hunt_label')} Trap {trap_mode}:{trap_dir} Sweep {sweep_dir} RSI {sig.get('rsi')} FNG {sig.get('fng')} Macro {sig.get('macro_bias')} | {'; '.join(sig.get('reasons', [])[:3])}"
            scored.append((cert, sym, price, decision, reason, sig))
        if not scored:
            log("[WAIT] All coins in cooldown / futures active")
            time.sleep(POLL_SEC); continue
        scored.sort(key=lambda x: x[0], reverse=True)

        # JOB 1: Manage ALL held - TP / DCA / HOLD - every 5s, rapid TP
        open_count = 0
        for cert, sym, price, decision, reason, sig in scored:
            cfg = CFG[sym]; rule = RULES[sym]; st = STATE[sym]; coin = cfg["coin"]; held = coin_bal(coin)
            if held >= rule["base_prec"] and st["qty"] == 0:
                st["avg"] = price; st["qty"] = held; st["spent"] = held * price; st["last_buy"] = price; st["tp1_done"] = False
            if held < rule["base_prec"] and st["qty"] > 0:
                reset_state(sym); continue
            if st["qty"] <= 0 or st["avg"] <= 0:
                continue
            open_count += 1
            spread = get_spread_pct(sym)
            tp1_needed_pct = TP1_PCT + spread + FEE_PCT + 0.0005
            tp2_needed_pct = TP2_PCT + spread + FEE_PCT + 0.0005
            up = price - st["avg"]
            up_pct = up / st["avg"] if st["avg"] > 0 else 0
            up_usd = up * st["qty"]
            if up >= cfg["tp2"] or up_pct >= tp2_needed_pct:
                decision = "TP2"
            elif up >= cfg["tp1"] or up_pct >= tp1_needed_pct:
                decision = "TP1"
            log(f"[DATA] {sym} {decision} Conf {cert}% | {reason} | Up +${up:.4f} ({up_pct*100:.3f}%) Avg {st['avg']:.4f} Price {price:.4f}")
            if decision == "TP2":
                fee = st["spent"] * FEE_PCT
                if up_usd < fee + 0.01:
                    log(f"[HOLD TP2] {sym} profit ${up_usd:.4f} < fee+0.01 - hold, no sell at loss"); continue
                if spot_sell_qty(sym, held):
                    DAY_PROFIT += up_usd - fee; DAY_TRADES += 1; DAY_FEES += fee
                    reset_state(sym); STATE[sym]["last_tp"] = time.time(); remaining += held * price
                    log(f"[TP2 DONE] {sym} Profit ${up_usd-fee:.2f} | Day ${DAY_PROFIT:.2f} | Cooldown 30s, fit re-enter pump")
            elif decision == "TP1" and not st["tp1_done"]:
                fee = st["spent"] * FEE_PCT
                profit_50 = up_usd * 0.5
                if profit_50 < fee + 0.01:
                    log(f"[HOLD TP1] {sym} 50% profit ${profit_50:.4f} < fee - hold for TP2"); continue
                sell_qty = st["qty"] * 0.5
                if st["qty"] - sell_qty < rule["base_prec"] or sell_qty * price < rule["min_amt"]:
                    sell_qty = st["qty"]; log(f"[TP1 PATCH] {sym} sell ALL - 50% below min")
                before = held
                if spot_sell_qty(sym, sell_qty):
                    time.sleep(2); after = coin_bal(coin); sold = max(0, before - after)
                    if sold > 0:
                        DAY_PROFIT += profit_50 - fee * 0.5; DAY_TRADES += 1; remaining += sold * price
                        if sold >= st["qty"] - 0.0001:
                            reset_state(sym); STATE[sym]["last_tp"] = time.time()
                        else:
                            st["qty"] -= sold; st["spent"] = st["qty"] * st["avg"]; st["tp1_done"] = True
            elif st["last_buy"] > 0 and (price <= st["last_buy"] - cfg["dca_drop"] or price <= st["last_buy"] * (1 - DCA_PCT)):
                if remaining < rule["min_amt"]:
                    log(f"[SKIP DCA] {sym} Bal ${remaining:.2f} < min ${rule['min_amt']:.2f} - queue"); continue
                use = max(rule["min_amt"] * 1.05, remaining * 0.40 / len(SYMBOLS))
                use = min(use, remaining)
                if use < rule["min_amt"]: continue
                if decision == "BUY" or decision in ("TP1", "TP2"):
                    before = held
                    if spot_buy(sym, use):
                        remaining -= use; time.sleep(2); after = coin_bal(coin); bought = max(0, after - before)
                        if bought > 0:
                            st["spent"] += use; st["qty"] += bought; st["avg"] = st["spent"] / st["qty"]; st["last_buy"] = price; st["tp1_done"] = False
                            log(f"[DCA] {sym} Bought ${use:.2f} @ {price:.4f} Avg {st['avg']:.4f} | Remaining ${remaining:.2f}")
            else:
                log(f"[HOLD] {sym} Avg {st['avg']:.4f} Price {price:.4f} Up +${up:.4f} Next DCA {st['last_buy']-cfg['dca_drop']:.4f} / -0.8% TP1 {st['avg']+cfg['tp1']:.4f} / {tp1_needed_pct*100:.3f}%")

        # JOB 2 V6.4: Scan ALL unheld, no break on SHORT/WAIT. First LONG wins.
        if open_count < MAX_OPEN:
            entered = False
            for cert, sym, price, decision, reason, sig in scored:
                st = STATE[sym]
                if st["qty"] > 0: continue
                cfg = CFG[sym]; rule = RULES[sym]; coin = cfg["coin"]; held = coin_bal(coin)
                if held >= rule["base_prec"]: continue
                spread = get_spread_pct(sym)
                tp1_needed_pct = TP1_PCT + spread + FEE_PCT + 0.0005
                tp2_needed_pct = TP2_PCT + spread + FEE_PCT + 0.0005
                log(f"[PICK] {sym} Conf {cert}% {decision} | {reason} | Spread {spread*100:.3f}% -> TP1 {tp1_needed_pct*100:.3f}% / ${cfg['tp1']} TP2 {tp2_needed_pct*100:.3f}% / ${cfg['tp2']} | Bal ${BAL:.2f} | Need ${TOTAL_NEED:.2f} | Add ${max(0, TOTAL_NEED-BAL):.2f} to trade ALL | Open {open_count}/{MAX_OPEN}")
                if decision == "BUY" and cert >= 60:
                    if remaining < rule["min_amt"]:
                        log(f"[SKIP ENTER] {sym} Bal ${remaining:.2f} < min ${rule['min_amt']:.2f} - queue")
                        continue
                    enter_budget = remaining * ENTER_PCT
                    use = max(rule["min_amt"] * 1.05, enter_budget / len(SYMBOLS))
                    use = min(use, remaining)
                    if use < rule["min_amt"]:
                        continue
                    before = held
                    if spot_buy(sym, use):
                        remaining -= use; time.sleep(2); after = coin_bal(coin); bought = max(0, after - before)
                        if bought > 0:
                            st["spent"] += use; st["qty"] += bought; st["avg"] = st["spent"] / st["qty"] if st["qty"] > 0 else price; st["last_buy"] = price
                            log(f"[ENTER] {sym} BUY Conf {cert}% ${use:.2f} @ {price:.4f} Avg {st['avg']:.4f} | Reserve 40% left ${remaining:.2f} for DCA")
                            entered = True
                    break
                elif decision == "WAIT_SHORT":
                    log(f"[SKIP-SHORT] {sym} WAIT_SHORT - live brain say SHORT, try next coin")
                    continue
                else:
                    log(f"[SKIP-WAIT] {sym} Conf {cert}% Decision {decision} - try next coin")
                    continue
            if not entered:
                log(f"[WAIT-ALL] No LONG for all 11 now. Bot dey wait correct, awake every 5s. Open {open_count}/{MAX_OPEN}")
        else:
            log(f"[WAIT] Max open {MAX_OPEN} reached - manage held only, no new enter")
        time.sleep(POLL_SEC)
    except Exception as e:
        log(f"[ERR] {e}"); traceback.print_exc(); time.sleep(POLL_SEC)
