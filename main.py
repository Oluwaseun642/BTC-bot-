# MAIN V7.4 CLEAN - FUT LONG 50x + SPOT DIP - main.py ONLY - Brain = data_engine V20.8
# FUT: 50x Isolated Hidden TP/SL, Qty 0.005 start +0.005 per +$8 after +$10 profit, cap 0.050, normalized by BTC price
# TP LADDER: $500->$600->$700->$800 (+$100/rung) when cost wide. Quick $500, Wide $1000. TP = Rung + Spread + Fee + Funding + Buffer
# SL FUT: $600 wick 1.26%, Warn $500 wick. GATE: World>=70% + Hunter>=4/9 MUST, FAST/V/MOM = BONUS. Session Asia/London/NY bonus.
# SPOT: Dip, DCA -0.8%/-1.6%/-2.4%, No SL. RESERVE: Dynamic $5.20 + $5.20 per +$11 profit. From $21 split Bal/2 Spot + Bal/2 Fut. SEQUENTIAL. 60s re-check. SYNC LIVE + PRUNE + RESET.
# LOGS: [WIN]/[LOSS] + WinRate, [ENTRY], [WICKS TO TP], [WEAK EXIT], [IGNORE] for non-COINS, [SYNC-LIVE]
# FIX V7.4: Weak Exit all FUT LONG. Dynamic Reserve grows. Live Sync only 11 coins, XPR ignored. Top-up Sell Min kept.
import os, time, threading, traceback, datetime, math, requests
from http.server import BaseHTTPRequestHandler, HTTPServer
from bybit_client import bybit_get, bybit_post
from data_engine import get_signal, get_price_and_candles, fetch_real_min_bybit

def log(m): print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)
COINS = ["XAUTUSDT","BTCUSDT","ETHUSDT","SUIUSDT","SOLUSDT","BNBUSDT","XRPUSDT","LINKUSDT","HYPEUSDT","AVAXUSDT","DOGEUSDT"]
COIN = {s: s.replace("USDT","") for s in COINS}
POLL, FEE_SPOT, FEE_FUT, FUNDING, BUFFER = 5, 0.002, 0.0011, 0.0001, 0.001
FUT_LEV, FUT_RESERVE_BASE, SPOT_AMT_BASE = 50, 5.20, 5.20
RULES, LAST_PRICE = {}, {}
STATE = {s: {"mode": "", "avg": 0, "qty": 0, "spent": 0, "margin": 0, "last_buy": 0, "last_tp": 0, "last_tp_price": 0, "enter_by": "", "dca": 0, "tp": 0, "sl": 0, "cool": 0, "legacy": False, "weak": 0} for s in COINS}
DAY_PROFIT, DAY_TRADES, CUR_DAY, LAST_MIN_LOG = 0, 0, datetime.datetime.now().day, 0
DEPLOY_BAL, PROFIT_DEPLOY, QTY_STEP = 0.0, 0.0, 0.005
WINS, LOSSES = 0, 0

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
        log(f"[MIN-BYBIT] {s} Buy Min=${real_min:.2f} Price ${p_now:.4f} Spread {spread:.4f}% | Sell Min Qty={sell_min_qty} Sell Min $={sell_min_amt:.2f} | {'UNLOCKED ✅' if b >= real_min else 'LOCKED 🔒'}")
    return sum(RULES[s]["min_amt"] for s in COINS if RULES[s].get("min_amt") is not None)

def round_qty(qty, prec, up=False):
    if prec >= 1: return math.ceil(qty) if up else math.floor(qty)
    dec = -int(math.floor(math.log10(prec))); m = 10 ** dec
    return math.ceil(qty * m) / m if up else math.floor(qty * m) / m

