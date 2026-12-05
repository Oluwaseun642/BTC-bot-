# MAIN V6.5 SLIM - HANDS ONLY - SPOT ONLY - Brain = data_engine V20.2
# 11 coins: XAUT BTC ETH SUI SOL BNB XRP LINK HYPE AVAX DOGE - PAXG/ZEC comot
# TP % only. Fee guard from brain. No futures, no flip, no absolute $ TP.
import os, time, threading, traceback, datetime, math, requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from bybit_client import bybit_get, bybit_post
from data_engine import get_signal, get_price_and_candles

def log(m): print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)
COINS = ["XAUTUSDT","BTCUSDT","ETHUSDT","SUIUSDT","SOLUSDT","BNBUSDT","XRPUSDT","LINKUSDT","HYPEUSDT","AVAXUSDT","DOGEUSDT"]
COIN = {s: s.replace("USDT","") for s in COINS}
POLL, COOLDOWN, MAX_OPEN = 5, 30, 3
TP1_PCT, TP2_PCT, DCA_PCT, FEE_PCT = 0.005, 0.01, 0.008, 0.002
RULES, LAST_PRICE = {}, {}
STATE = {s: {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "tp1_done": False, "last_tp": 0} for s in COINS}
DAY_PROFIT, DAY_TRADES, CUR_DAY, LAST_MIN_LOG = 0, 0, datetime.datetime.now().day, 0

def bal(coin="USDT"):
    try:
        r = bybit_get("/v5/account/wallet-balance", {"accountType": "UNIFIED", "coin": coin})
        c = r["result"]["list"][0]["coin"][0]
        return float(c.get("availableToWithdraw") or c.get("availableBalance") or c.get("walletBalance") or 0)
    except Exception: return 0.0

def sync_mins():
    # ONE function for MIN - no duplicate
    tot = 0
    for s in COINS:
        try:
            r = bybit_get("/v5/market/instruments-info", {"category": "spot", "symbol": s}); it = r["result"]["list"][0]; lot = it["lotSizeFilter"]
            RULES[s] = {"min_amt": float(lot["minOrderAmt"]), "base_prec": float(lot["basePrecision"]), "tick": float(it["priceFilter"]["tickSize"])}
        except Exception: RULES[s] = {"min_amt": 10.0, "base_prec": 0.001, "tick": 0.01}
        tot += RULES[s]["min_amt"]
    b = bal(); log(f"[MIN] Total need ${tot:.2f} | You get ${b:.2f} | Add ${max(0, tot-b):.2f} to trade ALL 11")
    for s in COINS:
        p = get_price(s); need = max(0, RULES[s]["min_amt"] - b)
        log(f"[MIN] {s} min=${RULES[s]['min_amt']:.2f} Price ${p:.4f} | {'UNLOCKED ✅' if b >= RULES[s]['min_amt'] else f'LOCKED 🔒 Add ${need:.2f}'}")
    return tot

def get_price(sym):
    try:
        p = float(bybit_get("/v5/market/tickers", {"category": "spot", "symbol": sym})["result"]["list"][0]["lastPrice"])
        if p > 0: LAST_PRICE[sym] = p; return p
    except Exception: pass
    return LAST_PRICE.get(sym, 0.0)

def round_qty(qty, prec, up=False):
    if prec >= 1: return math.ceil(qty) if up else math.floor(qty)
    dec = -int(math.floor(math.log10(prec))); m = 10 ** dec
    return math.ceil(qty * m) / m if up else math.floor(qty * m) / m

def spot_buy(sym, amt):
    rule = RULES[sym]; price = get_price(sym)
    if price <= 0 or amt < rule["min_amt"]: log(f"[SKIP-BUY] {sym} ${amt:.2f} < min ${rule['min_amt']:.2f}"); return False
    qty = round_qty(amt / price, rule["base_prec"], True)
    if qty * price < rule["min_amt"]: qty = round_qty((rule["min_amt"] + 0.5) / price, rule["base_prec"], True)
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": sym, "side": "Buy", "orderType": "Market", "qty": str(qty)})
    if str(r.get("retCode")) != "0": log(f"[BUY FAILED] {sym} {str(r)[:200]}"); return False
    log(f"[BUY] {sym} ${amt:.2f} -> {qty} @ ~{price:.4f}"); return True

def spot_sell(sym, qty):
    qty = round_qty(qty, RULES[sym]["base_prec"])
    if qty <= 0: return False
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": sym, "side": "Sell", "orderType": "Market", "qty": str(qty)})
    if str(r.get("retCode")) != "0": log(f"[SELL FAILED] {sym} {str(r)[:200]}"); return False
    log(f"[SELL] {sym} {qty} sold"); return True

def tp_needs(sig):
    # ONE TP calc - brain spread + fee, no duplicate. Main no fetch OB again.
    sp = (sig.get("spread_pct") or 5) / 100  # brain spread % -> decimal. Fallback 0.05% if None
    return TP1_PCT + sp + FEE_PCT + 0.0005, TP2_PCT + sp + FEE_PCT + 0.0005

