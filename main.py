# MAIN V9.4 SPEED + PER-COIN + TRAILING LOCK - FUT LONG 50x + SPOT DIP - Brain = data_engine V9.4
# V9.4: sync_live throttle 20s (no position), Hunter>=8 confirm 2 polls, PUMP fail decay -1 no reset 0, Loop time log.
# ENTRY: World (Macro40+Live60) >= Per-Coin Need OR Comp (Need-5+Hunter7+Vol per-coin+0.5)
# OR LIVE PUMP per-coin COIN_RULES. + Hunter>=6 + GoodPump + SessionLong.
# WEAK TP TRAILING: Secured Fee+Spread+Funding+$0.30. Breathe $150, Hard $100.
# SPOT: Dip -1.5%, TP over fees, DCA, No SL. USDT.D Guard.
import os, time, threading, traceback, datetime, math, requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from bybit_client import bybit_get, bybit_post
from data_engine import get_signal, get_price_and_candles, fetch_real_min_bybit, trailing_lock_zone

_bal_cache = {'v': 0.0, 't': 0}
def live_bal():
    now = time.time()
    if now - _bal_cache['t'] >= 60:
        _bal_cache['t'] = now
        try:
            v = bal()
            if v > 0 or _bal_cache['v'] == 0:
                _bal_cache['v'] = v
        except Exception:
            pass
    return _bal_cache['v']
def log(m): print(f"[{time.strftime('%H:%M:%S')}] [Bal ${live_bal():.2f}] {m}", flush=True)

COINS = ["XAUTUSDT","BTCUSDT","ETHUSDT","SUIUSDT","SOLUSDT","BNBUSDT","XRPUSDT","LINKUSDT","HYPEUSDT","AVAXUSDT","DOGEUSDT"]
COIN = {s: s.replace("USDT","") for s in COINS}
POLL, FEE_SPOT, FEE_FUT, FUNDING, BUFFER = 5, 0.002, 0.0011, 0.0001, 0.001
FUT_LEV, FUT_RESERVE_BASE, SPOT_AMT_BASE = 50, 5.20, 5.20
COOL_SL, COOL_TP = 300, 60
RULES, LAST_PRICE = {}, {}
PUMP_WATCH = {s: 0 for s in COINS}
WEAK_WATCH = {s: 0 for s in COINS}
USDT_D_LAST, USDT_D_RISING = 0.0, False
WORLD_NEED = {"BTCUSDT": 70, "ETHUSDT": 70, "SOLUSDT": 65, "SUIUSDT": 65, "HYPEUSDT": 65, "AVAXUSDT": 65, "LINKUSDT": 65, "DOGEUSDT": 62, "XRPUSDT": 62, "XAUTUSDT": 60, "BNBUSDT": 60}
COIN_RULES = {
 "XAUTUSDT": {"chg": 0.05, "chg_strong": 0.03, "vol": 1.1, "live": 80},
 "BTCUSDT":  {"chg": 0.10, "chg_strong": 0.07, "vol": 1.3, "live": 80},
 "ETHUSDT":  {"chg": 0.12, "chg_strong": 0.08, "vol": 1.4, "live": 80},
 "BNBUSDT":  {"chg": 0.12, "chg_strong": 0.08, "vol": 1.4, "live": 80},
 "XRPUSDT":  {"chg": 0.15, "chg_strong": 0.10, "vol": 1.5, "live": 80},
 "LINKUSDT": {"chg": 0.15, "chg_strong": 0.10, "vol": 1.5, "live": 80},
 "SOLUSDT":  {"chg": 0.18, "chg_strong": 0.10, "vol": 1.5, "live": 80},
 "SUIUSDT":  {"chg": 0.18, "chg_strong": 0.10, "vol": 1.5, "live": 80},
 "HYPEUSDT": {"chg": 0.18, "chg_strong": 0.10, "vol": 1.5, "live": 80},
 "AVAXUSDT": {"chg": 0.18, "chg_strong": 0.10, "vol": 1.5, "live": 80},
 "DOGEUSDT": {"chg": 0.20, "chg_strong": 0.12, "vol": 1.6, "live": 80},
}

