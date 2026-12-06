# MAIN V6.11 CLEAN - HANDS ONLY - SPOT ONLY - Brain = data_engine V20.8 CLEAN
# 11 coins: XAUT BTC ETH SUI SOL BNB XRP LINK HYPE AVAX DOGE
# FIX V6.11: 1) SEQUENTIAL NO SPLIT - Enter 1 coin at Real Min + Buffer, then next if money remain, no BAL/n_cand
#            2) NORMAL QTY = Real Min + Buffer tier. Balance rise = buffer rise, no chop all balance for 1 coin
#            3) REAL MIN from data_engine fetch_real_min_bybit() - NO $5 hardcode, NO fallback, NO dry-test block
#            4) CLEAN - Killed double bal(), double sync_mins, double TP, double round, double enter_rank, dead 98%/slot/MAX_OPEN/TP1/TP2
# FIX V6.10: 6-EYES FAST > V-PUMP > SWEEP > MOMENTUM > HUNTER > WORLD, TP FULL 100% AT ONCE, IMMEDIATE RE-ENTRY +0.1%
import os, time, threading, traceback, datetime, math, requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from bybit_client import bybit_get, bybit_post
from data_engine import get_signal, get_price_and_candles, fetch_real_min_bybit, calc_normal_qty, calc_tp_with_spread

def log(m): print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)
COINS = ["XAUTUSDT","BTCUSDT","ETHUSDT","SUIUSDT","SOLUSDT","BNBUSDT","XRPUSDT","LINKUSDT","HYPEUSDT","AVAXUSDT","DOGEUSDT"]
COIN = {s: s.replace("USDT","") for s in COINS}
POLL, DCA_PCT, FEE_PCT = 5, 0.008, 0.002
RULES, LAST_PRICE = {}, {}
STATE = {s: {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "last_tp": 0, "last_tp_price": 0, "enter_by": ""} for s in COINS}
DAY_PROFIT, DAY_TRADES, CUR_DAY, LAST_MIN_LOG = 0, 0, datetime.datetime.now().day, 0

# ========== SINGLE BAL - called once per loop, reused everywhere ==========
def bal(coin="USDT"):
    try:
        r = bybit_get("/v5/account/wallet-balance", {"accountType": "UNIFIED", "coin": coin})
        c = r["result"]["list"][0]["coin"][0]
        for k in ("availableToWithdraw", "availableBalance", "walletBalance"):
            v = c.get(k)
            if v is not None:
                try:
                    f = float(v)
                    if f >= 0: return f
                except Exception: pass
        return 0.0
    except Exception: return 0.0

# ========== SINGLE MIN SYNC - uses data_engine, NO hardcode, NO second instruments call ==========
def sync_mins():
    b = bal()
    for s in COINS:
        real_min, base_prec, tick, min_qty, p_now, spread = fetch_real_min_bybit(s)
        if real_min is None:
            log(f"[MIN-RETRY] {s} Bybit no answer this loop - retry next loop, no assume")
            if s not in RULES:
                RULES[s] = {"min_amt": None, "base_prec": 0.001, "tick": 0.01, "min_qty": 0}
            continue
        RULES[s] = {"min_amt": real_min, "base_prec": base_prec, "tick": tick, "min_qty": min_qty}
        log(f"[MIN-BYBIT] {s} Real Min=${real_min:.2f} Price ${p_now:.4f} Spread {spread:.4f}% | {'UNLOCKED ✅' if b >= real_min else 'LOCKED 🔒'}")
    return sum(RULES[s]["min_amt"] for s in COINS if RULES[s].get("min_amt") is not None)

def get_price(sym):
    try:
        p = float(bybit_get("/v5/market/tickers", {"category": "spot", "symbol": sym})["result"]["list"][0]["lastPrice"])
        if p > 0: LAST_PRICE[sym] = p; return p
    except Exception: pass
    return LAST_PRICE.get(sym, 0.0)

# ========== SINGLE ROUND - one function, no double floor/ceil ==========
def round_qty(qty, prec, up=False):
    if prec >= 1: return math.ceil(qty) if up else math.floor(qty)
    dec = -int(math.floor(math.log10(prec))); m = 10 ** dec
    return math.ceil(qty * m) / m if up else math.floor(qty * m) / m

def spot_buy(sym, amt):
    rule = RULES.get(sym)
    if not rule or rule.get("min_amt") is None:
        log(f"[SKIP-BUY] {sym} No real min from Bybit yet - skip, retry next loop"); return False
    price = get_price(sym)
    if price <= 0: return False
    # SINGLE round: ceil to min+buffer once, no dust-fix double check
    qty = round_qty(amt / price, rule["base_prec"], up=True)
    if qty <= 0: return False
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": sym, "side": "Buy", "orderType": "Market", "qty": str(qty)})
    if str(r.get("retCode")) != "0": log(f"[BUY FAILED] {sym} {str(r)[:200]} - move to next coin, no freeze"); return False
    log(f"[BUY] {sym} ${amt:.2f} -> {qty} @ ~{price:.4f}"); return True

