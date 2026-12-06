# MAIN V6.9 PATCHED - HANDS ONLY - SPOT ONLY - Brain = data_engine V20.5
# 11 coins: XAUT BTC ETH SUI SOL BNB XRP LINK HYPE AVAX DOGE
# TP % only. Fee guard from brain. No futures, no flip, no hard-coded price/news.
# FIX V6.6: 98% ONCE + FLOOR + Dust-fix, 3-Eyes separate WORLD/HUNTER/SWEEP, no max(cert,60), no cert=85
# FIX V6.7 OPTION A: Hunter 6/9 -> 4/9, Pile 2 -> 1. Still need Spike OR Pile. No blind enter.
# FIX V6.8 BUY-FIX: bal() = available only, spot_buy ceil to min+$0.10, JOB2 continue on buy-fail (no break), Enter need min*1.05. World still 60%.
# FIX V6.9: 5-EYES V-PUMP/SWEEP/HUNTER/MOMENTUM/WORLD, Calm Hunter 3/9, Dynamic TP by Enter-By, TP over Spread+Fee.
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
STATE = {s: {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "tp1_done": False, "last_tp": 0, "enter_by": ""} for s in COINS}
DAY_PROFIT, DAY_TRADES, CUR_DAY, LAST_MIN_LOG = 0, 0, datetime.datetime.now().day, 0

def bal(coin="USDT"):
    # FIX V6.8: available only. walletBalance fit include locked/dust -> 170131.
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

def sync_mins():
    tot = 0
    for s in COINS:
        try:
            r = bybit_get("/v5/market/instruments-info", {"category": "spot", "symbol": s}); it = r["result"]["list"][0]; lot = it["lotSizeFilter"]
            RULES[s] = {"min_amt": float(lot["minOrderAmt"]), "base_prec": float(lot["basePrecision"]), "tick": float(it["priceFilter"]["tickSize"])}
        except Exception: RULES[s] = {"min_amt": 5.0, "base_prec": 0.001, "tick": 0.01}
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
    # FIX V6.8: 98% already cut for Enter/DCA. Here FLOOR only, no second 98%.
    qty = round_qty(amt / price, rule["base_prec"], False)
    # FIX V6.8 DUST-FIX: floor drop below min+$0.10 -> CEIL UP to min+$0.10, no be $0.20 patch.
    # Before: HYPE $5.03 -> floor $4.88 -> 170140. Now: ceil to $5.10 -> pass.
    need_val = rule["min_amt"] + 0.10
    if qty * price < need_val:
        qty = round_qty(need_val / price, rule["base_prec"], True)
        log(f"[DUST-FIX] {sym} bump qty to {qty} value ${qty*price:.2f} to pass min+buffer")
        # If ceil pass available USDT, no force am - go cause 170131
        avail = bal("USDT")
        if qty * price > avail + 0.05:
            log(f"[SKIP-BUY] {sym} need ${qty*price:.2f} > avail ${avail:.2f} - no force am, try next coin"); return False
    if qty <= 0 or qty * price < rule["min_amt"]:
        log(f"[SKIP-BUY] {sym} qty value ${qty*price:.2f} < min ${rule['min_amt']:.2f} - no force am"); return False
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": sym, "side": "Buy", "orderType": "Market", "qty": str(qty)})
    if str(r.get("retCode")) != "0": log(f"[BUY FAILED] {sym} {str(r)[:200]}"); return False
    log(f"[BUY] {sym} ${amt:.2f} -> {qty} @ ~{price:.4f}"); return True

def spot_sell(sym, qty):
    qty = round_qty(qty, RULES[sym]["base_prec"])
    if qty <= 0: return False
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": sym, "side": "Sell", "orderType": "Market", "qty": str(qty)})
    if str(r.get("retCode")) != "0": log(f"[SELL FAILED] {sym} {str(r)[:200]}"); return False
    log(f"[SELL] {sym} {qty} sold"); return True

