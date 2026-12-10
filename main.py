# MAIN V8 - FUT LONG 50x + SPOT DIP - CLEAN - Brain = data_engine
# V8 RULES (ALL COINS):
# FUT: Per-coin World >75% + Sessional Hunters >=3/5 for 3 polls (15s). No overall world. No 1-poll enter.
# TP: $500 rung + Spread + Fee + Funding + Buffer, by % per coin. SL: $600 wick.
# WEAK TP V2: Dynamic Lock = max($1.00, Fee+Spread+$0.30). If locked + profit drop 30% OR World<60% OR Hunters drop 2 OR Chg5<0 -> close. If World>75% + Hunters ok + Chg5>0 -> HOLD to real TP.
# COOLDOWN: SL = 5min (300s), TP = 60s. Must re-confirm 3 polls after cooldown.
# SPOT: Buy dump, TP over Fees+Spread only, DCA -0.8%/-1.6%/-2.4%, No SL. Spot free for little/medium pumps.
# QTY: Dynamic per-coin - Qty = (Reserve x 50) / Coin Price. Reserve = $5.20 + $5.20 per +$11 profit.
# USDT.D GUARD: If USDT Dominance rising fast -> Futures PAUSE, Spot only.
# KEPT FROM V7.4: sync_live, sync_mins, spot top-up sell, fut open/close isolated, DCA, logs, ping server.
import os, time, threading, traceback, datetime, math, requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from bybit_client import bybit_get, bybit_post
from data_engine import get_signal, get_price_and_candles, fetch_real_min_bybit

def log(m): print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)

COINS = ["XAUTUSDT","BTCUSDT","ETHUSDT","SUIUSDT","SOLUSDT","BNBUSDT","XRPUSDT","LINKUSDT","HYPEUSDT","AVAXUSDT","DOGEUSDT"]
COIN = {s: s.replace("USDT","") for s in COINS}
POLL, FEE_SPOT, FEE_FUT, FUNDING, BUFFER = 5, 0.002, 0.0011, 0.0001, 0.001
FUT_LEV, FUT_RESERVE_BASE, SPOT_AMT_BASE = 50, 5.20, 5.20
COOL_SL, COOL_TP = 300, 60  # V8: SL 5min, TP 60s
RULES, LAST_PRICE = {}, {}
PUMP_WATCH = {s: 0 for s in COINS}  # 3-poll confirm counter per coin
PUMP_HUNTER_AT_START = {s: 0 for s in COINS}
USDT_D_LAST, USDT_D_RISING = 0.0, False

STATE = {s: {"mode": "", "avg": 0, "qty": 0, "spent": 0, "margin": 0, "last_buy": 0, "last_tp": 0, "last_tp_price": 0, "enter_by": "", "dca": 0, "tp": 0, "sl": 0, "cool": 0, "legacy": False, "peak_net": 0, "locked": False, "lock_need": 1.0, "hunter_entry": 0} for s in COINS}
DAY_PROFIT, DAY_TRADES, CUR_DAY, LAST_MIN_LOG = 0, 0, datetime.datetime.now().day, 0
DEPLOY_BAL, PROFIT_DEPLOY = 0.0, 0.0
WINS, LOSSES = 0, 0

# ---------- BAL / PRICE ----------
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

def get_price(sym, cat="spot"):
    try:
        p = float(bybit_get("/v5/market/tickers", {"category": cat, "symbol": sym})["result"]["list"][0]["lastPrice"])
        if p > 0: LAST_PRICE[sym] = p; return p
    except Exception: pass
    return LAST_PRICE.get(sym, 0.0)

def btc_price(): return get_price("BTCUSDT", "linear") or get_price("BTCUSDT", "spot") or 47500.0

