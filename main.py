# MAIN V6.10 PATCHED - HANDS ONLY - SPOT ONLY - Brain = data_engine V20.6
# 11 coins: XAUT BTC ETH SUI SOL BNB XRP LINK HYPE AVAX DOGE
# TP % only. Fee guard from brain. No futures, no flip, no hard-coded price/news.
# FIX V6.6: FLOOR + Dust-fix, 3-Eyes separate WORLD/HUNTER/SWEEP, no max(cert,60), no cert=85
# FIX V6.7 OPTION A: Hunter 6/9 -> 4/9, Pile 2 -> 1. Still need Spike OR Pile. No blind enter.
# FIX V6.8 BUY-FIX: bal() = available only, spot_buy ceil to min+$0.10, JOB2 continue on buy-fail (no break), Enter need min*1.05.
# FIX V6.9: 5-EYES V-PUMP/SWEEP/HUNTER/MOMENTUM/WORLD, Calm Hunter 3/9, Dynamic TP by Enter-By, TP over Spread+Fee.
# FIX V6.10: 1) 6-EYES FAST > V-PUMP > SWEEP > MOMENTUM > HUNTER > WORLD - FAST = 50,000 -> 50,200 enter quick
#            2) TP FULL AT ONCE - ONE TP, 100% SELL, NO TP1/TP2 SPLIT, NO tp1_done, NO dust
#            3) MULTI-COIN - NO MAX_OPEN, SLOT SIZING, RANK BEST FIRST -> NEXT -> NEXT, NO break after 1 enter
#            4) IMMEDIATE RE-ENTRY - NO 30s COOLDOWN SKIP, re-enter if price move +0.1% from last TP OR new FAST/V-PUMP
#            5) PER-COIN WORLD - world_cert na per-coin from V20.6, no be global for all 11
import os, time, threading, traceback, datetime, math, requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from bybit_client import bybit_get, bybit_post
from data_engine import get_signal, get_price_and_candles

def log(m): print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)
COINS = ["XAUTUSDT","BTCUSDT","ETHUSDT","SUIUSDT","SOLUSDT","BNBUSDT","XRPUSDT","LINKUSDT","HYPEUSDT","AVAXUSDT","DOGEUSDT"]
COIN = {s: s.replace("USDT","") for s in COINS}
POLL, DCA_PCT, FEE_PCT = 5, 0.008, 0.002
# No MAX_OPEN, no COOLDOWN skip, no TP1/TP2 - V6.10
RULES, LAST_PRICE = {}, {}
STATE = {s: {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "last_tp": 0, "last_tp_price": 0, "enter_by": ""} for s in COINS}
DAY_PROFIT, DAY_TRADES, CUR_DAY, LAST_MIN_LOG = 0, 0, datetime.datetime.now().day, 0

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
    qty = round_qty(amt / price, rule["base_prec"], False)
    need_val = rule["min_amt"] + 0.10
    if qty * price < need_val:
        qty = round_qty(need_val / price, rule["base_prec"], True)
        log(f"[DUST-FIX] {sym} bump qty to {qty} value ${qty*price:.2f} to pass min+buffer")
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

# --- V6.10 TP FULL AT ONCE - ONE TP, 100% SELL, NO TP1/TP2 SPLIT ---
# FAST/HUNTER/MOMENTUM = Blink 0.5% | SWEEP/V-PUMP/WORLD = Wide 1.5%
# TP = Base + Live Spread + Fee 0.2% + Buffer 0.05% - always over fees+spread
TP_FULL_TABLE = {"FAST": 0.005, "HUNTER": 0.005, "MOMENTUM": 0.005, "SWEEP": 0.015, "V-PUMP": 0.015, "WORLD": 0.015, "": 0.005}
def tp_needs(sig, enter_by=""):
    # ONE value only: tp_need (float). Old code return 2 values - KILLED.
    sp = (sig.get("spread_pct") or 0.05) / 100
    key = ""
    if enter_by:
        u = enter_by.upper()
        if "FAST" in u: key = "FAST"
        elif "V-PUMP" in u: key = "V-PUMP"
        elif "MOMENTUM" in u: key = "MOMENTUM"
        elif "HUNTER" in u: key = "HUNTER"
        elif "SWEEP" in u: key = "SWEEP"
        elif "WORLD" in u: key = "WORLD"
    base = TP_FULL_TABLE.get(key, 0.005)
    return base + sp + FEE_PCT + 0.0005