# --- V6.9 DYNAMIC TP - ONE tp_needs ONLY, NO DUPLICATE ---
TP_TABLE = {
    "HUNTER": (0.005, 0.01),    # TP1 0.5%, TP2 1.0% - blink, small hunt
    "MOMENTUM": (0.005, 0.01),  # TP1 0.5%, TP2 1.0% - blink, pump already run
    "SWEEP": (0.015, 0.03),     # TP1 1.5%, TP2 3.0% - wide, sweep pump
    "V-PUMP": (0.015, 0.03),    # TP1 1.5%, TP2 3.0% - wide, V-pump 51k->56k go 5-10%
    "WORLD": (0.015, 0.03),     # TP1 1.5%, TP2 3.0% - wide, real trend
    "": (0.005, 0.01),
}
def tp_needs(sig, enter_by=""):
    # TP = Base + Live Spread + Fee 0.2% + Buffer 0.05% - always over fees+spread
    sp = (sig.get("spread_pct") or 0.05) / 100
    key = ""
    if enter_by:
        u = enter_by.upper()
        if "V-PUMP" in u: key = "V-PUMP"
        elif "MOMENTUM" in u: key = "MOMENTUM"
        elif "HUNTER" in u: key = "HUNTER"
        elif "SWEEP" in u: key = "SWEEP"
        elif "WORLD" in u: key = "WORLD"
    base1, base2 = TP_TABLE.get(key, (TP1_PCT, TP2_PCT))
    return base1 + sp + FEE_PCT + 0.0005, base2 + sp + FEE_PCT + 0.0005