def spot_sell(sym, qty):
    rule = RULES.get(sym)
    if not rule: return False
    qty = round_qty(qty, rule["base_prec"])
    if qty <= 0: return False
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": sym, "side": "Sell", "orderType": "Market", "qty": str(qty)})
    if str(r.get("retCode")) != "0": log(f"[SELL FAILED] {sym} {str(r)[:200]}"); return False
    log(f"[SELL] {sym} {qty} sold"); return True

# ========== SINGLE TP CALC - JOB1 + JOB2 call same function ==========
TP_BASE = {"FAST": 0.005, "HUNTER": 0.005, "MOMENTUM": 0.005, "SWEEP": 0.015, "V-PUMP": 0.015, "WORLD": 0.015, "": 0.005}
def tp_needs(sig, enter_by=""):
    u = (enter_by or "").upper(); key = ""
    if "FAST" in u: key = "FAST"
    elif "V-PUMP" in u: key = "V-PUMP"
    elif "MOMENTUM" in u: key = "MOMENTUM"
    elif "HUNTER" in u: key = "HUNTER"
    elif "SWEEP" in u: key = "SWEEP"
    elif "WORLD" in u: key = "WORLD"
    base = TP_BASE.get(key, 0.005)
    spread_pct = sig.get("spread_pct") or sig.get("real_min_spread") or 0.05
    return calc_tp_with_spread(base, spread_pct, fee_pct=FEE_PCT * 100) / 100 if False else base + (spread_pct / 100) + FEE_PCT + 0.0005

# ========== SINGLE ENTER RANK - used for sorting only ==========
def enter_rank(enter_by):
    u = (enter_by or "").upper()
    if "FAST" in u: return 0
    if "V-PUMP" in u: return 1
    if "MOMENTUM" in u: return 2
    if "HUNTER" in u: return 3
    if "SWEEP" in u: return 4
    if "WORLD" in u: return 5
    return 99

def decide_eyes(sig):
    world_cert = sig.get("world_cert", sig.get("cert", 0)); world_dir = sig.get("direction", "NONE")
    hunt_score = sig.get("hunt_score", 0); hunt_dir = sig.get("hunt_dir", "NONE")
    spike = sig.get("vol_spike", False); pile = sig.get("pile_up", 0) + sig.get("pile_down", 0)
    sweep_done = sig.get("sweep_done", False); sweep_dir = sig.get("sweep_dir", "NONE")
    mom_score = sig.get("mom_score", 0); mom_dir = sig.get("mom_dir", "NONE")
    chg1h = sig.get("chg1h", 0); chg5 = sig.get("chg5", 0); calm = sig.get("calm", False)
    v_pump = sig.get("v_pump", False); v_score = sig.get("v_score", 0); reclaim = sig.get("reclaim_pct", 0)
    fast_long = sig.get("fast_long", False); fast_score = sig.get("fast_score", 0)
    hunt_need = 3 if calm else 4
    fast_ready = fast_long and fast_score >= 3
    v_ready = v_pump and v_score >= 3
    sweep_ready = sweep_done and sweep_dir == "LONG"
    mom_ready = mom_score >= 3 and mom_dir == "LONG"
    hunt_ready = hunt_score >= hunt_need and hunt_dir == "LONG" and (spike or pile >= 1 or (calm and isinstance(chg5, (int, float)) and chg5 > 0))
    world_ready = world_cert >= 60 and world_dir == "LONG"
    # SINGLE return path - no duplicate ternary bug
    if fast_ready: return "LONG", world_cert, world_dir, f"FAST {fast_score}/4 Chg5 {chg5:.2f}% Hunter {hunt_score}/9" if isinstance(chg5, (int, float)) else f"FAST {fast_score}/4 Hunter {hunt_score}/9"
    if v_ready: return "LONG", world_cert, world_dir, f"V-PUMP {v_score}/4 Reclaim {reclaim:.2f}% Spike {spike}"
    if sweep_ready: return "LONG", world_cert, world_dir, "SWEEP"
    if mom_ready: return "LONG", world_cert, world_dir, f"MOMENTUM {mom_score}/4 Chg1h {chg1h:.2f}% Spike {spike}"
    if hunt_ready: return "LONG", world_cert, world_dir, f"HUNTER {hunt_score}/9 Calm {calm} Spike {spike} Pile {pile}"
    if world_ready: return "LONG", world_cert, world_dir, "WORLD"
    if world_dir == "SHORT": return "WAIT_SHORT", world_cert, world_dir, "NONE"
    return "WAIT", world_cert, world_dir, "NONE"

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
log(f"START MAIN V6.11 CLEAN Bal ${bal():.2f} | 11 SPOT | Need ${TOTAL_NEED:.2f} | SEQUENTIAL Min+Buffer, NO SPLIT | Poll {POLL}s | 6-EYES FAST/V-PUMP/SWEEP/MOMENTUM/HUNTER/WORLD | TP FULL 100% | RE-ENTRY +0.1%")