def decide_eyes(sig):
    # 6-EYES SEPARATE - ONLY place where enter decision dey. No duplicate, no boost, no lie.
    # V6.10: FAST > V-PUMP > SWEEP > MOMENTUM > HUNTER > WORLD. World SHORT NO GO BLOCK others.
    # World here na PER-COIN world_cert from V20.6, no be global.
    world_cert = sig.get("world_cert", sig.get("cert", 0))
    world_dir = sig.get("direction", "NONE")
    hunt_score = sig.get("hunt_score", 0); hunt_dir = sig.get("hunt_dir", "NONE")
    spike = sig.get("vol_spike", False); pile = sig.get("pile_up", 0) + sig.get("pile_down", 0)
    sweep_done = sig.get("sweep_done", False); sweep_dir = sig.get("sweep_dir", "NONE")
    mom_score = sig.get("mom_score", 0); mom_dir = sig.get("mom_dir", "NONE")
    chg1h = sig.get("chg1h", 0); chg5 = sig.get("chg5", 0); calm = sig.get("calm", False)
    v_pump = sig.get("v_pump", False); v_score = sig.get("v_score", 0)
    reclaim = sig.get("reclaim_pct", 0)
    fast_long = sig.get("fast_long", False); fast_score = sig.get("fast_score", 0)
    hunt_need = 3 if calm else 4
    # 1. FAST: 50,000 -> 50,200 + Hunter rising + Chg5 > 0.3% - enter quick, no wait World/Spike
    fast_ready = fast_long and fast_score >= 3
    # 2. V-PUMP: Sweep + Reclaim +0.5% + No new low
    v_ready = v_pump and v_score >= 3
    sweep_ready = sweep_done and sweep_dir == "LONG"
    # 3. MOMENTUM: True Chg1h + Chg5 > 0, steady rise no need Spike
    mom_ready = mom_score >= 3 and mom_dir == "LONG"
    # 4. HUNTER: Calm 3/9, else 4/9, need Spike/Pile OR Calm + Chg5 > 0 (steady)
    hunt_ready = hunt_score >= hunt_need and hunt_dir == "LONG" and (spike or pile >= 1 or (calm and chg5 is not None and chg5 > 0))
    world_ready = world_cert >= 60 and world_dir == "LONG"
    if fast_ready: return "LONG", world_cert, world_dir, f"FAST {fast_score}/4 Chg5 {chg5:.2f}% Hunter {hunt_score}/9" if isinstance(chg5, (int, float)) else "LONG", world_cert, world_dir, f"FAST {fast_score}/4 Hunter {hunt_score}/9"
    if v_ready: return "LONG", world_cert, world_dir, f"V-PUMP {v_score}/4 Reclaim {reclaim:.2f}% Spike {spike}"
    if sweep_ready: return "LONG", world_cert, world_dir, "SWEEP"
    if mom_ready: return "LONG", world_cert, world_dir, f"MOMENTUM {mom_score}/4 Chg1h {chg1h:.2f}% Spike {spike}"
    if hunt_ready: return "LONG", world_cert, world_dir, f"HUNTER {hunt_score}/9 Calm {calm} Spike {spike} Pile {pile}"
    if world_ready: return "LONG", world_cert, world_dir, "WORLD"
    if world_dir == "SHORT": return "WAIT_SHORT", world_cert, world_dir, "NONE"
    return "WAIT", world_cert, world_dir, "NONE"