def dyn_reserve():
    steps = int(max(0, PROFIT_DEPLOY) // 11)
    return FUT_RESERVE_BASE + steps * 5.20

def dyn_spot_amt(bal_now, n_cands):
    if bal_now < 21: return SPOT_AMT_BASE
    half = bal_now / 2.0
    if n_cands <= 1: return round(half, 2)
    return round(max(SPOT_AMT_BASE, half / max(1, n_cands)), 2)

# ---------- USDT.D GUARD ----------
def usdt_dominance():
    global USDT_D_LAST, USDT_D_RISING
    try:
        r = requests.get("https://api.coingecko.com/api/v3/global", timeout=5).json()
        d = float(r["data"]["market_cap_percentage"].get("usdt", 0))
        if USDT_D_LAST > 0:
            # rising fast = +0.15% in one check -> fear, pause futures
            USDT_D_RISING = (d - USDT_D_LAST) >= 0.15
            if USDT_D_RISING: log(f"[USDT.D GUARD] USDT.D {USDT_D_LAST:.2f}% -> {d:.2f}% RISING - fear, FUT PAUSE, Spot only")
        USDT_D_LAST = d
        return d
    except Exception:
        return USDT_D_LAST  # if fail, neutral - allow futures

# ---------- MINS / QTY ----------
def sync_mins():
    b = bal()
    for s in COINS:
        real_min, base_prec, tick, min_qty, p_now, spread = fetch_real_min_bybit(s)
        sell_min_qty = min_qty; sell_min_amt = real_min or 5.0
        try:
            r = bybit_get("/v5/market/instruments-info", {"category": "spot", "symbol": s})
            lot = r["result"]["list"][0].get("lotSizeFilter", {})
            if lot.get("minOrderQty"): sell_min_qty = float(lot["minOrderQty"])
            if lot.get("minOrderAmt"): sell_min_amt = float(lot["minOrderAmt"])
        except Exception: pass
        if real_min is None:
            if s not in RULES: RULES[s] = {"min_amt": None, "base_prec": 0.001, "tick": 0.01, "min_qty": 0, "sell_min_qty": 0, "sell_min_amt": 5.0}
            continue
        RULES[s] = {"min_amt": real_min, "base_prec": base_prec, "tick": tick, "min_qty": min_qty, "sell_min_qty": sell_min_qty, "sell_min_amt": sell_min_amt}
        log(f"[MIN-BYBIT] {s} Buy Min=${real_min:.2f} Price ${p_now:.4f} Spread {spread:.4f}% | Sell Min Qty={sell_min_qty} Sell Min $={sell_min_amt:.2f} | {'UNLOCKED' if b >= real_min else 'LOCKED'}")
    return sum(RULES[s]["min_amt"] for s in COINS if RULES[s].get("min_amt") is not None)

def round_qty(qty, prec, up=False):
    if prec >= 1: return math.ceil(qty) if up else math.floor(qty)
    dec = -int(math.floor(math.log10(prec))); m = 10 ** dec
    return math.ceil(qty * m) / m if up else math.floor(qty * m) / m

def fut_qty_per_coin(sym, price):
    # V8 Dynamic Qty - per coin, no BTC normalization
    if price <= 0: return 0
    margin = dyn_reserve()
    q = (margin * FUT_LEV) / price
    prec = RULES.get(sym, {}).get("base_prec") or 0.001
    if prec >= 1: return math.floor(q)
    dec = -int(math.floor(math.log10(prec))); m = 10 ** dec
    return math.floor(q * m) / m

def tp_calc(spread, btc_p, is_fut):
    fee = FEE_FUT if is_fut else FEE_SPOT
    cost = spread / 100 + fee + (FUNDING if is_fut else 0)
    rung = 500.0 + (0 if cost <= 0.003 else 100 if cost <= 0.005 else 200 if cost <= 0.007 else 300)
    return rung / btc_p + spread / 100 + fee + (FUNDING if is_fut else 0) + BUFFER, rung

def spot_tp_need(spread):
    # V8 Spot: over fees + spread only - no $500 wick
    return spread / 100 + FEE_SPOT + BUFFER + 0.002

def sl_pct(btc_p): return 600.0 / btc_p
def warn_pct(btc_p): return 500.0 / btc_p

def wicks_to_tp(price, tp_price, btc_p):
    if price <= 0 or btc_p <= 0: return 99.9
    wick_price = price * (100.0 / btc_p)
    if wick_price <= 0: return 99.9
    return max(0.0, (tp_price - price) / wick_price)

def win_rate():
    tot = WINS + LOSSES
    return (WINS / tot * 100) if tot > 0 else 0.0

def log_win_loss(sym, mode, profit, is_win, tp_pct):
    global WINS, LOSSES
    if is_win: WINS += 1
    else: LOSSES += 1
    tag = "WIN" if is_win else "LOSS"
    log(f"[{tag}] {sym} {mode} Profit ${profit:+.2f} | TP {tp_pct*100:.2f}% | Wins {WINS} Losses {LOSSES} WinRate {win_rate():.1f}% | Day ${DAY_PROFIT:.2f} Trades {DAY_TRADES}")

# ---------- V8 DECIDE - PER COIN ONLY ----------
def hunters_ok(sig):
    # data_engine gives hunt_score /9. 3/5 = 60% = 5.4/9 -> need >=6/9
    # If engine ever gives /5, need >=3/5
    hs = sig.get("hunt_score", 0) or 0
    hd = sig.get("hunt_dir", "NONE")
    if hd != "LONG": return False, hs
    # Normalize to /5
    h5 = hs * 5.0 / 9.0 if hs > 5 else float(hs)
    return h5 >= 3.0, hs

def decide_v8(sym, sig, usdt_rising):
    wc = sig.get("world_cert", sig.get("cert", 0)) or 0
    wd = sig.get("direction", "NONE")
    chg5 = sig.get("chg5", 0) or 0
    h_ok, hs = hunters_ok(sig)
    # FUT: per-coin World >75% + Hunters >=3/5 + direction LONG
    # 3-poll confirm handled in main loop via PUMP_WATCH
    per_coin_pass = wc > 75 and wd == "LONG" and h_ok
    if usdt_rising and per_coin_pass:
        return "WAIT_USDT", wc, wd, hs, chg5, False
    if per_coin_pass:
        return "FUT_CAND", wc, wd, hs, chg5, True
    # SPOT: dip - free, no 3-poll, no 75% rule
    if chg5 < -1.5:
        return "SPOT_DIP", wc, wd, hs, chg5, False
    return "WAIT", wc, wd, hs, chg5, False

def weak_tp_v2_need(spent, spread):
    # Dynamic Weak TP $: max($1.00, fee + spread cost + $0.30)
    # If spread/fee high, lock rises to $1.20 / $1.50 etc so profit always covers them
    fee_cost = spent * (FEE_FUT + FUNDING)
    spread_cost = spent * (spread or 0.05) / 100.0
    return max(1.00, fee_cost + spread_cost + 0.30)

# ---------- ORDERS ----------
def fut_setup(sym):
    try: bybit_post("/v5/position/set-leverage", {"category": "linear", "symbol": sym, "buyLeverage": str(FUT_LEV), "sellLeverage": str(FUT_LEV)})
    except Exception: pass
    try: bybit_post("/v5/position/switch-isolated", {"category": "linear", "symbol": sym, "tradeMode": 1, "buyLeverage": str(FUT_LEV), "sellLeverage": str(FUT_LEV), "positionIdx": 0})
    except Exception: pass

def fut_open(sym, qty, tp, sl):
    fut_setup(sym)
    r = bybit_post("/v5/order/create", {"category": "linear", "symbol": sym, "side": "Buy", "orderType": "Market", "qty": str(qty), "positionIdx": 0, "takeProfit": str(tp), "stopLoss": str(sl), "tpslMode": "Full", "tpTriggerBy": "LastPrice", "slTriggerBy": "LastPrice", "tpOrderType": "Market", "slOrderType": "Market"})
    if str(r.get("retCode")) != "0": log(f"[FUT FAILED] {sym} {str(r)[:200]}"); return False
    log(f"[FUT OPEN] {sym} LONG {qty} TP {tp:.4f} SL {sl:.4f} 50x Isolated Hidden"); return True

def fut_close(sym, qty):
    r = bybit_post("/v5/order/create", {"category": "linear", "symbol": sym, "side": "Sell", "orderType": "Market", "qty": str(qty), "positionIdx": 0, "reduceOnly": True})
    if str(r.get("retCode")) != "0": log(f"[FUT CLOSE FAILED] {sym} {str(r)[:200]}"); return False
    log(f"[FUT CLOSE] {sym} {qty} closed"); return True

def spot_buy(sym, amt):
    rule = RULES.get(sym)
    if not rule or rule.get("min_amt") is None: return False
    q = round(float(amt), 2)
    if q < rule["min_amt"]: return False
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": sym, "side": "Buy", "orderType": "Market", "qty": str(q)})
    if str(r.get("retCode")) != "0": log(f"[SPOT BUY FAILED] {sym} {str(r)[:200]}"); return False
    log(f"[SPOT BUY] {sym} ${q:.2f} Market Buy (USDT qty)"); return True

def spot_sell(sym, qty):
    rule = RULES.get(sym)
    if not rule: return False
    qty = round_qty(qty, rule["base_prec"])
    if qty <= 0: return False
    price_now = get_price(sym)
    sell_min_qty = rule.get("sell_min_qty") or 0; sell_min_amt = rule.get("sell_min_amt") or 5.0
    needs_topup = (qty < sell_min_qty) or (qty * price_now < sell_min_amt)
    if needs_topup:
        need_qty = max(sell_min_qty - qty, 0); need_usd = max(sell_min_amt - qty * price_now, 0)
        top_up_usd = max(need_qty * price_now, need_usd) + 0.50
        log(f"[TOP-UP FOR SELL] {sym} Held {qty} < Sell Min Qty {sell_min_qty} / Value ${qty*price_now:.2f} < Min ${sell_min_amt:.2f} - buying top-up ${top_up_usd:.2f} to reach sellable, then sell all.")
        if not spot_buy(sym, round(top_up_usd, 2)): log(f"[TOP-UP FAILED] {sym} cannot top-up, hold for now"); return False
        time.sleep(2); qty = bal(COIN[sym]); qty = round_qty(qty, rule["base_prec"]); price_now = get_price(sym)
        log(f"[TOP-UP DONE] {sym} New held {qty} Value ${qty*price_now:.2f} - now sellable, selling all")
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": sym, "side": "Sell", "orderType": "Market", "qty": str(qty)})
    if str(r.get("retCode")) != "0":
        if "170140" in str(r): log(f"[HOLD TP SPOT - 170140] {sym} Still below sell min after top-up - hold, no spam"); return False
        log(f"[SPOT SELL FAILED] {sym} {str(r)[:200]}"); return False
    log(f"[SPOT SELL] {sym} {qty} sold ${qty*price_now:.2f}"); return True

# ---------- SYNC LIVE (KEPT) ----------
def sync_live():
    for s in list(STATE.keys()):
        if s not in COINS:
            STATE.pop(s, None); log(f"[IGNORE] {s} no be for this bot - skip"); continue
    for s in COINS:
        held = bal(COIN[s]); prec = RULES.get(s, {}).get("base_prec") or 0.001
        if held >= prec and STATE[s]["mode"] == "":
            p = get_price(s); STATE[s].update({"mode": "SPOT-LEGACY", "avg": p, "qty": held, "spent": held * p, "last_buy": p, "legacy": True})
            log(f"[SYNC-SPOT] {s} held {held} Avg {p:.4f} - legacy, manage till close")
        elif STATE[s]["mode"] in ("SPOT", "SPOT-LEGACY") and held < prec:
            log(f"[SYNC-LIVE] {s} Spot live 0 but STATE say hold - clear stale"); STATE[s].update({"mode": "", "qty": 0, "avg": 0, "spent": 0, "legacy": False})
    try:
        r = bybit_get("/v5/position/list", {"category": "linear", "settleCoin": "USDT"})
        live_fut = {}
        for p in r.get("result", {}).get("list", []):
            sym = p.get("symbol"); size = float(p.get("size") or 0)
            if sym not in COINS:
                if size > 0: log(f"[IGNORE] {sym} FUT {size} no be for this bot - skip")
                continue
            if size > 0: live_fut[sym] = p
            if sym in COINS and size > 0 and STATE[sym]["mode"] == "":
                e = float(p.get("avgPrice") or 0) or get_price(sym, "linear")
                STATE[sym].update({"mode": "FUT-LEGACY", "avg": e, "qty": size, "spent": size * e, "margin": size * e / FUT_LEV, "last_buy": e, "legacy": True})
                log(f"[SYNC-FUT] {sym} LONG {size} @ {e:.4f} - legacy, manage till close")
        for s in COINS:
            if STATE[s]["mode"] in ("FUT", "FUT-LEGACY") and s not in live_fut:
                log(f"[SYNC-LIVE] {s} FUT live 0 but STATE say hold - clear stale"); STATE[s].update({"mode": "", "qty": 0, "avg": 0, "spent": 0, "margin": 0, "legacy": False})
    except Exception as e: log(f"[SYNC-FUT FAIL] {e}")

def reset(sym):
    log(f"[RESET] {sym} Legacy closed, now on V8")
    STATE[sym] = {"mode": "", "avg": 0, "qty": 0, "spent": 0, "margin": 0, "last_buy": 0, "last_tp": 0, "last_tp_price": 0, "enter_by": "", "dca": 0, "tp": 0, "sl": 0, "cool": time.time() + COOL_TP, "legacy": False, "peak_net": 0, "locked": False, "lock_need": 1.0, "hunter_entry": 0}

def clear(sym, is_legacy, was_sl=False):
    if is_legacy: reset(sym)
    else:
        cool = COOL_SL if was_sl else COOL_TP
        STATE[sym].update({"mode": "", "avg": 0, "qty": 0, "spent": 0, "margin": 0, "last_tp": time.time(), "last_tp_price": STATE[sym]["avg"], "cool": time.time() + cool, "enter_by": "", "dca": 0, "peak_net": 0, "locked": False, "lock_need": 1.0, "hunter_entry": 0})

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
DEPLOY_BAL = bal()
log(f"START MAIN V8 Bal ${DEPLOY_BAL:.2f} | 11 coins FUT LONG 50x + SPOT DIP | Per-coin World>75% + Hunters 3/5 3 polls | Weak TP V2 Dynamic $1 Lock | Cooldown SL 5min | Spot TP over fees | Qty per-coin | USDT.D Guard | Poll {POLL}s")
sync_live()

while True:
    try:
        if os.getenv("PAUSE_BOT") == "1": time.sleep(POLL); continue
        today = datetime.datetime.now().day
        if today != CUR_DAY: log(f"[DAILY] Profit ${DAY_PROFIT:.2f} Trades {DAY_TRADES} Wins {WINS} Losses {LOSSES} WinRate {win_rate():.1f}%"); CUR_DAY, DAY_PROFIT, DAY_TRADES = today, 0, 0
        BAL = bal(); PROFIT_DEPLOY = BAL - DEPLOY_BAL
        if time.time() - LAST_MIN_LOG > 120: LAST_MIN_LOG = time.time(); sync_mins(); usdt_dominance()
        sync_live()
        BTC_P = btc_price(); remaining = BAL; scored = []
        RESERVE_NOW = dyn_reserve()
        usdt_rising = USDT_D_RISING
        for sym in COINS:
            price = get_price(sym)
            if price == 0: continue
            try: _, candles = get_price_and_candles(sym); sig = get_signal(price, candles, symbol=sym)
            except Exception as e: log(f"[SIG-FAIL] {sym} {e}"); continue
            decision, wc, wd, hs, chg5, fut_pass = decide_v8(sym, sig, usdt_rising)
            # 3-poll confirm for FUT only
            if decision == "FUT_CAND":
                if STATE[sym]["mode"] == "":
                    PUMP_WATCH[sym] += 1
                    if PUMP_WATCH[sym] == 1: PUMP_HUNTER_AT_START[sym] = hs
                    log(f"[PUMP WATCH] {sym} {PUMP_WATCH[sym]}/3 World {wc}% Hunters {hs}/9 Chg5 {chg5}% - dey confirm")
                    if PUMP_WATCH[sym] < 3:
                        decision = "WAIT_PUMP"
                    else:
                        PUMP_WATCH[sym] = 0
                        decision = "FUT_LONG"
                        log(f"[PUMP CONFIRMED] {sym} 3/3 polls World {wc}% Hunters {hs}/9 - ENTER")
                else:
                    decision = "WAIT"
            else:
                # reset watch if pump dies - no partial credit
                if PUMP_WATCH[sym] > 0 and decision != "WAIT_PUMP":
                    log(f"[PUMP FAKE] {sym} pump die - World {wc}% Hunters {hs}/9 - reset 0/3, no enter")
                    PUMP_WATCH[sym] = 0
            if decision == "WAIT_USDT": log(f"[USDT.D PAUSE] {sym} World {wc}% Hunters {hs}/9 but USDT.D rising - FUT pause, Spot only")
            reason = f"World {wc}% {wd} | Hunter {hs}/9 {sig.get('hunt_dir')} | Chg5 {chg5}% | Mom {sig.get('mom_dir')} {sig.get('mom_score')}/4 | Chg1h {sig.get('chg1h')}%"
            scored.append((wc, sym, price, decision, reason, sig, hs, chg5))
        if not scored: log("[WAIT] No signal"); time.sleep(POLL); continue
        scored.sort(key=lambda x: -x[0])
        open_count = 0
        # --- MANAGE OPEN ---
        for _, sym, price, decision, reason, sig, hs, chg5 in scored:
            st = STATE[sym]
            if st["mode"] == "" or st["qty"] <= 0 or st["avg"] <= 0: continue
            open_count += 1; spread = sig.get("spread_pct") or 0.05
            wc = sig.get("world_cert", sig.get("cert", 0)) or 0
            if st["mode"] in ("FUT", "FUT-LEGACY"):
                tp_need, rung = tp_calc(spread, BTC_P, True); sl_need = sl_pct(BTC_P); up = (price - st["avg"]) / st["avg"]
                tp_price = st["avg"] * (1 + tp_need); wicks = wicks_to_tp(price, tp_price, BTC_P)
                gross = (price - st["avg"]) * st["qty"]; fee = st["spent"] * FEE_FUT; net = gross - fee
                # Track peak + dynamic lock
                if net > st.get("peak_net", 0): st["peak_net"] = net
                lock_need = weak_tp_v2_need(st["spent"], spread); st["lock_need"] = lock_need
                if net >= lock_need and not st.get("locked"):
                    st["locked"] = True; log(f"[PROFIT LOCK] {sym} Net ${net:.2f} >= Lock ${lock_need:.2f} (Fee+Spread+0.30) Peak ${st['peak_net']:.2f} - no go back to SL")
                if up <= -warn_pct(BTC_P): log(f"[WICK-WARN] {sym} FUT {up*100:.2f}% near $500 wick")
                log(f"[DATA FUT] {sym} {decision} | {reason} | Up {up*100:.3f}% Net ${net:.2f} Peak ${st['peak_net']:.2f} Lock ${lock_need:.2f} Locked {st.get('locked')} Avg {st['avg']:.4f} Price {price:.4f} TP {tp_need*100:.2f}% (${rung:.0f}) SL -{sl_need*100:.2f}% | Wicks {wicks:.1f}")
                if up >= tp_need:
                    if fut_close(sym, st["qty"]): DAY_PROFIT += net; DAY_TRADES += 1; remaining += st["margin"] + net; log(f"[TP DONE FUT] {sym} Profit ${net:.2f} TP {tp_need*100:.2f}% Day ${DAY_PROFIT:.2f}"); log_win_loss(sym, "FUT", net, True, tp_need); clear(sym, st["legacy"], was_sl=False)
                elif up <= -sl_need:
                    if fut_close(sym, st["qty"]): DAY_PROFIT += net; DAY_TRADES += 1; log(f"[SL DONE FUT] {sym} Loss ${net:.2f} - cool 5min, no revenge"); log_win_loss(sym, "FUT", net, False, tp_need); clear(sym, st["legacy"], was_sl=True)
                elif st.get("locked"):
                    # V8 Weak TP V2: if scores still good -> HOLD to real TP, do NOT cut
                    h_ok, _ = hunters_ok(sig)
                    still_strong = wc > 75 and sig.get("direction") == "LONG" and h_ok and (chg5 or 0) > 0
                    if still_strong:
                        log(f"[HOLD STRONG] {sym} Locked but scores still good World {wc}% Hunters {hs}/9 Chg5 {chg5}% - HOLD to real TP ${tp_price:.4f}")
                    else:
                        drop30 = st["peak_net"] > 0 and net <= st["peak_net"] * 0.70
                        world_weak = wc < 60
                        hunter_drop = hs <= max(0, st.get("hunter_entry", hs) - 2)
                        chg_neg = (chg5 or 0) < 0
                        if drop30 or world_weak or hunter_drop or chg_neg:
                            if fut_close(sym, st["qty"]): DAY_PROFIT += net; DAY_TRADES += 1; remaining += st["margin"] + net; log(f"[WEAK TP V2] {sym} Locked then weak - Drop30 {drop30} WorldWeak {world_weak} HunterDrop {hunter_drop} ChgNeg {chg_neg} - TP early Profit ${net:.2f} no wait SL"); log_win_loss(sym, "FUT-WEAK", net, True, up); clear(sym, st["legacy"], was_sl=False)
                        else:
                            log(f"[HOLD LOCKED] {sym} Net ${net:.2f} Peak ${st['peak_net']:.2f} - wait, no weak trigger yet")
                else:
                    log(f"[HOLD FUT] {sym} Avg {st['avg']:.4f} Price {price:.4f} Up {up*100:.3f}% Net ${net:.2f} TP {tp_need*100:.2f}% SL -{sl_need*100:.2f}% | Wicks {wicks:.1f}")
            else:
                # SPOT - TP over fees+spread only
                tp_need_spot = spot_tp_need(spread); up = (price - st["avg"]) / st["avg"]; up_usd = (price - st["avg"]) * st["qty"]
                tp_price = st["avg"] * (1 + tp_need_spot); wicks = wicks_to_tp(price, tp_price, BTC_P)
                log(f"[DATA SPOT] {sym} {decision} | {reason} | Up {up*100:.3f}% Up$ ${up_usd:.2f} Avg {st['avg']:.4f} Price {price:.4f} TP {tp_need_spot*100:.2f}% (over fees) | Wicks {wicks:.1f}")
                if up >= tp_need_spot:
                    held = bal(COIN[sym]); fee = st["spent"] * FEE_SPOT; net = up_usd - fee
                    if up_usd < fee + 0.01: log(f"[HOLD TP SPOT] {sym} profit ${up_usd:.4f} < fee - hold"); continue
                    if spot_sell(sym, held): DAY_PROFIT += net; DAY_TRADES += 1; remaining += held * price; log(f"[TP DONE SPOT] {sym} Profit ${net:.2f} TP {tp_need_spot*100:.2f}% Day ${DAY_PROFIT:.2f}"); log_win_loss(sym, "SPOT", net, True, tp_need_spot); clear(sym, st["legacy"], was_sl=False)
                elif st["last_buy"] > 0 and price <= st["last_buy"] * 0.992 and st["dca"] < 3:
                    fut_opp = any(d == "FUT_LONG" for _, _, _, d, _, _, _, _ in scored)
                    if fut_opp: log(f"[SKIP DCA] {sym} FUT opportunity dey - long all first"); continue
                    spot_amt_now = dyn_spot_amt(BAL, 1)
                    if remaining - spot_amt_now < RESERVE_NOW: log(f"[SKIP DCA] {sym} Rem ${remaining:.2f} go touch ${RESERVE_NOW:.2f} FUT Reserve"); continue
                    before = bal(COIN[sym])
                    if spot_buy(sym, spot_amt_now):
                        remaining -= spot_amt_now; time.sleep(2); after = bal(COIN[sym]); bought = max(0, after - before)
                        if bought > 0: st["spent"] += spot_amt_now; st["qty"] += bought; st["avg"] = st["spent"] / st["qty"]; st["last_buy"] = price; st["dca"] += 1; log(f"[DCA] {sym} ${spot_amt_now:.2f} DCA {st['dca']}/3 Avg {st['avg']:.4f} Rem ${remaining:.2f}")
                else: log(f"[HOLD SPOT] {sym} Avg {st['avg']:.4f} Price {price:.4f} Up {up*100:.3f}% TP {tp_need_spot*100:.2f}% DCA {st['dca']}/3 | Wicks {wicks:.1f}")
        # --- NEW ENTRIES ---
        fut_cands = [x for x in scored if x[3] == "FUT_LONG" and STATE[x[1]]["mode"] == ""]
        spot_cands = [x for x in scored if x[3] == "SPOT_DIP" and STATE[x[1]]["mode"] == ""]
        reserve_now = 0.0 if fut_cands else RESERVE_NOW
        for _, sym, price, decision, reason, sig, hs, chg5 in fut_cands:
            st = STATE[sym]
            if st["mode"] != "": continue
            if time.time() < st["cool"]: log(f"[COOL] {sym} cool till {int(st['cool']-time.time())}s left - wait, must re-confirm 3 polls after"); continue
            spread = sig.get("spread_pct") or 0.05; tp_need, rung = tp_calc(spread, BTC_P, True); sl_need = sl_pct(BTC_P)
            qty = fut_qty_per_coin(sym, price)
            if qty <= 0: continue
            margin = qty * price / FUT_LEV
            if remaining < margin: log(f"[SKIP-FUT-AFFORD] {sym} need margin ${margin:.2f}, remain ${remaining:.2f}"); continue
            if BAL >= 21 and remaining < (BAL / 2.0) and margin > (BAL / 2.0): log(f"[SKIP-FUT-SPLIT] {sym} Futures half ${BAL/2:.2f} - margin too big"); continue
            tp_p = price * (1 + tp_need); sl_p = price * (1 - sl_need); wicks = wicks_to_tp(price, tp_p, BTC_P)
            log(f"[PICK FUT] {sym} World {sig.get('world_cert')}% | {reason} | TP {tp_need*100:.2f}% (${rung:.0f}) SL -{sl_need*100:.2f}% | Qty {qty} Margin ${margin:.2f} Bal ${BAL:.2f} Rem ${remaining:.2f} Reserve ${RESERVE_NOW:.2f}")
            if fut_open(sym, qty, tp_p, sl_p):
                remaining -= margin; STATE[sym].update({"mode": "FUT", "avg": price, "qty": qty, "spent": qty * price, "margin": margin, "last_buy": price, "enter_by": f"WORLD+HUNTER {sig.get('world_cert')}% {hs}/9", "tp": tp_p, "sl": sl_p, "cool": 0, "peak_net": 0, "locked": False, "lock_need": 1.0, "hunter_entry": hs})
                log(f"[ENTRY FUT] {sym} LONG World {sig.get('world_cert')}% Hunters {hs}/9 | Entry ${price:.4f} Qty {qty} Margin ${margin:.2f} | TP ${tp_p:.4f} (+{tp_need*100:.2f}%) SL ${sl_p:.4f} (-{sl_need*100:.2f}%) | Wicks {wicks:.1f} | Rem ${remaining:.2f}")
        for _, sym, price, decision, reason, sig, hs, chg5 in spot_cands:
            st = STATE[sym]
            if st["mode"] != "": continue
            if time.time() < st["cool"]: log(f"[COOL SPOT] {sym} cool - wait"); continue
            spread = sig.get("spread_pct") or 0.05; tp_need_spot = spot_tp_need(spread)
            spot_amt_now = dyn_spot_amt(BAL, len(spot_cands))
            if remaining - spot_amt_now < reserve_now: log(f"[SKIP-SPOT-RESERVE] {sym} Rem ${remaining:.2f} go touch ${reserve_now:.2f} FUT Reserve"); continue
            tp_p = price * (1 + tp_need_spot); wicks = wicks_to_tp(price, tp_p, BTC_P)
            log(f"[PICK SPOT] {sym} World {sig.get('world_cert')}% | {reason} | TP {tp_need_spot*100:.2f}% (over fees) | Amt ${spot_amt_now:.2f} Bal ${BAL:.2f} Rem ${remaining:.2f} Reserve ${reserve_now:.2f}")
            before = bal(COIN[sym])
            if spot_buy(sym, spot_amt_now):
                remaining -= spot_amt_now; time.sleep(2); after = bal(COIN[sym]); bought = max(0, after - before)
                if bought > 0: STATE[sym].update({"mode": "SPOT", "avg": price, "qty": bought, "spent": spot_amt_now, "last_buy": price, "enter_by": "SPOT-DIP", "dca": 0, "cool": 0, "tp": tp_p}); log(f"[ENTRY SPOT] {sym} DIP | Entry ${price:.4f} Qty {bought} ${spot_amt_now:.2f} | TP ${tp_p:.4f} (+{tp_need_spot*100:.2f}%) No SL | Wicks {wicks:.1f} | Rem ${remaining:.2f}")
        if not fut_cands and not spot_cands: log(f"[WAIT-ALL] Nothing dey pump, nothing dey dump. Open {open_count} Wins {WINS} Losses {LOSSES} WinRate {win_rate():.1f}% Reserve ${RESERVE_NOW:.2f} USDT.D Rising {USDT_D_RISING}")
        time.sleep(POLL)
    except Exception as e: log(f"[ERR] {e}"); traceback.print_exc(); time.sleep(POLL)