STATE = {s: {"mode": "", "avg": 0, "qty": 0, "spent": 0, "margin": 0, "last_buy": 0, "last_tp": 0, "last_tp_price": 0, "enter_by": "", "dca": 0, "tp": 0, "sl": 0, "cool": 0, "legacy": False, "peak_net": 0, "locked": False, "lock_need": 0.0, "hunter_entry": 0, "pre_qty": 0, "pre_tp": 0, "pre_sl": 0, "trail_peak_net": 0, "peak_candidate_net": 0, "peak_candidate_polls": 0} for s in COINS}
DAY_PROFIT, DAY_TRADES, CUR_DAY, LAST_MIN_LOG = 0, 0, datetime.datetime.now().day, 0
DEPLOY_BAL, PROFIT_DEPLOY = 0.0, 0.0
WINS, LOSSES = 0, 0
LAST_SCAN_LOG = 0
LAST_SYNC_LOG = 0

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

def usdt_dominance():
    global USDT_D_LAST, USDT_D_RISING
    try:
        r = requests.get("https://api.coingecko.com/api/v3/global", timeout=5).json()
        d = float(r["data"]["market_cap_percentage"].get("usdt", 0))
        if USDT_D_LAST > 0:
            USDT_D_RISING = (d - USDT_D_LAST) >= 0.15
            if USDT_D_RISING: log(f"[USDT.D GUARD] USDT.D {USDT_D_LAST:.2f}% -> {d:.2f}% RISING - fear, FUT PAUSE, Spot only")
        USDT_D_LAST = d
        return d
    except Exception:
        return USDT_D_LAST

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
    return spread / 100 + FEE_SPOT + BUFFER + 0.002

def sl_pct(btc_p): return 600.0 / btc_p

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

def hunters_ok(sig):
    hs = sig.get("hunt_score", 0) or 0
    hd = sig.get("hunt_dir", "NONE")
    if hd != "LONG": return False, hs
    return hs >= 6, hs

def is_monster(sym, sig, wc, hs, chg5):
    vol = sig.get("vol_ratio", 0) or 0
    rule = COIN_RULES.get(sym, {"chg": 0.15, "vol": 1.5})
    return wc >= 85 and hs >= 8 and vol >= rule["vol"] * 2 and (chg5 or 0) > rule["chg"] * 3

def decide_v9(sym, sig, usdt_rising):
    wc = sig.get("world_cert", sig.get("cert", 0)) or 0
    wd = sig.get("direction", "NONE")
    chg5 = sig.get("chg5", 0) or 0
    h_ok, hs = hunters_ok(sig)
    good = bool(sig.get("good_pump"))
    sess = bool(sig.get("session_long"))
    vol = sig.get("vol_ratio", 0) or 0
    live = sig.get("live_cert", 0) or 0
    need = WORLD_NEED.get(sym, 70)
    rule = COIN_RULES.get(sym, {"chg": 0.15, "chg_strong": 0.10, "vol": 1.5, "live": 80})
    chg_need = rule["chg_strong"] if hs >= 8 else rule["chg"]
    per_coin_pass = wc >= need and wd == "LONG" and h_ok and good and sess
    if not per_coin_pass and wd == "LONG" and good and sess and h_ok:
        if wc >= need - 5 and hs >= 7 and vol >= rule["vol"] + 0.5:
            per_coin_pass = True
    if not per_coin_pass and good and sess and h_ok:
        if live >= rule["live"] and hs >= 6 and vol >= rule["vol"] and chg5 > chg_need and wc >= 40:
            per_coin_pass = True
    if usdt_rising and per_coin_pass:
        return "WAIT_USDT", wc, wd, hs, chg5, False, False
    if per_coin_pass:
        monster = is_monster(sym, sig, wc, hs, chg5)
        return "FUT_CAND", wc, wd, hs, chg5, True, monster
    if chg5 < -1.5:
        return "SPOT_DIP", wc, wd, hs, chg5, False, False
    return "WAIT", wc, wd, hs, chg5, False, False