def decide_eyes(sig):
    # 5-EYES SEPARATE - ONLY place where enter decision dey. No duplicate, no boost, no lie.
    # FIX V6.9: V-PUMP > SWEEP > HUNTER > MOMENTUM > WORLD > WAIT_SHORT. World SHORT NO GO BLOCK Hunter/Sweep/Momentum/V.
    # CALM: Hunter 4/9 -> 3/9 when market calm, make e catch small hunts.
    world_cert = sig.get("world_cert", sig.get("cert", 0))
    world_dir = sig.get("direction", "NONE")
    hunt_score = sig.get("hunt_score", 0); hunt_dir = sig.get("hunt_dir", "NONE")
    spike = sig.get("vol_spike", False); pile = sig.get("pile_up", 0) + sig.get("pile_down", 0)
    sweep_done = sig.get("sweep_done", False); sweep_dir = sig.get("sweep_dir", "NONE")
    mom_score = sig.get("mom_score", 0); mom_dir = sig.get("mom_dir", "NONE")
    chg1h = sig.get("chg1h", 0); calm = sig.get("calm", False)
    v_pump = sig.get("v_pump", False); v_score = sig.get("v_score", 0)
    reclaim = sig.get("reclaim_pct", 0)
    hunt_need = 3 if calm else 4
    v_ready = v_pump and v_score >= 3
    sweep_ready = sweep_done and sweep_dir == "LONG"
    hunt_ready = hunt_score >= hunt_need and hunt_dir == "LONG" and (spike or pile >= 1)
    mom_ready = mom_score >= 3 and mom_dir == "LONG"
    world_ready = world_cert >= 60 and world_dir == "LONG"
    if v_ready: return "LONG", world_cert, world_dir, f"V-PUMP {v_score}/4 Reclaim {reclaim:.2f}% Spike {spike}"
    if sweep_ready: return "LONG", world_cert, world_dir, "SWEEP"
    if hunt_ready: return "LONG", world_cert, world_dir, f"HUNTER {hunt_score}/9 Calm {calm} Spike {spike} Pile {pile}"
    if mom_ready: return "LONG", world_cert, world_dir, f"MOMENTUM {mom_score}/4 Chg1h {chg1h:.2f}% Spike {spike}"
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
log(f"START MAIN V6.9 Bal ${bal():.2f} | 11 SPOT | Need ${TOTAL_NEED:.2f} | Max {MAX_OPEN} | Poll {POLL}s | 5-EYES V-PUMP/SWEEP/HUNTER/MOMENTUM/WORLD | DYNAMIC TP | FLOOR+98% once + BUY-FIX")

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
            decision, world_cert, world_dir, enter_by = decide_eyes(sig)
            if sig.get("trap_mode") == "PILE" and enter_by != "NONE": log(f"[PILE-ALERT] {sym} PILE {sig.get('trap_dir')} ENTER BY {enter_by} Spike {sig.get('vol_spike')} {sig.get('vol_ratio')}x")
            if not sig.get("trade_ok", False): log(f"[FEE GUARD] {sym} Spread {sig.get('spread_pct')}% Need {sig.get('min_move')}% > TP1 0.5% - SKIP")
            reason = f"World {world_cert}% {world_dir} | Hunter {sig.get('hunt_score')}/9 {sig.get('hunt_dir')} Spike {sig.get('vol_spike')} Pile {sig.get('pile_up',0)}/{sig.get('pile_down',0)} | Sweep {sig.get('sweep_done')} {sig.get('sweep_dir')} | Mom {sig.get('mom_dir')} {sig.get('mom_score')}/4 Chg1h {sig.get('chg1h')}% Calm {sig.get('calm')} V {sig.get('v_pump')} {sig.get('v_score')}/4 Reclaim {sig.get('reclaim_pct')}% | ENTER BY {enter_by} | {'; '.join(sig.get('reasons', [])[:3])}"
            scored.append((world_cert, sym, price, decision, reason, sig, enter_by))
        if not scored: log("[WAIT] All cooldown"); time.sleep(POLL); continue
        scored.sort(key=lambda x: x[0], reverse=True)
        # JOB 1: Manage held - TP / DCA / HOLD - per coin - TP CHECK FIRST, BEFORE SCAN
        open_count = 0
        for world_cert, sym, price, decision, reason, sig, enter_by in scored:
            st = STATE[sym]; coin = COIN[sym]; held = bal(coin)
            if held >= RULES[sym]["base_prec"] and st["qty"] == 0: st.update({"avg": price, "qty": held, "spent": held * price, "last_buy": price, "tp1_done": False})
            if held < RULES[sym]["base_prec"] and st["qty"] > 0: STATE[sym] = {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "tp1_done": False, "last_tp": st["last_tp"], "enter_by": ""}; continue
            if st["qty"] <= 0 or st["avg"] <= 0: continue
            open_count += 1; tp1_need, tp2_need = tp_needs(sig, st.get("enter_by", ""))
            up_pct = (price - st["avg"]) / st["avg"]; up_usd = (price - st["avg"]) * st["qty"]
            log(f"[DATA] {sym} {decision} World {world_cert}% ENTER BY {st.get('enter_by','')} | {reason} | Up {up_pct*100:.3f}% Avg {st['avg']:.4f} Price {price:.4f} TP1 {tp1_need*100:.3f}% TP2 {tp2_need*100:.3f}%")
            if up_pct >= tp2_need:
                fee = st["spent"] * FEE_PCT
                if up_usd < fee + 0.01: log(f"[HOLD TP2] {sym} profit ${up_usd:.4f} < fee - hold"); continue
                if spot_sell(sym, held): DAY_PROFIT += up_usd - fee; DAY_TRADES += 1; STATE[sym] = {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "tp1_done": False, "last_tp": time.time(), "enter_by": ""}; remaining += held * price; log(f"[TP2 DONE] {sym} Profit ${up_usd-fee:.2f} Day ${DAY_PROFIT:.2f}")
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
                        if sold >= st["qty"] - 0.0001: STATE[sym] = {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "tp1_done": False, "last_tp": time.time(), "enter_by": ""}
                        else: st["qty"] -= sold; st["spent"] = st["qty"] * st["avg"]; st["tp1_done"] = True
            elif st["last_buy"] > 0 and price <= st["last_buy"] * (1 - DCA_PCT):
                if remaining < RULES[sym]["min_amt"] * 1.05: log(f"[SKIP DCA] {sym} Bal ${remaining:.2f} < min*1.05"); continue
                use = remaining * 0.98
                if use < RULES[sym]["min_amt"]: continue
                before = held
                if spot_buy(sym, use):
                    remaining -= use; time.sleep(2); after = bal(coin); bought = max(0, after - before)
                    if bought > 0: st["spent"] += use; st["qty"] += bought; st["avg"] = st["spent"] / st["qty"]; st["last_buy"] = price; st["tp1_done"] = False; log(f"[DCA] {sym} ${use:.2f} Avg {st['avg']:.4f} Rem ${remaining:.2f}")
            else: log(f"[HOLD] {sym} Avg {st['avg']:.4f} Price {price:.4f} Up {up_pct*100:.3f}% Next DCA {st['last_buy']*(1-DCA_PCT):.4f} TP1 {tp1_need*100:.3f}%")
        # JOB 2: Scan ALL unheld
        if open_count < MAX_OPEN:
            entered = False
            for world_cert, sym, price, decision, reason, sig, enter_by in scored:
                st = STATE[sym]
                if st["qty"] > 0: continue
                if bal(COIN[sym]) >= RULES[sym]["base_prec"]: continue
                tp1_need, tp2_need = tp_needs(sig, enter_by)
                log(f"[PICK] {sym} World {world_cert}% {decision} | {reason} | Spread {sig.get('spread_pct')}% Need {sig.get('min_move')}% TP1 {tp1_need*100:.3f}% TP2 {tp2_need*100:.3f}% BY {enter_by} | Bal ${BAL:.2f} Open {open_count}/{MAX_OPEN}")
                if not sig.get("trade_ok", False): log(f"[SKIP FEE] {sym} Spread {sig.get('spread_pct')}% Need {sig.get('min_move')}% > TP1 - SKIP"); continue
                # FEE GUARD V6.9: TP1 must be over fees+spread, if no, skip this coin
                if tp1_need < FEE_PCT + (sig.get("spread_pct") or 0.05)/100 + 0.001: log(f"[SKIP FEE-TP] {sym} TP1 {tp1_need*100:.3f}% < Fee+Spread - skip"); continue
                if decision == "LONG" and enter_by != "NONE":
                    # FIX V6.8: need min*1.05, no be 1.02 - leave fee buffer
                    if remaining < RULES[sym]["min_amt"] * 1.05: log(f"[SKIP ENTER] {sym} Bal ${remaining:.2f} < min*1.05 ${RULES[sym]['min_amt']*1.05:.2f} - need top-up, try next coin"); continue
                    use = remaining * 0.98
                    if use < RULES[sym]["min_amt"]: log(f"[SKIP ENTER] {sym} Use ${use:.2f} < min"); continue
                    before = bal(COIN[sym])
                    if spot_buy(sym, use):
                        remaining -= use; time.sleep(2); after = bal(COIN[sym]); bought = max(0, after - before)
                        if bought > 0: st.update({"spent": st["spent"] + use, "qty": st["qty"] + bought, "avg": (st["spent"] + use) / (st["qty"] + bought) if st["qty"] + bought else price, "last_buy": price, "enter_by": enter_by}); log(f"[ENTER] {sym} BUY BY {enter_by} World {world_cert}% ${use:.2f} @ {price:.4f} Rem ${remaining:.2f} TP1 {tp1_need*100:.3f}% TP2 {tp2_need*100:.3f}%"); entered = True; break
                    # FIX V6.8: buy fail -> continue to next coin, NO break. Before, HYPE fail go kill all signals.
                    log(f"[BUY-FAIL-NEXT] {sym} try next coin wey get signal"); continue
                elif decision == "WAIT_SHORT": log(f"[SKIP-SHORT] {sym} WAIT_SHORT - dump, no buy, try next coin"); continue
                else: log(f"[SKIP-WAIT] {sym} World {world_cert}% {decision} ENTER BY {enter_by} - try next coin"); continue
            if not entered: log(f"[WAIT-ALL] No eye strong for all 11 now. Awake every 5s. Open {open_count}/{MAX_OPEN}")
        else: log(f"[WAIT] Max open {MAX_OPEN} - manage held only")
        time.sleep(POLL)
    except Exception as e: log(f"[ERR] {e}"); traceback.print_exc(); time.sleep(POLL)