while True:
    try:
        if os.getenv("PAUSE_BOT") == "1": time.sleep(POLL); continue
        today = datetime.datetime.now().day
        if today != CUR_DAY: log(f"[DAILY] Profit ${DAY_PROFIT:.2f} Trades {DAY_TRADES}"); CUR_DAY, DAY_PROFIT, DAY_TRADES = today, 0, 0
        BAL = bal()  # SINGLE bal per loop
        if time.time() - LAST_MIN_LOG > 120: LAST_MIN_LOG = time.time(); sync_mins()
        remaining = BAL; scored = []
        for sym in COINS:
            st = STATE[sym]
            price = get_price(sym)
            if price == 0: continue
            try:
                _, candles = get_price_and_candles(sym); sig = get_signal(price, candles, symbol=sym)
            except Exception as e: log(f"[SIG-FAIL] {sym} {e}"); continue
            decision, world_cert, world_dir, enter_by = decide_eyes(sig)
            if sig.get("trap_mode") == "PILE" and enter_by != "NONE": log(f"[PILE-ALERT] {sym} PILE {sig.get('trap_dir')} ENTER BY {enter_by} Spike {sig.get('vol_spike')} {sig.get('vol_ratio')}x")
            if not sig.get("trade_ok", False): log(f"[FEE GUARD] {sym} Spread {sig.get('spread_pct')}% Need {sig.get('min_move')}% > TP 0.5% - SKIP")
            reason = f"World {world_cert}% {world_dir} | Hunter {sig.get('hunt_score')}/9 {sig.get('hunt_dir')} Spike {sig.get('vol_spike')} Pile {sig.get('pile_up',0)}/{sig.get('pile_down',0)} | Sweep {sig.get('sweep_done')} {sig.get('sweep_dir')} | Mom {sig.get('mom_dir')} {sig.get('mom_score')}/4 Chg1h {sig.get('chg1h')}% Calm {sig.get('calm')} V {sig.get('v_pump')} {sig.get('v_score')}/4 Reclaim {sig.get('reclaim_pct')}% Fast {sig.get('fast_long')} {sig.get('fast_score')}/4 | ENTER BY {enter_by}"
            scored.append((world_cert, sym, price, decision, reason, sig, enter_by))
        if not scored: log("[WAIT] No signal"); time.sleep(POLL); continue
        scored.sort(key=lambda x: (enter_rank(x[6]), -x[0], -(x[5].get("hunt_score", 0) + x[5].get("mom_score", 0) + x[5].get("fast_score", 0)), x[5].get("spread_pct") or 0.05))
        # JOB 1: Manage held - TP FULL / DCA / HOLD - TP CHECK FIRST, single place
        open_count = 0
        for world_cert, sym, price, decision, reason, sig, enter_by in scored:
            st = STATE[sym]; coin = COIN[sym]; held = bal(coin)  # held check uses bal(coin) - only place we call bal per coin, needed
            if held >= (RULES[sym].get("base_prec") or 0) and st["qty"] == 0 and RULES[sym].get("min_amt") is not None:
                st.update({"avg": price, "qty": held, "spent": held * price, "last_buy": price})
            if held < (RULES[sym].get("base_prec") or 0) and st["qty"] > 0:
                STATE[sym] = {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "last_tp": st["last_tp"], "last_tp_price": st.get("last_tp_price", 0), "enter_by": ""}; continue
            if st["qty"] <= 0 or st["avg"] <= 0: continue
            open_count += 1; tp_need = tp_needs(sig, st.get("enter_by", ""))
            up_pct = (price - st["avg"]) / st["avg"]; up_usd = (price - st["avg"]) * st["qty"]
            log(f"[DATA] {sym} {decision} World {world_cert}% ENTER BY {st.get('enter_by','')} | {reason} | Up {up_pct*100:.3f}% Avg {st['avg']:.4f} Price {price:.4f} TP FULL {tp_need*100:.3f}%")
            if up_pct >= tp_need:
                fee = st["spent"] * FEE_PCT
                if up_usd < fee + 0.01: log(f"[HOLD TP] {sym} profit ${up_usd:.4f} < fee - hold"); continue
                if spot_sell(sym, held):
                    DAY_PROFIT += up_usd - fee; DAY_TRADES += 1
                    STATE[sym] = {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "last_tp": time.time(), "last_tp_price": price, "enter_by": ""}
                    remaining += held * price; log(f"[TP DONE] {sym} 100% Profit ${up_usd-fee:.2f} BY {st.get('enter_by','')} TP {tp_need*100:.2f}% Day ${DAY_PROFIT:.2f}")
            elif st["last_buy"] > 0 and price <= st["last_buy"] * (1 - DCA_PCT):
                # DCA: Normal Qty only - same as entry, no 0.5 * spent slot
                use = calc_normal_qty(RULES[sym].get("min_amt"), BAL)
                if use is None or remaining < use: log(f"[SKIP DCA] {sym} Rem ${remaining:.2f} < Normal ${use if use else 0:.2f}"); continue
                before = held
                if spot_buy(sym, use):
                    remaining -= use; time.sleep(2); after = bal(coin); bought = max(0, after - before)
                    if bought > 0: st["spent"] += use; st["qty"] += bought; st["avg"] = st["spent"] / st["qty"]; st["last_buy"] = price; log(f"[DCA] {sym} ${use:.2f} Avg {st['avg']:.4f} Rem ${remaining:.2f}")
            else: log(f"[HOLD] {sym} Avg {st['avg']:.4f} Price {price:.4f} Up {up_pct*100:.3f}% Next DCA {st['last_buy']*(1-DCA_PCT):.4f} TP FULL {tp_need*100:.3f}%")
        # JOB 2: SEQUENTIAL NO SPLIT - Best first, Normal Qty, then next if money remain
        candidates = []
        for world_cert, sym, price, decision, reason, sig, enter_by in scored:
            st = STATE[sym]
            if st["qty"] > 0: continue
            if decision != "LONG" or enter_by == "NONE": continue
            if not sig.get("trade_ok", False): continue
            tp_need = tp_needs(sig, enter_by)
            if tp_need < FEE_PCT + (sig.get("spread_pct") or 0.05)/100 + 0.001: continue
            candidates.append((world_cert, sym, price, decision, reason, sig, enter_by, tp_need))
        if not candidates:
            log(f"[WAIT-ALL] No eye strong for all 11 now. Awake every 5s. Open {open_count}")
        else:
            for world_cert, sym, price, decision, reason, sig, enter_by, tp_need in candidates:
                st = STATE[sym]
                if st["qty"] > 0: continue
                # Re-check held without extra bal() if STATE says 0 - use bal(coin) once here, not twice
                if bal(COIN[sym]) >= (RULES[sym].get("base_prec") or 0): continue
                log(f"[PICK] {sym} World {world_cert}% {decision} | {reason} | Spread {sig.get('spread_pct')}% Need {sig.get('min_move')}% TP FULL {tp_need*100:.3f}% BY {enter_by} | Bal ${BAL:.2f} Rem ${remaining:.2f} Open {open_count}")
                last_tp_price = st.get("last_tp_price", 0)
                if last_tp_price and price < last_tp_price * 1.001 and "FAST" not in enter_by and "V-PUMP" not in enter_by:
                    log(f"[SKIP RE-ENTRY] {sym} just TP at {last_tp_price:.4f}, price {price:.4f} no move +0.1% yet"); continue
                # SEQUENTIAL: Normal Qty = Real Min + Buffer tier. NO split, NO 98%, NO BAL/n_cand
                use = calc_normal_qty(RULES[sym].get("min_amt"), BAL)
                if use is None: log(f"[SKIP] {sym} No real min yet"); continue
                if remaining < use: log(f"[SKIP-AFFORD] {sym} need ${use:.2f}, remain ${remaining:.2f} - try next cheaper coin"); continue
                before = bal(COIN[sym])
                if spot_buy(sym, use):
                    remaining -= use; time.sleep(2); after = bal(COIN[sym]); bought = max(0, after - before)
                    if bought > 0:
                        new_spent = st["spent"] + use; new_qty = st["qty"] + bought
                        st.update({"spent": new_spent, "qty": new_qty, "avg": new_spent / new_qty if new_qty else price, "last_buy": price, "enter_by": enter_by, "last_tp_price": 0})
                        open_count += 1
                        log(f"[ENTER] {sym} BUY BY {enter_by} World {world_cert}% ${use:.2f} @ {price:.4f} Rem ${remaining:.2f} TP FULL {tp_need*100:.3f}%")
                else:
                    log(f"[BUY-FAIL-NEXT] {sym} try next coin"); continue
                if remaining < min((RULES[s].get("min_amt") or 9999) for s in COINS): log(f"[STOP ENTER] Remaining ${remaining:.2f} < smallest min - stop"); break
        time.sleep(POLL)
    except Exception as e: log(f"[ERR] {e}"); traceback.print_exc(); time.sleep(POLL)