def weak_tp_v9_need(spent, spread):
    fee_cost = spent * (FEE_FUT + FUNDING)
    spread_cost = spent * (spread or 0.05) / 100.0
    return fee_cost + spread_cost + 0.30

def weak_signals_count(sym, sig, st, wc, hs, chg5, net):
    cnt = 0; flags = {}
    flags["world_weak"] = wc < 60
    flags["hunter_drop"] = hs <= max(0, st.get("hunter_entry", hs) - 2)
    vol = sig.get("vol_ratio", 99) or 99
    flags["chg_vol_dump"] = (chg5 or 0) < 0 and vol < 1.2
    flags["peak_drop_newlow"] = st.get("peak_net", 0) > 0 and net <= st["peak_net"] * 0.70 and not bool(sig.get("no_new_low", True))
    for v in flags.values():
        if v: cnt += 1
    return cnt, flags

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
            log(f"[SYNC-LIVE] {s} Spot live 0 but STATE say hold - clear stale"); STATE[s].update({"mode": "", "qty": 0, "avg": 0, "spent": 0, "legacy": False, "peak_net": 0, "locked": False, "trail_peak_net": 0, "peak_candidate_net": 0, "peak_candidate_polls": 0})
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
                log(f"[SYNC-LIVE] {s} FUT live 0 but STATE say hold - clear stale"); STATE[s].update({"mode": "", "qty": 0, "avg": 0, "spent": 0, "margin": 0, "legacy": False, "peak_net": 0, "locked": False, "trail_peak_net": 0, "peak_candidate_net": 0, "peak_candidate_polls": 0})
    except Exception as e: log(f"[SYNC-FUT FAIL] {e}")

def reset(sym):
    log(f"[RESET] {sym} Legacy closed, now on V9.4 SPEED PER-COIN + TRAILING LOCK")
    STATE[sym] = {"mode": "", "avg": 0, "qty": 0, "spent": 0, "margin": 0, "last_buy": 0, "last_tp": 0, "last_tp_price": 0, "enter_by": "", "dca": 0, "tp": 0, "sl": 0, "cool": time.time() + COOL_TP, "legacy": False, "peak_net": 0, "locked": False, "lock_need": 0.0, "hunter_entry": 0, "pre_qty": 0, "pre_tp": 0, "pre_sl": 0, "trail_peak_net": 0, "peak_candidate_net": 0, "peak_candidate_polls": 0}
    PUMP_WATCH[sym] = 0; WEAK_WATCH[sym] = 0

def clear(sym, is_legacy, was_sl=False):
    if is_legacy: reset(sym)
    else:
        cool = COOL_SL if was_sl else COOL_TP
        STATE[sym].update({"mode": "", "avg": 0, "qty": 0, "spent": 0, "margin": 0, "last_tp": time.time(), "last_tp_price": STATE[sym]["avg"], "cool": time.time() + cool, "enter_by": "", "dca": 0, "peak_net": 0, "locked": False, "lock_need": 0.0, "hunter_entry": 0, "pre_qty": 0, "pre_tp": 0, "pre_sl": 0, "trail_peak_net": 0, "peak_candidate_net": 0, "peak_candidate_polls": 0})
        PUMP_WATCH[sym] = 0; WEAK_WATCH[sym] = 0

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
log(f"START MAIN V9.4 SPEED PER-COIN + TRAILING LOCK Bal ${DEPLOY_BAL:.2f} | 11 coins FUT LONG 50x + SPOT DIP | World Macro40+Live60 OR Comp OR LIVE PUMP per-coin | Hunter>=8 confirm 2 polls, fail decay -1 | No Max FUT | USDT.D Guard | Poll {POLL}s")
sync_live(); LAST_SYNC_LOG = time.time()