# Render keep-alive
class H(BaseHTTPRequestHandler):
    def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
threading.Thread(target=lambda: HTTPServer(("0.0.0.0", int(os.getenv("PORT", "10000"))), H).serve_forever(), daemon=True).start()
def ping():
    url = os.getenv("RENDER_EXTERNAL_URL", "http://localhost:10000")
    while True:
        try: requests.get(url, timeout=5)
        except Exception: pass
        time.sleep(60)
threading.Thread(target=ping, daemon=True).start()

TOTAL_NEED = sync_mins()
log(f"START MAIN V6.5 SLIM Bal ${bal():.2f} | 11 SPOT | Need ${TOTAL_NEED:.2f} | Max {MAX_OPEN} | Poll {POLL}s | Fee guard ON")

while True:
    try:
        if os.getenv("PAUSE_BOT") == "1": time.sleep(POLL); continue
        today = datetime.datetime.now().day
        if today != CUR_DAY: log(f"[DAILY] Profit ${DAY_PROFIT:.2f} Trades {DAY_TRADES}"); CUR_DAY, DAY_PROFIT, DAY_TRADES = today, 0, 0
        BAL = bal()
        if time.time() - LAST_MIN_LOG > 120: LAST_MIN_LOG = time.time(); sync_mins()
        remaining = BAL; scored = []
        for sym in COINS:
            st = STATE[sym]
            if time.time() - st["last_tp"] < COOLDOWN and st["last_tp"] != 0: continue
            price = get_price(sym)
            if price == 0: continue
            try:
                _, candles = get_price_and_candles(sym); sig = get_signal(price, candles, symbol=sym)
            except Exception as e: log(f"[SIG-FAIL] {sym} {e}"); continue
            direction, cert = sig.get("direction", "NONE"), sig.get("cert", 0)
            trap_dir, trap_mode = sig.get("trap_dir", "NONE"), sig.get("trap_mode", "NONE")
            sweep_done, sweep_dir = sig.get("sweep_done", False), sig.get("sweep_dir", "NONE")
            # Trap - NO forced 75%, max 60% for hunter/pile, 85% for sweep
            if sweep_done and sweep_dir in ("LONG", "SHORT"): direction, cert = sweep_dir, 85.0
            elif trap_mode in ("SWEEP", "HUNTER", "PILE") and trap_dir in ("LONG", "SHORT"):
                direction, cert = trap_dir, max(cert, 60)
                if trap_mode == "PILE": log(f"[PILE-ALERT] {sym} PILE {trap_dir} Cert {cert}% Spike {sig.get('vol_spike')} {sig.get('vol_ratio')}x")
            # FEE GUARD LOG - from brain live spread
            if not sig.get("trade_ok", False): log(f"[FEE GUARD] {sym} Spread {sig.get('spread_pct')}% Need {sig.get('min_move')}% > TP1 0.5% - pump no go beat fee, SKIP")
            decision = "BUY" if direction == "LONG" else "WAIT_SHORT" if direction == "SHORT" else "WAIT"
            reason = f"{direction} Cert {cert}% Hunt {sig.get('hunt_dir')} {sig.get('hunt_score')}/9 Trap {trap_mode}:{trap_dir} Spike {sig.get('vol_spike')} | {'; '.join(sig.get('reasons', [])[:3])}"
            scored.append((cert, sym, price, decision, reason, sig))
        if not scored: log("[WAIT] All cooldown"); time.sleep(POLL); continue
        scored.sort(key=lambda x: x[0], reverse=True)
        # JOB 1: Manage held - TP / DCA / HOLD
        open_count = 0
        for cert, sym, price, decision, reason, sig in scored:
            st = STATE[sym]; coin = COIN[sym]; held = bal(coin)
            if held >= RULES[sym]["base_prec"] and st["qty"] == 0: st.update({"avg": price, "qty": held, "spent": held * price, "last_buy": price, "tp1_done": False})
            if held < RULES[sym]["base_prec"] and st["qty"] > 0: STATE[sym] = {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "tp1_done": False, "last_tp": st["last_tp"]}; continue
            if st["qty"] <= 0 or st["avg"] <= 0: continue
            open_count += 1; tp1_need, tp2_need = tp_needs(sig)
            up_pct = (price - st["avg"]) / st["avg"]; up_usd = (price - st["avg"]) * st["qty"]
            log(f"[DATA] {sym} {decision} Conf {cert}% | {reason} | Up {up_pct*100:.3f}% Avg {st['avg']:.4f} Price {price:.4f}")
            if up_pct >= tp2_need:
                fee = st["spent"] * FEE_PCT
                if up_usd < fee + 0.01: log(f"[HOLD TP2] {sym} profit ${up_usd:.4f} < fee - hold"); continue
                if spot_sell(sym, held): DAY_PROFIT += up_usd - fee; DAY_TRADES += 1; STATE[sym]["last_tp"] = time.time(); STATE[sym] = {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "tp1_done": False, "last_tp": time.time()}; remaining += held * price; log(f"[TP2 DONE] {sym} Profit ${up_usd-fee:.2f} Day ${DAY_PROFIT:.2f}")
            elif up_pct >= tp1_need and not st["tp1_done"]:
                fee = st["spent"] * FEE_PCT; profit_50 = up_usd * 0.5
                if profit_50 < fee + 0.01: log(f"[HOLD TP1] {sym} 50% ${profit_50:.4f} < fee - hold for TP2"); continue
                sell_qty = st["qty"] * 0.5
                if st["qty"] - sell_qty < RULES[sym]["base_prec"] or sell_qty * price < RULES[sym]["min_amt"]: sell_qty = st["qty"]; log(f"[TP1 PATCH] {sym} sell ALL - 50% below min")
                before = held
                if spot_sell(sym, sell_qty):
                    time.sleep(2); after = bal(coin); sold = max(0, before - after)
                    if sold > 0:
                        DAY_PROFIT += profit_50 - fee * 0.5; DAY_TRADES += 1; remaining += sold * price
                        if sold >= st["qty"] - 0.0001: STATE[sym] = {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "tp1_done": False, "last_tp": time.time()}
                        else: st["qty"] -= sold; st["spent"] = st["qty"] * st["avg"]; st["tp1_done"] = True
            elif st["last_buy"] > 0 and price <= st["last_buy"] * (1 - DCA_PCT):
                if remaining < RULES[sym]["min_amt"]: log(f"[SKIP DCA] {sym} Bal ${remaining:.2f} < min"); continue
                use = min(max(RULES[sym]["min_amt"] * 1.05, remaining * 0.40 / len(COINS)), remaining)
                if use < RULES[sym]["min_amt"]: continue
                before = held
                if spot_buy(sym, use):
                    remaining -= use; time.sleep(2); after = bal(coin); bought = max(0, after - before)
                    if bought > 0: st["spent"] += use; st["qty"] += bought; st["avg"] = st["spent"] / st["qty"]; st["last_buy"] = price; st["tp1_done"] = False; log(f"[DCA] {sym} ${use:.2f} Avg {st['avg']:.4f} Rem ${remaining:.2f}")
            else: log(f"[HOLD] {sym} Avg {st['avg']:.4f} Price {price:.4f} Up {up_pct*100:.3f}% Next DCA {st['last_buy']*(1-DCA_PCT):.4f} TP1 {tp1_need*100:.3f}%")
        # JOB 2: Scan ALL unheld, no break on SHORT
        if open_count < MAX_OPEN:
            entered = False
            for cert, sym, price, decision, reason, sig in scored:
                st = STATE[sym]
                if st["qty"] > 0: continue
                if bal(COIN[sym]) >= RULES[sym]["base_prec"]: continue
                tp1_need, tp2_need = tp_needs(sig)
                log(f"[PICK] {sym} Conf {cert}% {decision} | {reason} | Spread {sig.get('spread_pct')}% Need {sig.get('min_move')}% TP1 {tp1_need*100:.3f}% TP2 {tp2_need*100:.3f}% | Bal ${BAL:.2f} Open {open_count}/{MAX_OPEN}")
                # FEE GUARD - Main must respect brain, no trade if pump no beat fee
                if not sig.get("trade_ok", False): log(f"[SKIP FEE] {sym} Spread {sig.get('spread_pct')}% Need {sig.get('min_move')}% > TP1 - SKIP"); continue
                if decision == "BUY" and cert >= 60:
                    if remaining < RULES[sym]["min_amt"]: log(f"[SKIP ENTER] {sym} Bal ${remaining:.2f} < min"); continue
                    use = min(max(RULES[sym]["min_amt"] * 1.05, remaining * 0.60 / len(COINS)), remaining)
                    if use < RULES[sym]["min_amt"]: continue
                    before = bal(COIN[sym])
                    if spot_buy(sym, use):
                        remaining -= use; time.sleep(2); after = bal(COIN[sym]); bought = max(0, after - before)
                        if bought > 0: st.update({"spent": st["spent"] + use, "qty": st["qty"] + bought, "avg": (st["spent"] + use) / (st["qty"] + bought) if st["qty"] + bought else price, "last_buy": price}); log(f"[ENTER] {sym} BUY Conf {cert}% ${use:.2f} @ {price:.4f} Rem ${remaining:.2f}"); entered = True
                    break
                elif decision == "WAIT_SHORT": log(f"[SKIP-SHORT] {sym} WAIT_SHORT - try next coin"); continue
                else: log(f"[SKIP-WAIT] {sym} Conf {cert}% {decision} - try next coin"); continue
            if not entered: log(f"[WAIT-ALL] No LONG for all 11 now. Awake every 5s. Open {open_count}/{MAX_OPEN}")
        else: log(f"[WAIT] Max open {MAX_OPEN} - manage held only")
        time.sleep(POLL)
    except Exception as e: log(f"[ERR] {e}"); traceback.print_exc(); time.sleep(POLL)