def enter_rank(enter_by):
    u = (enter_by or "").upper()
    if "FAST" in u: return 0
    if "V-PUMP" in u: return 1
    if "MOMENTUM" in u: return 2
    if "HUNTER" in u: return 3
    if "SWEEP" in u: return 4
    if "WORLD" in u: return 5
    return 99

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
log(f"START MAIN V6.10 Bal ${bal():.2f} | 11 SPOT | Need ${TOTAL_NEED:.2f} | NO MAX_OPEN - trade all money fit carry | Poll {POLL}s | 6-EYES FAST/V-PUMP/SWEEP/MOMENTUM/HUNTER/WORLD | TP FULL 100% | SLOT SIZING | RE-ENTRY")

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
            # V6.10: NO 30s COOLDOWN SKIP - coin still dey scanned after TP, re-entry guard for JOB2 go decide
            price = get_price(sym)
            if price == 0: continue
            try:
                _, candles = get_price_and_candles(sym); sig = get_signal(price, candles, symbol=sym)
            except Exception as e: log(f"[SIG-FAIL] {sym} {e}"); continue
            decision, world_cert, world_dir, enter_by = decide_eyes(sig)
            if sig.get("trap_mode") == "PILE" and enter_by != "NONE": log(f"[PILE-ALERT] {sym} PILE {sig.get('trap_dir')} ENTER BY {enter_by} Spike {sig.get('vol_spike')} {sig.get('vol_ratio')}x")
            if not sig.get("trade_ok", False): log(f"[FEE GUARD] {sym} Spread {sig.get('spread_pct')}% Need {sig.get('min_move')}% > TP 0.5% - SKIP")
            reason = f"World {world_cert}% {world_dir} | Hunter {sig.get('hunt_score')}/9 {sig.get('hunt_dir')} Spike {sig.get('vol_spike')} Pile {sig.get('pile_up',0)}/{sig.get('pile_down',0)} | Sweep {sig.get('sweep_done')} {sig.get('sweep_dir')} | Mom {sig.get('mom_dir')} {sig.get('mom_score')}/4 Chg1h {sig.get('chg1h')}% Calm {sig.get('calm')} V {sig.get('v_pump')} {sig.get('v_score')}/4 Reclaim {sig.get('reclaim_pct')}% Fast {sig.get('fast_long')} {sig.get('fast_score')}/4 | ENTER BY {enter_by} | {'; '.join(sig.get('reasons', [])[:3])}"
            scored.append((world_cert, sym, price, decision, reason, sig, enter_by))
        if not scored: log("[WAIT] No signal"); time.sleep(POLL); continue
        # V6.10 RANK: Enter-By strength > Per-Coin World > Hunter/Mom score > Spread tight. No be World only.
        def _score_key(x):
            _wc, _sym, _pr, _dec, _rs, _sg, _eb = x
            _hs = _sg.get("hunt_score", 0) + _sg.get("mom_score", 0) + _sg.get("fast_score", 0)
            _sp = _sg.get("spread_pct") or 0.05
            return (enter_rank(_eb), -_wc, -_hs, _sp)
        scored.sort(key=_score_key)
        # JOB 1: Manage held - TP FULL / DCA / HOLD - per coin - TP CHECK FIRST
        open_count = 0
        for world_cert, sym, price, decision, reason, sig, enter_by in scored:
            st = STATE[sym]; coin = COIN[sym]; held = bal(coin)
            if held >= RULES[sym]["base_prec"] and st["qty"] == 0: st.update({"avg": price, "qty": held, "spent": held * price, "last_buy": price})
            if held < RULES[sym]["base_prec"] and st["qty"] > 0: STATE[sym] = {"avg": 0, "qty": 0, "spent": 0, "last_buy": 0, "last_tp": st["last_tp"], "last_tp_price": st.get("last_tp_price", 0), "enter_by": ""}; continue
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
                if remaining < RULES[sym]["min_amt"] * 1.05: log(f"[SKIP DCA] {sym} Bal ${remaining:.2f} < min*1.05"); continue
                # DCA: use slot, no 98% for one coin - leave money for other coins
                use = min(remaining * 0.5, st["spent"])
                if use < RULES[sym]["min_amt"]: continue
                before = held
                if spot_buy(sym, use):
                    remaining -= use; time.sleep(2); after = bal(coin); bought = max(0, after - before)
                    if bought > 0: st["spent"] += use; st["qty"] += bought; st["avg"] = st["spent"] / st["qty"]; st["last_buy"] = price; log(f"[DCA] {sym} ${use:.2f} Avg {st['avg']:.4f} Rem ${remaining:.2f}")
            else: log(f"[HOLD] {sym} Avg {st['avg']:.4f} Price {price:.4f} Up {up_pct*100:.3f}% Next DCA {st['last_buy']*(1-DCA_PCT):.4f} TP FULL {tp_need*100:.3f}%")
        # JOB 2: Scan ALL unheld - MULTI-COIN - NO MAX_OPEN - NO break after 1 enter
        # Candidates = LONG + trade_ok + fee guard pass, ranked already
        candidates = []
        for world_cert, sym, price, decision, reason, sig, enter_by in scored:
            st = STATE[sym]
            if st["qty"] > 0: continue
            if bal(COIN[sym]) >= RULES[sym]["base_prec"]: continue
            if decision != "LONG" or enter_by == "NONE": continue
            if not sig.get("trade_ok", False): continue
            tp_need = tp_needs(sig, enter_by)
            if tp_need < FEE_PCT + (sig.get("spread_pct") or 0.05)/100 + 0.001: continue
            candidates.append((world_cert, sym, price, decision, reason, sig, enter_by, tp_need))
        if not candidates:
            log(f"[WAIT-ALL] No eye strong for all 11 now. Awake every 5s. Open {open_count}")
        else:
            # SLOT SIZING: if 1 candidate, use 98% (increase qty if fewer coins). If many, split BAL / count.
            # Slot must be >= min + buffer, if not, trade the ones money fit carry.
            n_cand = len(candidates)
            for world_cert, sym, price, decision, reason, sig, enter_by, tp_need in candidates:
                st = STATE[sym]
                if st["qty"] > 0: continue
                if bal(COIN[sym]) >= RULES[sym]["base_prec"]: continue
                log(f"[PICK] {sym} World {world_cert}% {decision} | {reason} | Spread {sig.get('spread_pct')}% Need {sig.get('min_move')}% TP FULL {tp_need*100:.3f}% BY {enter_by} | Bal ${BAL:.2f} Open {open_count} Candidates {n_cand}")
                # IMMEDIATE RE-ENTRY GUARD: if just TP this coin, only re-enter if price move +0.1% from last TP OR new FAST/V-PUMP
                last_tp_price = st.get("last_tp_price", 0)
                if last_tp_price and price < last_tp_price * 1.001 and "FAST" not in enter_by and "V-PUMP" not in enter_by:
                    log(f"[SKIP RE-ENTRY] {sym} just TP at {last_tp_price:.4f}, price {price:.4f} no move +0.1% yet - wait for new pump"); continue
                if remaining < RULES[sym]["min_amt"] * 1.05: log(f"[SKIP ENTER] {sym} Bal ${remaining:.2f} < min*1.05 ${RULES[sym]['min_amt']*1.05:.2f} - need top-up, try next coin"); continue
                # Slot: single candidate = use almost all remaining (qty scale up). Many = split.
                if n_cand == 1: use = remaining * 0.98
                else: use = min(remaining, max(BAL / n_cand, RULES[sym]["min_amt"] * 1.05))
                # If slot < min, try next coin wey min small - no force am
                if use < RULES[sym]["min_amt"]: log(f"[SKIP ENTER] {sym} Use ${use:.2f} < min"); continue
                # If remaining small, cap use to remaining
                use = min(use, remaining)
                before = bal(COIN[sym])
                if spot_buy(sym, use):
                    remaining -= use; time.sleep(2); after = bal(COIN[sym]); bought = max(0, after - before)
                    if bought > 0:
                        st.update({"spent": st["spent"] + use, "qty": st["qty"] + bought, "avg": (st["spent"] + use) / (st["qty"] + bought) if st["qty"] + bought else price, "last_buy": price, "enter_by": enter_by, "last_tp_price": 0})
                        open_count += 1
                        log(f"[ENTER] {sym} BUY BY {enter_by} World {world_cert}% ${use:.2f} @ {price:.4f} Rem ${remaining:.2f} TP FULL {tp_need*100:.3f}%")
                    # NO break - continue to next best coin, enter next one same loop
                else:
                    log(f"[BUY-FAIL-NEXT] {sym} try next coin wey get signal"); continue
                if remaining < min(RULES[s]["min_amt"] for s in COINS) * 1.05: log(f"[STOP ENTER] Remaining ${remaining:.2f} < smallest min - stop"); break
        time.sleep(POLL)
    except Exception as e: log(f"[ERR] {e}"); traceback.print_exc(); time.sleep(POLL)