while True:
    try:
        LOOP_T0 = time.time()
        if os.getenv("PAUSE_BOT") == "1": time.sleep(POLL); continue
        today = datetime.datetime.now().day
        if today != CUR_DAY: log(f"[DAILY] Profit ${DAY_PROFIT:.2f} Trades {DAY_TRADES} Wins {WINS} Losses {LOSSES} WinRate {win_rate():.1f}%"); CUR_DAY, DAY_PROFIT, DAY_TRADES = today, 0, 0
        BAL = bal(); PROFIT_DEPLOY = BAL - DEPLOY_BAL
        if time.time() - LAST_MIN_LOG > 120: LAST_MIN_LOG = time.time(); sync_mins(); usdt_dominance()
        if any(STATE[s]["mode"] != "" for s in COINS) or time.time() - LAST_SYNC_LOG > 20:
            LAST_SYNC_LOG = time.time(); sync_live()
        BTC_P = btc_price(); remaining = BAL; scored = []
        RESERVE_NOW = dyn_reserve()
        usdt_rising = USDT_D_RISING
        for sym in COINS:
            price = get_price(sym)
            if price == 0: continue
            try: _, candles = get_price_and_candles(sym); sig = get_signal(price, candles, symbol=sym)
            except Exception as e: log(f"[SIG-FAIL] {sym} {e}"); continue
            decision, wc, wd, hs, chg5, fut_pass, monster = decide_v9(sym, sig, usdt_rising)
            if decision == "WAIT" and wc >= 45 and hs >= 5 and bool(sig.get("good_pump")):
                _rule = COIN_RULES.get(sym, {})
                log(f"[NEAR-MISS] {sym} World {wc}% need {WORLD_NEED.get(sym,70)}% Macro {sig.get('macro_cert')}% Live {sig.get('live_cert')}%/{_rule.get('live')} Hunter {hs}/9 GoodPump True Session {sig.get('session_long')} Vol {sig.get('vol_ratio')}x/{_rule.get('vol')} Chg5 {round(chg5 or 0,3)}%/{_rule.get('chg_strong') if hs >= 8 else _rule.get('chg')} - skipped")
            if decision == "FUT_CAND":
                if STATE[sym]["mode"] == "":
                    PUMP_WATCH[sym] += 1
                    need = 2 if monster or hs >= 8 else 3
                    if PUMP_WATCH[sym] == 1:
                        _sp = sig.get("spread_pct") or 0.05; _tpn, _r = tp_calc(_sp, BTC_P, True); _sln = sl_pct(BTC_P)
                        _q = fut_qty_per_coin(sym, price)
                        STATE[sym].update({"pre_qty": _q, "pre_tp": price * (1 + _tpn), "pre_sl": price * (1 - _sln)})
                    log(f"[PUMP WATCH] {sym} {PUMP_WATCH[sym]}/{need} {'MONSTER' if monster else 'STRONG' if hs >= 8 else 'GOOD'} World {wc}% Macro {sig.get('macro_cert')}% Live {sig.get('live_cert')}% Hunters {hs}/9 GoodPump {sig.get('good_pump')} SessionLong {sig.get('session_long')} Vol {sig.get('vol_ratio')}x Chg5 {round(chg5 or 0,3)}% - dey confirm")
                    if PUMP_WATCH[sym] < need:
                        decision = "WAIT_PUMP"
                    else:
                        PUMP_WATCH[sym] = 0
                        decision = "FUT_LONG"
                        log(f"[PUMP CONFIRMED] {sym} {need}/{need} polls World {wc}% Hunters {hs}/9 - ENTER")
                else:
                    decision = "WAIT"
            else:
                if PUMP_WATCH[sym] > 0 and decision != "WAIT_PUMP":
                    PUMP_WATCH[sym] = max(0, PUMP_WATCH[sym] - 1)
                    if PUMP_WATCH[sym] == 0:
                        log(f"[PUMP FAKE] {sym} pump die - World {wc}% Hunters {hs}/9 GoodPump {sig.get('good_pump')} - reset 0, no enter")
                    else:
                        log(f"[PUMP DECAY] {sym} one poll fail - watch drop to {PUMP_WATCH[sym]}, World {wc}% Hunters {hs}/9 GoodPump {sig.get('good_pump')} Chg5 {round(chg5 or 0,3)}%")
            if decision == "WAIT_USDT": log(f"[USDT.D PAUSE] {sym} World {wc}% Hunters {hs}/9 but USDT.D rising - FUT pause, Spot only")
            reason = f"World {wc}% {wd} Macro {sig.get('macro_cert')}% Live {sig.get('live_cert')}% | Hunter {hs}/9 {sig.get('hunt_dir')} | GoodPump {sig.get('good_pump')} Session {sig.get('session_long')} Vol {sig.get('vol_ratio')}x | Chg5 {round(chg5 or 0,3)}% | Mom {sig.get('mom_dir')} {sig.get('mom_score')}/4 | Chg1h {sig.get('chg1h')}%"
            scored.append((wc, sym, price, decision, reason, sig, hs, chg5))
        if not scored: log(f"[WAIT] No signal Loop {time.time()-LOOP_T0:.1f}s"); time.sleep(POLL); continue
        scored.sort(key=lambda x: -x[0])
        if time.time() - LAST_SCAN_LOG > 60:
            LAST_SCAN_LOG = time.time()
            for _wc, _sym, _price, _dec, _reason, _sig, _hs, _chg5 in scored[:3]:
                _w = _sig.get('world') or {}
                log(f"[SCAN] {_sym} {_dec} World {_wc}%/{WORLD_NEED.get(_sym,70)}% Macro {_sig.get('macro_cert')}% Live {_sig.get('live_cert')}% {_sig.get('direction')} Hunter {_hs}/9 {_sig.get('hunt_dir')} GoodPump {_sig.get('good_pump')} Session {_sig.get('session_long')} Vol {_sig.get('vol_ratio')}x Chg5 {round(_chg5 or 0,3)}% Price {_price:.4f} | DXY {_w.get('DXY')} NQ {_w.get('NQ')} SPX {_w.get('SPX')} GOLD {_w.get('GOLD')} US10Y {_w.get('US10Y')} VIX {_w.get('VIX')}")
        open_count = 0
        for _, sym, price, decision, reason, sig, hs, chg5 in scored:
            st = STATE[sym]
            if st["mode"] == "" or st["qty"] <= 0 or st["avg"] <= 0: continue
            open_count += 1; spread = sig.get("spread_pct") or 0.05
            wc = sig.get("world_cert", sig.get("cert", 0)) or 0
            if st["mode"] in ("FUT", "FUT-LEGACY"):
                tp_need, rung = tp_calc(spread, BTC_P, True); sl_need = sl_pct(BTC_P); up = (price - st["avg"]) / st["avg"]
                tp_price = st["avg"] * (1 + tp_need); wicks = wicks_to_tp(price, tp_price, BTC_P)
                gross = (price - st["avg"]) * st["qty"]; fee = st["spent"] * FEE_FUT; net = gross - fee
                if net > st.get("peak_net", 0): st["peak_net"] = net
                if net > st.get("trail_peak_net", 0):
                    if st.get("peak_candidate_net", 0) > 0 and net >= st.get("peak_candidate_net", 0) * 0.98:
                        st["peak_candidate_polls"] = st.get("peak_candidate_polls", 0) + 1
                    else:
                        st["peak_candidate_net"] = net; st["peak_candidate_polls"] = 1
                    if st.get("peak_candidate_polls", 0) >= 2:
                        st["trail_peak_net"] = max(st.get("trail_peak_net", 0), min(net, st["peak_candidate_net"]))
                        st["peak_candidate_net"] = net; st["peak_candidate_polls"] = 1
                lock_need = weak_tp_v9_need(st["spent"], spread); st["lock_need"] = lock_need
                if net >= lock_need and not st.get("locked"):
                    st["locked"] = True; log(f"[PROFIT LOCK V9] {sym} Net ${net:.2f} >= Secured ${lock_need:.2f} (Fee+Spread+Funding+0.30) Peak ${st['peak_net']:.2f} TrailPeak ${st.get('trail_peak_net',0):.2f}")
                log(f"[DATA FUT] {sym} {decision} | {reason} | Up {up*100:.3f}% Net ${net:.2f} Peak ${st['peak_net']:.2f} TrailPeak ${st.get('trail_peak_net',0):.2f} Lock ${lock_need:.2f} Locked {st.get('locked')} Avg {st['avg']:.4f} Price {price:.4f} TP {tp_need*100:.2f}% (${rung:.0f}) SL -{sl_need*100:.2f}% | Wicks {wicks:.1f}")
                if up >= tp_need:
                    if fut_close(sym, st["qty"]): DAY_PROFIT += net; DAY_TRADES += 1; remaining += st["margin"] + net; log(f"[TP DONE FUT] {sym} Profit ${net:.2f} TP {tp_need*100:.2f}% Day ${DAY_PROFIT:.2f}"); log_win_loss(sym, "FUT", net, True, tp_need); clear(sym, st["legacy"], was_sl=False)
                elif up <= -sl_need:
                    if fut_close(sym, st["qty"]): DAY_PROFIT += net; DAY_TRADES += 1; log(f"[SL DONE FUT] {sym} Loss ${net:.2f} - cool 5min, no revenge"); log_win_loss(sym, "FUT", net, False, tp_need); clear(sym, st["legacy"], was_sl=True)
                elif st.get("locked"):
                    tz = trailing_lock_zone(net, st.get("trail_peak_net", 0), st["spent"], BTC_P, lock_need)
                    zone, floor_net, hard_net = tz["zone"], tz["floor_net"], tz["hard_net"]
                    wcnt, flags = weak_signals_count(sym, sig, st, wc, hs, chg5, net)
                    h_ok, _ = hunters_ok(sig)
                    still_strong = wc >= 70 and sig.get("direction") == "LONG" and h_ok and bool(sig.get("good_pump")) and (chg5 or 0) > 0
                    if zone == "BREATHE":
                        WEAK_WATCH[sym] = 0
                        log(f"[TRAIL BREATHE] {sym} Net ${net:.2f} ConfirmedPeak ${st.get('trail_peak_net',0):.2f} Floor ${floor_net:.2f} Breathe ${tz['breathe_usd']:.2f} Strong {still_strong} - hold, market fit make up")
                    elif zone == "WARNING":
                        if still_strong or wcnt < 2:
                            WEAK_WATCH[sym] = 0
                            log(f"[TRAIL WARNING-HOLD] {sym} Net ${net:.2f} below Floor ${floor_net:.2f} but Weak {wcnt}/4 Strong {still_strong} - na wick, no TP")
                        else:
                            WEAK_WATCH[sym] += 1
                            log(f"[TRAIL WARNING] {sym} {WEAK_WATCH[sym]}/2 Net ${net:.2f} Floor ${floor_net:.2f} Weak {wcnt}/4 {flags} - Weak TP dey confirm")
                            if WEAK_WATCH[sym] >= 2:
                                if fut_close(sym, st["qty"]): DAY_PROFIT += net; DAY_TRADES += 1; remaining += st["margin"] + net; log(f"[WEAK TP TRAIL] {sym} Floor break + 2 weak + 2 polls - Profit ${net:.2f}"); log_win_loss(sym, "FUT-WEAK", net, True, up); clear(sym, st["legacy"], was_sl=False)
                    else:
                        if wcnt >= 1 or net <= lock_need:
                            log(f"[TRAIL HARD] {sym} Net ${net:.2f} Hard ${hard_net:.2f} Secured ${lock_need:.2f} Weak {wcnt}/4 {flags} - protect profit now, no wait dump steal am")
                            if fut_close(sym, st["qty"]): DAY_PROFIT += net; DAY_TRADES += 1; remaining += st["margin"] + net; log(f"[WEAK TP HARD] {sym} Profit ${net:.2f}"); log_win_loss(sym, "FUT-WEAK", net, net > 0, up); clear(sym, st["legacy"], was_sl=False)
                        else:
                            WEAK_WATCH[sym] = 0
                            log(f"[TRAIL HARD-HOLD] {sym} Net ${net:.2f} Hard ${hard_net:.2f} Weak {wcnt}/4 - still no weak confirm, hold small")
                else:
                    log(f"[HOLD FUT] {sym} Avg {st['avg']:.4f} Price {price:.4f} Up {up*100:.3f}% Net ${net:.2f} TP {tp_need*100:.2f}% SL -{sl_need*100:.2f}% | Wicks {wicks:.1f}")
            else:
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
        fut_cands = [x for x in scored if x[3] == "FUT_LONG" and STATE[x[1]]["mode"] == ""]
        spot_cands = [x for x in scored if x[3] == "SPOT_DIP" and STATE[x[1]]["mode"] == ""]
        reserve_now = 0.0 if fut_cands else RESERVE_NOW
        for _, sym, price, decision, reason, sig, hs, chg5 in fut_cands:
            st = STATE[sym]
            if st["mode"] != "": continue
            if time.time() < st["cool"]: log(f"[COOL] {sym} cool till {int(st['cool']-time.time())}s left - wait, must re-confirm after"); continue
            spread = sig.get("spread_pct") or 0.05; tp_need, rung = tp_calc(spread, BTC_P, True); sl_need = sl_pct(BTC_P)
            qty = fut_qty_per_coin(sym, price)
            if qty <= 0: continue
            margin = qty * price / FUT_LEV
            if remaining < margin: log(f"[SKIP-FUT-AFFORD] {sym} need margin ${margin:.2f}, remain ${remaining:.2f}"); continue
            tp_p = price * (1 + tp_need); sl_p = price * (1 - sl_need); wicks = wicks_to_tp(price, tp_p, BTC_P)
            log(f"[PICK FUT] {sym} World {sig.get('world_cert')}% | {reason} | TP {tp_need*100:.2f}% (${rung:.0f}) SL -{sl_need*100:.2f}% | Qty {qty} Margin ${margin:.2f} Bal ${BAL:.2f} Rem ${remaining:.2f} Reserve ${RESERVE_NOW:.2f}")
            if fut_open(sym, qty, tp_p, sl_p):
                remaining -= margin; STATE[sym].update({"mode": "FUT", "avg": price, "qty": qty, "spent": qty * price, "margin": margin, "last_buy": price, "enter_by": f"WORLD+HUNTER {sig.get('world_cert')}% {hs}/9", "tp": tp_p, "sl": sl_p, "cool": 0, "peak_net": 0, "locked": False, "lock_need": 0.0, "hunter_entry": hs, "pre_qty": 0, "pre_tp": 0, "pre_sl": 0, "trail_peak_net": 0, "peak_candidate_net": 0, "peak_candidate_polls": 0})
                log(f"[ENTRY FUT] {sym} LONG World {sig.get('world_cert')}% Hunters {hs}/9 GoodPump {sig.get('good_pump')} | Entry ${price:.4f} Qty {qty} Margin ${margin:.2f} | TP ${tp_p:.4f} (+{tp_need*100:.2f}%) SL ${sl_p:.4f} (-{sl_need*100:.2f}%) | Wicks {wicks:.1f} | Rem ${remaining:.2f}")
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
        if not fut_cands and not spot_cands: log(f"[WAIT-ALL] Nothing dey pump, nothing dey dump. Open {open_count} Wins {WINS} Losses {LOSSES} WinRate {win_rate():.1f}% Reserve ${RESERVE_NOW:.2f} USDT.D Rising {USDT_D_RISING} Loop {time.time()-LOOP_T0:.1f}s")
        time.sleep(POLL)
    except Exception as e: log(f"[ERR] {e}"); traceback.print_exc(); time.sleep(POLL)