def qty_step():
    global QTY_STEP
    if PROFIT_DEPLOY < 10: QTY_STEP = 0.005
    else: QTY_STEP = min(0.005 + int((PROFIT_DEPLOY - 10) // 8) * 0.005, 0.050)
    return QTY_STEP

def fut_qty(sym, price, btc_p):
    if price <= 0 or btc_p <= 0: return 0
    q = qty_step() * (btc_p / price)
    prec = RULES.get(sym, {}).get("base_prec") or 0.001
    if prec >= 1: return math.floor(q)
    dec = -int(math.floor(math.log10(prec))); m = 10 ** dec
    return math.floor(q * m) / m

def tp_calc(spread, is_wide, btc_p, is_fut):
    fee = FEE_FUT if is_fut else FEE_SPOT
    cost = spread / 100 + fee + (FUNDING if is_fut else 0)
    base = 1000.0 if is_wide else 500.0
    rung = base + (0 if cost <= 0.003 else 100 if cost <= 0.005 else 200 if cost <= 0.007 else 300)
    return rung / btc_p + spread / 100 + fee + (FUNDING if is_fut else 0) + BUFFER, rung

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
    tag = "WIN ✅" if is_win else "LOSS ❌"
    log(f"[{tag}] {sym} {mode} Profit ${profit:+.2f} | TP {tp_pct*100:.2f}% | Wins {WINS} Losses {LOSSES} WinRate {win_rate():.1f}% | Day ${DAY_PROFIT:.2f} Trades {DAY_TRADES}")

def session():
    h = datetime.datetime.utcnow().hour
    if 13 <= h < 16: return "NY+LDN", 1
    if 7 <= h < 10: return "LONDON", 1
    if 0 <= h < 3: return "ASIA", 1
    return "OFF", 0

def decide(sig):
    wc = sig.get("world_cert", sig.get("cert", 0)); wd = sig.get("direction", "NONE")
    hs = sig.get("hunt_score", 0); hd = sig.get("hunt_dir", "NONE")
    sw_done = sig.get("sweep_done", False); sw_dir = sig.get("sweep_dir", "NONE")
    ms = sig.get("mom_score", 0); md = sig.get("mom_dir", "NONE")
    chg1h = sig.get("chg1h", 0); chg5 = sig.get("chg5", 0)
    vp = sig.get("v_pump", False); vs = sig.get("v_score", 0)
    fl = sig.get("fast_long", False); fs = sig.get("fast_score", 0)
    sess, sbonus = session()
    wneed = 68 if sbonus else 70
    fut_must = wc >= wneed and wd == "LONG" and hs >= 4 and hd == "LONG"
    fast = fl and fs >= 3; vready = vp and vs >= 3; mom = ms >= 3 and md == "LONG"; sweep = sw_done and sw_dir == "LONG"
    wide = vready or sweep or wc >= 75 or abs(chg1h) >= 2.0
    if vready: by = f"V-PUMP {vs}/4"
    elif fast: by = f"FAST {fs}/4"
    elif mom: by = f"MOMENTUM {ms}/4"
    elif sweep: by = "SWEEP"
    elif fut_must: by = f"WORLD+HUNTER {wc}% {hs}/9"
    else: by = "NONE"
    armed = 60 <= wc < wneed and hs >= 3 and hd == "LONG"
    if fut_must: return "FUT_LONG", wc, wd, by, wide, sess, armed, hs, chg5
    if (chg5 is not None and chg5 < -1.5) or sweep: return "SPOT_DIP", wc, wd, by if by != "NONE" else "SPOT-DIP", wide, sess, armed, hs, chg5
    if wd == "SHORT": return "WAIT_SHORT", wc, wd, "NONE", wide, sess, armed, hs, chg5
    return "WAIT", wc, wd, "NONE", wide, sess, armed, hs, chg5

def is_weak_long(sig, up, spread):
    wc = sig.get("world_cert", sig.get("cert", 0)); wd = sig.get("direction", "NONE")
    hs = sig.get("hunt_score", 0); hd = sig.get("hunt_dir", "NONE")
    md = sig.get("mom_dir", "NONE"); chg5 = sig.get("chg5", 0) or 0
    cost = (spread or 0.05) / 100 + FEE_FUT + FUNDING + BUFFER
    profit_covers = up > cost + 0.20 / max(1, 47500.0) + 0.001
    weak_signal = wc < 50 and wd in ("SHORT", "NONE") and hs < 2 and hd in ("SHORT", "NONE") and md in ("SHORT", "NONE") and chg5 < 0
    return weak_signal and profit_covers

def rank(by):
    u = (by or "").upper()
    if "FAST" in u: return 0
    if "V-PUMP" in u: return 1
    if "HUNTER" in u: return 2
    if "MOMENTUM" in u: return 3
    if "SWEEP" in u: return 4
    if "WORLD" in u: return 5
    return 99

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
        log(f"[TOP-UP FOR SELL] {sym} Held {qty} < Sell Min Qty {sell_min_qty} / Value ${qty*price_now:.2f} < Min ${sell_min_amt:.2f} - buying top-up ${top_up_usd:.2f} to reach sellable, then sell all. Futures untouched.")
        if not spot_buy(sym, round(top_up_usd, 2)): log(f"[TOP-UP FAILED] {sym} cannot top-up, hold for now"); return False
        time.sleep(2); qty = bal(COIN[sym]); qty = round_qty(qty, rule["base_prec"]); price_now = get_price(sym)
        log(f"[TOP-UP DONE] {sym} New held {qty} Value ${qty*price_now:.2f} - now sellable, selling all")
    r = bybit_post("/v5/order/create", {"category": "spot", "symbol": sym, "side": "Sell", "orderType": "Market", "qty": str(qty)})
    if str(r.get("retCode")) != "0":
        if "170140" in str(r): log(f"[HOLD TP SPOT - 170140] {sym} Still below sell min after top-up - hold, no spam"); return False
        log(f"[SPOT SELL FAILED] {sym} {str(r)[:200]}"); return False
    log(f"[SPOT SELL] {sym} {qty} sold ${qty*price_now:.2f}"); return True

def sync_live():
    # LIVE SYNC ONLY - focus only on 11 COINS, ignore XPR and any other coin
    for s in list(STATE.keys()):
        if s not in COINS:
            STATE.pop(s, None); log(f"[IGNORE] {s} no be for this bot - skip, focus only live at-hand for 11 coins"); continue
    for s in COINS:
        held = bal(COIN[s]); prec = RULES.get(s, {}).get("base_prec") or 0.001
        if held >= prec and STATE[s]["mode"] == "":
            p = get_price(s); STATE[s].update({"mode": "SPOT-LEGACY", "avg": p, "qty": held, "spent": held * p, "last_buy": p, "legacy": True})
            log(f"[SYNC-SPOT] {s} held {held} Avg {p:.4f} - legacy, manage till close")
        elif STATE[s]["mode"] in ("SPOT", "SPOT-LEGACY") and held < prec:
            log(f"[SYNC-LIVE] {s} Spot live 0 but STATE say hold - clear stale, no ghost hold"); STATE[s].update({"mode": "", "qty": 0, "avg": 0, "spent": 0, "legacy": False})
    try:
        r = bybit_get("/v5/position/list", {"category": "linear", "settleCoin": "USDT"})
        live_fut = {}
        for p in r.get("result", {}).get("list", []):
            sym = p.get("symbol"); size = float(p.get("size") or 0)
            if sym not in COINS:
                if size > 0: log(f"[IGNORE] {sym} FUT {size} no be for this bot - skip, focus only 11 coins")
                continue
            if size > 0: live_fut[sym] = p
            if sym in COINS and size > 0 and STATE[sym]["mode"] == "":
                e = float(p.get("avgPrice") or 0) or get_price(sym, "linear")
                STATE[sym].update({"mode": "FUT-LEGACY", "avg": e, "qty": size, "spent": size * e, "margin": size * e / FUT_LEV, "last_buy": e, "legacy": True})
                log(f"[SYNC-FUT] {sym} LONG {size} @ {e:.4f} - legacy, manage till close")
        for s in COINS:
            if STATE[s]["mode"] in ("FUT", "FUT-LEGACY") and s not in live_fut:
                log(f"[SYNC-LIVE] {s} FUT live 0 but STATE say hold - clear stale, no ghost hold"); STATE[s].update({"mode": "", "qty": 0, "avg": 0, "spent": 0, "margin": 0, "legacy": False})
    except Exception as e: log(f"[SYNC-FUT FAIL] {e}")

def reset(sym):
    log(f"[RESET] {sym} Legacy closed, now on V7 - Qty {qty_step():.3f} 50x TP $500 ladder")
    STATE[sym] = {"mode": "", "avg": 0, "qty": 0, "spent": 0, "margin": 0, "last_buy": 0, "last_tp": 0, "last_tp_price": 0, "enter_by": "", "dca": 0, "tp": 0, "sl": 0, "cool": time.time() + 60, "legacy": False, "weak": 0}

def clear(sym, is_legacy):
    if is_legacy: reset(sym)
    else: STATE[sym].update({"mode": "", "avg": 0, "qty": 0, "spent": 0, "margin": 0, "last_tp": time.time(), "last_tp_price": STATE[sym]["avg"], "cool": time.time() + 60, "enter_by": "", "dca": 0, "weak": 0})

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
log(f"START MAIN V7.4 CLEAN Bal ${DEPLOY_BAL:.2f} | 11 FUT LONG 50x + SPOT DIP | Need ${TOTAL_NEED:.2f} | Qty 0.005 +0.005 per +$8 after +$10, cap 0.050 | TP $500->$600->$700 ladder | SL $600 wick | Reserve Dynamic $5.20 +$5.20 per +$11 | Poll {POLL}s | 60s Re-check | WEAK EXIT all FUT | SYNC LIVE 11 coins only")
sync_live()

while True:
    try:
        if os.getenv("PAUSE_BOT") == "1": time.sleep(POLL); continue
        today = datetime.datetime.now().day
        if today != CUR_DAY: log(f"[DAILY] Profit ${DAY_PROFIT:.2f} Trades {DAY_TRADES} Wins {WINS} Losses {LOSSES} WinRate {win_rate():.1f}%"); CUR_DAY, DAY_PROFIT, DAY_TRADES = today, 0, 0
        BAL = bal(); PROFIT_DEPLOY = BAL - DEPLOY_BAL
        if time.time() - LAST_MIN_LOG > 120: LAST_MIN_LOG = time.time(); sync_mins()
        sync_live()
        BTC_P = btc_price(); remaining = BAL; scored = []
        RESERVE_NOW = dyn_reserve()
        for sym in COINS:
            price = get_price(sym)
            if price == 0: continue
            try: _, candles = get_price_and_candles(sym); sig = get_signal(price, candles, symbol=sym)
            except Exception as e: log(f"[SIG-FAIL] {sym} {e}"); continue
            decision, wc, wd, enter_by, wide, sess, armed, hs, chg5 = decide(sig)
            if armed: log(f"[ARMED] {sym} Hunter {hs}/9 World {wc}% Sess {sess} - ready for pump")
            if sig.get("trap_mode") == "PILE" and decision == "FUT_LONG": log(f"[PILE-ALERT] {sym} PILE {sig.get('trap_dir')} Spike {sig.get('vol_spike')} {sig.get('vol_ratio')}x - no FUT, Spot Dip only - protection, no block all coins"); decision = "SPOT_DIP" if sig.get("trade_ok") else "WAIT"
            reason = f"World {wc}% {wd} | Hunter {sig.get('hunt_score')}/9 {sig.get('hunt_dir')} Spike {sig.get('vol_spike')} Pile {sig.get('pile_up',0)}/{sig.get('pile_down',0)} | Sweep {sig.get('sweep_done')} {sig.get('sweep_dir')} | Mom {sig.get('mom_dir')} {sig.get('mom_score')}/4 Chg1h {sig.get('chg1h')}% Calm {sig.get('calm')} V {sig.get('v_pump')} {sig.get('v_score')}/4 Reclaim {sig.get('reclaim_pct')}% Fast {sig.get('fast_long')} {sig.get('fast_score')}/4 | ENTER BY {enter_by}"
            scored.append((rank(enter_by), wc, sym, price, decision, reason, sig, enter_by, wide))
        if not scored: log("[WAIT] No signal"); time.sleep(POLL); continue
        scored.sort(key=lambda x: (x[0], -x[1]))
        open_count = 0
        for _, wc, sym, price, decision, reason, sig, enter_by, wide in scored:
            st = STATE[sym]
            if st["mode"] == "" or st["qty"] <= 0 or st["avg"] <= 0: continue
            open_count += 1; spread = sig.get("spread_pct") or 0.05
            if st["mode"] in ("FUT", "FUT-LEGACY"):
                tp_need, rung = tp_calc(spread, wide, BTC_P, True); sl_need = sl_pct(BTC_P); up = (price - st["avg"]) / st["avg"]
                tp_price = st["avg"] * (1 + tp_need); wicks = wicks_to_tp(price, tp_price, BTC_P)
                if up <= -warn_pct(BTC_P): log(f"[WICK-WARN] {sym} FUT {up*100:.2f}% near $500 wick")
                log(f"[DATA FUT] {sym} {decision} BY {st.get('enter_by','')} | {reason} | Up {up*100:.3f}% Avg {st['avg']:.4f} Price {price:.4f} TP {tp_need*100:.2f}% (${rung:.0f}) SL -{sl_need*100:.2f}% ($600) | [WICKS TO TP] {wicks:.1f} wicks remain (1 wick = $100)")
                if up >= tp_need:
                    gross = (price - st["avg"]) * st["qty"]; fee = st["spent"] * FEE_FUT; net = gross - fee
                    if fut_close(sym, st["qty"]): DAY_PROFIT += net; DAY_TRADES += 1; remaining += st["margin"] + net; log(f"[TP DONE FUT] {sym} Profit ${net:.2f} BY {st.get('enter_by','')} TP {tp_need*100:.2f}% Day ${DAY_PROFIT:.2f}"); log_win_loss(sym, "FUT", net, True, tp_need); clear(sym, st["legacy"])
                elif up <= -sl_need:
                    gross = (price - st["avg"]) * st["qty"]; fee = st["spent"] * FEE_FUT; net = gross - fee
                    if fut_close(sym, st["qty"]): DAY_PROFIT += net; DAY_TRADES += 1; log(f"[SL DONE FUT] {sym} Loss ${net:.2f} - protocol follow, no revenge. Wait 60s."); log_win_loss(sym, "FUT", net, False, tp_need); clear(sym, st["legacy"])
                elif is_weak_long(sig, up, spread):
                    st["weak"] = st.get("weak", 0) + 1
                    log(f"[WEAK COUNT] {sym} Weak {st['weak']}/2 World {wc}% {sig.get('direction')} Hunter {sig.get('hunt_score')}/9 {sig.get('hunt_dir')} Mom {sig.get('mom_dir')} Chg5 {sig.get('chg5')}% Up {up*100:.3f}% - if 2 polls, TP early")
                    if st["weak"] >= 2:
                        gross = (price - st["avg"]) * st["qty"]; fee = st["spent"] * FEE_FUT; net = gross - fee
                        if fut_close(sym, st["qty"]): DAY_PROFIT += net; DAY_TRADES += 1; remaining += st["margin"] + net; log(f"[WEAK EXIT] {sym} LONG don weak - World {wc}% {sig.get('direction')} Hunter {sig.get('hunt_score')}/9 {sig.get('hunt_dir')} - TP early Profit ${net:.2f} no wait SL, check 60s for next pump"); log_win_loss(sym, "FUT-WEAK", net, True, up); clear(sym, st["legacy"])
                else:
                    st["weak"] = 0
                    log(f"[HOLD FUT] {sym} Avg {st['avg']:.4f} Price {price:.4f} Up {up*100:.3f}% TP {tp_need*100:.2f}% SL -{sl_need*100:.2f}% | Wicks to TP {wicks:.1f}")
            else:
                tp_need, rung = tp_calc(spread, wide, BTC_P, False); up = (price - st["avg"]) / st["avg"]; up_usd = (price - st["avg"]) * st["qty"]
                tp_price = st["avg"] * (1 + tp_need); wicks = wicks_to_tp(price, tp_price, BTC_P)
                log(f"[DATA SPOT] {sym} {decision} BY {st.get('enter_by','')} | {reason} | Up {up*100:.3f}% Avg {st['avg']:.4f} Price {price:.4f} TP {tp_need*100:.2f}% (${rung:.0f}) | [WICKS TO TP] {wicks:.1f} wicks remain")
                if up >= tp_need:
                    held = bal(COIN[sym]); fee = st["spent"] * FEE_SPOT; net = up_usd - fee
                    if up_usd < fee + 0.01: log(f"[HOLD TP SPOT] {sym} profit ${up_usd:.4f} < fee - hold"); continue
                    if spot_sell(sym, held): DAY_PROFIT += net; DAY_TRADES += 1; remaining += held * price; log(f"[TP DONE SPOT] {sym} Profit ${net:.2f} BY {st.get('enter_by','')} TP {tp_need*100:.2f}% Day ${DAY_PROFIT:.2f}"); log_win_loss(sym, "SPOT", net, True, tp_need); clear(sym, st["legacy"])
                elif st["last_buy"] > 0 and price <= st["last_buy"] * 0.992 and st["dca"] < 3:
                    fut_opp = any(d == "FUT_LONG" for _, _, _, _, d, _, _, _, _ in scored)
                    if fut_opp: log(f"[SKIP DCA] {sym} FUT opportunity dey - long all first"); continue
                    spot_amt_now = dyn_spot_amt(BAL, 1)
                    if remaining - spot_amt_now < RESERVE_NOW: log(f"[SKIP DCA] {sym} Rem ${remaining:.2f} go touch ${RESERVE_NOW:.2f} FUT Reserve"); continue
                    before = bal(COIN[sym])
                    if spot_buy(sym, spot_amt_now):
                        remaining -= spot_amt_now; time.sleep(2); after = bal(COIN[sym]); bought = max(0, after - before)
                        if bought > 0: st["spent"] += spot_amt_now; st["qty"] += bought; st["avg"] = st["spent"] / st["qty"]; st["last_buy"] = price; st["dca"] += 1; log(f"[DCA] {sym} ${spot_amt_now:.2f} DCA {st['dca']}/3 Avg {st['avg']:.4f} Rem ${remaining:.2f}")
                else: log(f"[HOLD SPOT] {sym} Avg {st['avg']:.4f} Price {price:.4f} Up {up*100:.3f}% TP {tp_need*100:.2f}% DCA {st['dca']}/3 | Wicks to TP {wicks:.1f}")
        fut_cands = [x for x in scored if x[4] == "FUT_LONG" and STATE[x[2]]["mode"] == ""]
        spot_cands = [x for x in scored if x[4] == "SPOT_DIP" and STATE[x[2]]["mode"] == ""]
        reserve_now = 0.0 if fut_cands else RESERVE_NOW
        fut_budget = (BAL / 2.0) if BAL >= 21 else BAL
        for _, wc, sym, price, decision, reason, sig, enter_by, wide in fut_cands:
            st = STATE[sym]
            if st["mode"] != "": continue
            if time.time() < st["cool"]:
                if not (wc >= 70 and sig.get("hunt_score", 0) >= 4 and (sig.get("chg5", 0) or 0) > 0): log(f"[RE-CHECK 60s] {sym} pump don give up - Hunter {sig.get('hunt_score')}/9 World {wc}% Chg5 {sig.get('chg5')}% - wait next pump"); continue
                log(f"[RE-CHECK 60s] {sym} pump still alive - Hunter {sig.get('hunt_score')}/9 World {wc}% Chg5 {sig.get('chg5')}% - re-enter")
            spread = sig.get("spread_pct") or 0.05; tp_need, rung = tp_calc(spread, wide, BTC_P, True); sl_need = sl_pct(BTC_P)
            qty = fut_qty(sym, price, BTC_P)
            if qty <= 0: continue
            margin = qty * price / FUT_LEV
            if remaining < margin: log(f"[SKIP-FUT-AFFORD] {sym} need margin ${margin:.2f}, remain ${remaining:.2f} - try next coin"); continue
            if BAL >= 21 and remaining < (BAL / 2.0) and margin > (BAL / 2.0): log(f"[SKIP-FUT-SPLIT] {sym} Futures half ${BAL/2:.2f} - margin too big, try next"); continue
            tp_p = price * (1 + tp_need); sl_p = price * (1 - sl_need); wicks = wicks_to_tp(price, tp_p, BTC_P)
            log(f"[PICK FUT] {sym} World {wc}% {decision} | {reason} | TP {tp_need*100:.2f}% (${rung:.0f}) SL -{sl_need*100:.2f}% | Qty {qty} Margin ${margin:.2f} Bal ${BAL:.2f} Rem ${remaining:.2f} Reserve ${RESERVE_NOW:.2f}")
            if fut_open(sym, qty, tp_p, sl_p):
                remaining -= margin; STATE[sym].update({"mode": "FUT", "avg": price, "qty": qty, "spent": qty * price, "margin": margin, "last_buy": price, "enter_by": enter_by, "tp": tp_p, "sl": sl_p, "cool": 0, "weak": 0})
                log(f"[ENTRY FUT] {sym} LONG BY {enter_by} World {wc}% | Entry ${price:.4f} Qty {qty} Margin ${margin:.2f} | Expected TP ${tp_p:.4f} (+{tp_need*100:.2f}%) SL ${sl_p:.4f} (-{sl_need*100:.2f}%) | [WICKS TO TP] {wicks:.1f} wicks remain | Rem ${remaining:.2f}")
        for _, wc, sym, price, decision, reason, sig, enter_by, wide in spot_cands:
            st = STATE[sym]
            if st["mode"] != "": continue
            if time.time() < st["cool"]:
                if not (sig.get("trade_ok") and (sig.get("chg5", 0) or 0) < 0): log(f"[RE-CHECK SPOT 60s] {sym} dump don give up - wait next dip"); continue
                log(f"[RE-CHECK SPOT 60s] {sym} dump still dey - re-enter dip")
            spread = sig.get("spread_pct") or 0.05; tp_need, rung = tp_calc(spread, wide, BTC_P, False)
            spot_amt_now = dyn_spot_amt(BAL, len(spot_cands))
            if remaining - spot_amt_now < reserve_now: log(f"[SKIP-SPOT-RESERVE] {sym} Rem ${remaining:.2f} go touch ${reserve_now:.2f} FUT Reserve"); continue
            tp_p = price * (1 + tp_need); wicks = wicks_to_tp(price, tp_p, BTC_P)
            log(f"[PICK SPOT] {sym} World {wc}% {decision} | {reason} | TP {tp_need*100:.2f}% (${rung:.0f}) | Amt ${spot_amt_now:.2f} Bal ${BAL:.2f} Rem ${remaining:.2f} Reserve ${reserve_now:.2f}")
            before = bal(COIN[sym])
            if spot_buy(sym, spot_amt_now):
                remaining -= spot_amt_now; time.sleep(2); after = bal(COIN[sym]); bought = max(0, after - before)
                if bought > 0: STATE[sym].update({"mode": "SPOT", "avg": price, "qty": bought, "spent": spot_amt_now, "last_buy": price, "enter_by": enter_by, "dca": 0, "cool": 0, "tp": tp_p}); log(f"[ENTRY SPOT] {sym} DIP BY {enter_by} | Entry ${price:.4f} Qty {bought} ${spot_amt_now:.2f} | Expected TP ${tp_p:.4f} (+{tp_need*100:.2f}%) No SL (Spot hold) | [WICKS TO TP] {wicks:.1f} wicks remain | Rem ${remaining:.2f}")
        if not fut_cands and not spot_cands: log(f"[WAIT-ALL] Nothing dey pump, nothing dey dump. Eyes open every 5s. Open {open_count} Wins {WINS} Losses {LOSSES} WinRate {win_rate():.1f}% Reserve ${RESERVE_NOW:.2f}")
        time.sleep(POLL)
    except Exception as e: log(f"[ERR] {e}"); traceback.print_exc(); time.sleep(POLL)
