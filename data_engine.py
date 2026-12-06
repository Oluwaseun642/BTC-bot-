# DATA ENGINE V20.8 CLEAN - BRAIN ONLY - LIVE, NO DUPLICATE, NO DEAD CODE - SPOT ONLY
# Single source of truth: 1 price, 1 orderbook, 1 kline set per coin per loop
# FIX V20.8: Killed double orderbook, double price, double world count, double chg, double klines
# FIX V20.7: Real Bybit Min (instruments + tickers + orderbook) - NO $5 hardcode, NO dry-test block
# FIX V20.6: TRUE Chg1h, FAST ENTRY, MOMENTUM STEADY, PER-COIN WORLD
import time, requests, csv, io, datetime, re
try:
    from bybit_client import bybit_get
except Exception: bybit_get = None

H = {"User-Agent": "Mozilla/5.0"}
PILE, NEWS_MEM = {}, []
CG = {"BTCUSDT":"bitcoin","ETHUSDT":"ethereum","SOLUSDT":"solana","BNBUSDT":"binancecoin","XRPUSDT":"ripple","DOGEUSDT":"dogecoin","LINKUSDT":"chainlink","AVAXUSDT":"avalanche-2","SUIUSDT":"sui","HYPEUSDT":"hyperliquid","XAUTUSDT":"tether-gold"}
KR = {"BTCUSDT":"XBTUSD","ETHUSDT":"ETHUSD","SOLUSDT":"SOLUSD","BNBUSDT":"BNBUSD","XRPUSDT":"XRPUSD","DOGEUSDT":"DOGEUSD","LINKUSDT":"LINKUSD","AVAXUSDT":"AVAXUSD","SUIUSDT":"SUIUSD"}
# Cache world/news/fear once per loop - no be 11 times for 11 coins
_WORLD_CACHE = {"t": 0, "w": None}
_NEWS_CACHE = {"t": 0, "n": None}
_FNG_CACHE = {"t": 0, "v": None}

def _get(u, t=5):
    for _ in range(2):
        try:
            r = requests.get(u, headers=H, timeout=t)
            if r.status_code == 200: return r.json()
        except Exception: pass
    return None
def _txt(u, t=5):
    for _ in range(2):
        try:
            r = requests.get(u, headers=H, timeout=t)
            if r.status_code == 200: return r.text
        except Exception: pass
    return ""
def _f(x):
    try:
        if isinstance(x, (list, tuple)):
            if not x: return None
            if isinstance(x[0], dict): return float(x[-1].get("c", 0))
            return float(x[4])
        if isinstance(x, dict): return float(x.get("c", x.get("close", x.get("price", 0))))
        return float(x)
    except Exception: return None

def price_live(s="BTCUSDT"):
    if bybit_get:
        for _ in range(3):
            try:
                p = float(bybit_get("/v5/market/tickers", {"category": "spot", "symbol": s})["result"]["list"][0]["lastPrice"])
                if p > 0: return p
            except Exception: time.sleep(0.3)
    for u in [f"https://api.bybit.com/v5/market/tickers?category=spot&symbol={s}", f"https://api.binance.com/api/v3/ticker/price?symbol={s}"]:
        d = _get(u)
        try:
            p = float(d["result"]["list"][0]["lastPrice"]) if d and "result" in d else float(d["price"]) if d and "price" in d else 0
            if p > 0: return p
        except Exception: pass
    if s in KR:
        d = _get(f"https://api.kraken.com/0/public/Ticker?pair={KR[s]}")
        try:
            p = float(list(d["result"].values())[0]["c"][0])
            if p > 0: return p
        except Exception: pass
    if s in CG:
        d = _get(f"https://api.coingecko.com/api/v3/simple/price?ids={CG[s]}&vs_currencies=usd")
        try:
            p = float(d[CG[s]]["usd"])
            if p > 0: return p
        except Exception: pass
    return None

def klines(s="BTCUSDT", tf="1", n=60):
    if bybit_get:
        try:
            r = bybit_get("/v5/market/kline", {"category": "spot", "symbol": s, "interval": tf, "limit": n})
            return [{"o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4]), "t": int(x[0]), "v": float(x[5]) if len(x) > 5 else 0} for x in reversed(r["result"]["list"])]
        except Exception: pass
    d = _get(f"https://api.binance.com/api/v3/klines?symbol={s}&interval={'1m' if tf=='1' else '15m' if tf=='15' else '1h'}&limit={n}")
    try: return [{"o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4]), "t": int(x[0]), "v": float(x[5])} for x in d]
    except Exception: return []

def _w1(y, st):
    d = _get(f"https://query1.finance.yahoo.com/v8/finance/chart/{y}")
    try:
        m = d["chart"]["result"][0]["meta"]
        return round((m["regularMarketPrice"] / m["previousClose"] - 1) * 100, 3)
    except Exception: pass
    try:
        rows = list(csv.DictReader(io.StringIO(requests.get(f"https://stooq.com/q/l/?s={st}&f=sd2t2ohlcv&h&e=csv", headers=H, timeout=5).text)))
        if rows and float(rows[0]["Open"]) > 0: return round((float(rows[0]["Close"]) / float(rows[0]["Open"]) - 1) * 100, 3)
    except Exception: pass
    return None

def world():
    # CLEAN: cache 60s - world no change every second, no need fetch 11 times
    if _WORLD_CACHE["w"] is not None and time.time() - _WORLD_CACHE["t"] < 60:
        return _WORLD_CACHE["w"]
    M = {"DXY":("DX-Y.NYB","dx.f"),"NQ":("NQ=F","nq.f"),"SPX":("ES=F","es.f"),"GOLD":("GC=F","gc.f"),"SILVER":("SI=F","si.f"),"COPPER":("HG=F","hg.f"),"JPY":("USDJPY=X","usdjpy"),"US10Y":("^TNX","10y.y"),"DOW":("YM=F","dj.f"),"VIX":("^VIX","vix"),"OIL":("CL=F","cl.f"),"NIKKEI":("^N225","nk.f"),"HS":("^HSI","hs.f"),"ASX":("^AXJO","ax.f"),"KOSPI":("^KS11","ks.f"),"SHANGHAI":("000001.SS","sh.f"),"AUDUSD":("AUDUSD=X","audusd"),"FTSE":("^FTSE","ftse.f"),"DAX":("^GDAXI","dax.f"),"CAC":("^FCHI","cac.f"),"EURUSD":("EURUSD=X","eurusd"),"GBPUSD":("GBPUSD=X","gbpusd")}
    w = {k: _w1(y, s) for k, (y, s) in M.items()}
    _WORLD_CACHE["w"] = w; _WORLD_CACHE["t"] = time.time()
    return w

def regions(w):
    def avg(ks):
        v = [w[k] for k in ks if w.get(k) is not None]
        return sum(v) / len(v) if v else None
    a, e = avg(["NIKKEI","HS","ASX","KOSPI","SHANGHAI","AUDUSD"]), avg(["FTSE","DAX","CAC","EURUSD","GBPUSD"])
    u = avg(["NQ","SPX","DOW","SILVER"])
    if w.get("VIX") is not None and u is not None: u = (u * 4 - w["VIX"]) / 4
    def dr(v): return "LONG" if v is not None and v > 0.05 else "SHORT" if v is not None and v < -0.05 else "NEUTRAL" if v is not None else "NO_DATA"
    h = datetime.datetime.now(datetime.timezone.utc).hour
    s = "ASIA" if h < 8 else "LONDON" if h < 14 else "NY" if h < 22 else "ASIA"
    wk = datetime.datetime.now(datetime.timezone.utc).weekday() >= 5
    return {"ASIA": a, "EUROPE": e, "USX": u, "ASIA_DIR": dr(a), "EUROPE_DIR": dr(e), "USX_DIR": dr(u), "SESSION": s, "WEEKEND": wk, "ACTIVE": [] if wk else ["ASIA"] if s == "ASIA" else ["EUROPE"] if s == "LONDON" else ["USX", "EUROPE"]}

def fear():
    if _FNG_CACHE["v"] is not None and time.time() - _FNG_CACHE["t"] < 300:
        return _FNG_CACHE["v"]
    d = _get("https://api.alternative.me/fng/")
    try: v = int(d["data"][0]["value"])
    except Exception: v = None
    _FNG_CACHE["v"] = v; _FNG_CACHE["t"] = time.time()
    return v

def news_live():
    if _NEWS_CACHE["n"] is not None and time.time() - _NEWS_CACHE["t"] < 120:
        return _NEWS_CACHE["n"]
    now, items = time.time(), []
    d = _get("https://cryptopanic.com/api/v1/posts/?auth_token=public&currencies=BTC&kind=news&filter=hot")
    if d and d.get("results"):
        for x in d["results"][:6]:
            try: ts = datetime.datetime.fromisoformat(x["published_at"].replace("Z", "+00:00")).timestamp()
            except Exception: ts = None
            items.append({"t": x.get("title", ""), "ts": ts})
    for url in ["https://www.coindesk.com/arc/outboundfeeds/rss/", "https://cointelegraph.com/rss"]:
        for m in re.finditer(r"<item>(.*?)</item>", _txt(url), re.DOTALL):
            t = re.search(r"<title>(.*?)</title>", m.group(1), re.DOTALL); dd = re.search(r"<pubDate>(.*?)</pubDate>", m.group(1), re.DOTALL)
            ts = None
            if dd:
                try: ts = datetime.datetime.strptime(dd.group(1).strip(), "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=datetime.timezone.utc).timestamp()
                except Exception: pass
            if t: items.append({"t": re.sub(r"<.*?>", "", t.group(1)).strip(), "ts": ts})
    seen, fresh = set(), []
    for it in items:
        k = it["t"][:80].lower()
        if k not in seen: seen.add(k); fresh.append(it)
    for it in fresh:
        if it["t"] not in [x["t"] for x in NEWS_MEM]: NEWS_MEM.append(it)
    while len(NEWS_MEM) > 20: NEWS_MEM.pop(0)
    lo = sh = exp = 0; txt = []
    for it in fresh:
        if it["ts"] is None: continue
        age = (now - it["ts"]) / 3600
        if age > 6: exp += 1; continue
        tl = it["t"].lower(); bear = any(w in tl for w in ["outflow", "hack", "hike", "crash", "lawsuit", "ban"]); bull = any(w in tl for w in ["inflow", "buy", "etf", "adoption", "cut rate", "approval"])
        wt = 5 if age < 2 else 2
        if bear and not bull: sh += wt; txt.append(f"{it['t'][:70]} SHORT")
        elif bull and not bear: lo += wt; txt.append(f"{it['t'][:70]} LONG")
    out = {"dir": "LONG" if lo > sh else "SHORT" if sh > lo else "NEUTRAL", "txt": " | ".join(txt[:3]), "n": len(fresh), "expired": exp, "memory_n": len(NEWS_MEM)}
    _NEWS_CACHE["n"] = out; _NEWS_CACHE["t"] = time.time()
    return out

def liq_map(price, symbol="BTCUSDT", O=None, C=None, fund=None):
    # CLEAN: single proxy logic, no duplicate if/elif for same condition
    O = O or {}; C = C or {}
    lo = sh = 0; srcs = []
    d = _get("https://fapi.binance.com/fapi/v1/allForceOrders?symbol=BTCUSDT&limit=100", t=5)
    if d:
        try:
            lo += sum(float(x["origQty"]) for x in d if x["side"] == "SELL"); sh += sum(float(x["origQty"]) for x in d if x["side"] == "BUY"); srcs.append("binance")
        except Exception: pass
    tot = (lo + sh) * (price or 0)
    if tot > 100000 and srcs:
        return {"total": tot, "dom": "HUNT_LONGS_FIRST" if lo > sh else "HUNT_SHORTS_FIRST", "src": "+".join(srcs), "long": lo * (price or 0), "short": sh * (price or 0)}
    # Proxy - one check, no duplicate
    if O.get("bias") == "ASK_WALL_STRONG" and C.get("ag") == "SELL": return {"total": 0, "dom": "HUNT_LONGS_FIRST", "src": "proxy-ob-cvd", "long": 0, "short": 0}
    if O.get("bias") == "BID_WALL_STRONG" and C.get("ag") == "BUY": return {"total": 0, "dom": "HUNT_SHORTS_FIRST", "src": "proxy-ob-cvd", "long": 0, "short": 0}
    if fund is not None and fund > 0.02 and C.get("ag") == "SELL": return {"total": 0, "dom": "HUNT_LONGS_FIRST", "src": "proxy-funding", "long": 0, "short": 0}
    if fund is not None and fund < -0.01 and C.get("ag") == "BUY": return {"total": 0, "dom": "HUNT_SHORTS_FIRST", "src": "proxy-funding", "long": 0, "short": 0}
    return {"total": 0, "dom": "NONE", "src": "none", "long": 0, "short": 0}

def rsi(cs, per=14):
    if len(cs) < per + 1: return None
    g = l = 0
    for i in range(-per, 0):
        d = cs[i]["c"] - cs[i-1]["c"]; g += max(d, 0); l += max(-d, 0)
    return 100 if l == 0 else round(100 - 100 / (1 + g / l), 1)

def asia(k15):
    a = [x for x in k15 if 0 <= datetime.datetime.fromtimestamp(x["t"] / 1000, tz=datetime.timezone.utc).hour < 8]
    if len(a) < 4: a = k15[-32:] if len(k15) >= 32 else k15
    if not a: return None, None
    return min(x["l"] for x in a), max(x["h"] for x in a)

def ob(s):
    # SINGLE orderbook call - returns bias + spread + mid + raw levels for min calc reuse
    if not bybit_get: return {"bias": "NO_DATA", "bp": None, "spread_pct": None, "mid": None, "bid": None, "ask": None}
    try:
        r = bybit_get("/v5/market/orderbook", {"category": "spot", "symbol": s, "limit": 50})
        b = sum(float(x[1]) for x in r["result"]["b"]); a = sum(float(x[1]) for x in r["result"]["a"])
        bb = float(r["result"]["b"][0][0]); aa = float(r["result"]["a"][0][0]); mid = (bb + aa) / 2
        sp = round((aa - bb) / mid * 100, 4) if mid else None
        return {"bias": "BID_WALL_STRONG" if b > a * 1.2 else "ASK_WALL_STRONG" if a > b * 1.2 else "NEUTRAL", "bp": round(b / (b + a) * 100, 1) if b + a else None, "spread_pct": sp, "mid": mid, "bid": bb, "ask": aa}
    except Exception: return {"bias": "NO_DATA", "bp": None, "spread_pct": None, "mid": None, "bid": None, "ask": None}

# ========== V20.7/20.8 - REAL MIN + NORMAL QTY + TP - REUSES ob() RESULT, NO SECOND ORDERBOOK CALL ==========
def fetch_real_min_bybit(symbol, ob_result=None):
    # ob_result = already fetched ob() - NO second orderbook call. If None, fetch once.
    if not bybit_get: return None, None, None, None, None, None
    try:
        r1 = bybit_get("/v5/market/instruments-info", {"category": "spot", "symbol": symbol})
        it = r1["result"]["list"][0]; lot = it["lotSizeFilter"]
        min_amt = float(lot["minOrderAmt"]); min_qty = float(lot.get("minOrderQty", 0))
        base_prec = float(lot["basePrecision"]); tick = float(it["priceFilter"]["tickSize"])
        O = ob_result or ob(symbol)
        p_now = O.get("mid") if O.get("mid") else price_live(symbol)
        spread_pct = O.get("spread_pct") or 0.0
        real_min = max(min_amt, min_qty * p_now if p_now and p_now > 0 else min_amt)
        return real_min, base_prec, tick, min_qty, p_now, spread_pct
    except Exception:
        return None, None, None, None, None, None

def calc_normal_qty(real_min, balance):
    if real_min is None: return None
    if balance < 20: buffer = 0.20
    elif balance < 50: buffer = 1.00
    elif balance < 100: buffer = 2.00
    elif balance < 200: buffer = 5.00
    else: buffer = 10.00
    return real_min + buffer

def calc_tp_with_spread(base_tp_pct, spread_pct, fee_pct=0.10):
    try: sp = float(spread_pct) if spread_pct is not None else 0.0
    except Exception: sp = 0.0
    return base_tp_pct + sp + fee_pct + 0.05

def cvd_from_k1(k1):
    # CLEAN: reuse k1, no second klines() call
    if not k1 or len(k1) < 5: return {"ag": "NO_DATA", "pct": None}
    k = k1[-20:]
    p = round(sum(1 for x in k if x["c"] > x["o"]) / len(k) * 100, 1)
    return {"ag": "BUY" if p > 60 else "SELL" if p < 40 else "NEUTRAL", "pct": p}

def funding(s):
    if not bybit_get: return None
    try: return float(bybit_get("/v5/market/tickers", {"category": "linear", "symbol": s})["result"]["list"][0].get("fundingRate", 0) or 0)
    except Exception: return None

def vol_spike(k1):
    if len(k1) < 20: return False, 0
    try:
        avg = sum(x.get("v", 0) for x in k1[-20:-1]) / 19
        last = k1[-1].get("v", 0)
        ratio = round(last / avg, 2) if avg > 0 else 0
        return ratio >= 2.0, ratio
    except Exception: return False, 0

def get_signal(price=0, candles=None, symbol="BTCUSDT"):
    if isinstance(price, (list, tuple)) and candles is None: candles, price = price, 0
    if isinstance(price, dict) and candles is None: candles, price = [price], 0
    price = _f(price) or price_live(symbol)
    if not price: return {"cert": 0, "world_cert": 0, "direction": "NO_DATA", "agree": 0, "price": None, "reasons": ["No live price - SKIP"], "symbol": symbol, "trade_ok": False}
    # SINGLE fetch per coin: k1 once, k15 once, ob once
    k1 = candles or klines(symbol, "1", 60)
    if k1 and isinstance(k1[0], (list, tuple)): k1 = [{"o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4]), "t": int(x[0]), "v": float(x[5]) if len(x) > 5 else 0} for x in k1]
    k15 = klines(symbol, "15", 96)
    w = world(); R = regions(w); fng = fear(); fund = funding(symbol); rv = rsi(k15); al, ah = asia(k15)
    O = ob(symbol)  # ONLY orderbook call in this signal
    C = cvd_from_k1(k1)  # reuse k1, no second klines
    L = liq_map(price, symbol, O, C, fund); N = news_live()
    # SINGLE chg calc - reuse everywhere
    chg5 = (k1[-1]["c"] - k1[-6]["c"]) / k1[-6]["c"] * 100 if len(k1) >= 6 and k1[-6]["c"] else None
    chg60 = (k1[-1]["c"] - k1[0]["c"]) / k1[0]["c"] * 100 if len(k1) >= 2 and k1[0]["c"] else None
    chg1h = chg60 if chg60 is not None else 0.0
    # SINGLE per-coin world - no double global count
    W_WEIGHTS = {
        "XAUTUSDT": {"DXY": 2.0, "NQ": 0.5, "SPX": 0.5, "GOLD": 3.0, "US10Y": 1.5, "VIX": 1.0},
        "BTCUSDT": {"DXY": 2.0, "NQ": 1.5, "SPX": 1.0, "GOLD": 1.0, "US10Y": 1.0, "VIX": 1.0},
        "ETHUSDT": {"DXY": 1.0, "NQ": 2.0, "SPX": 1.5, "GOLD": 0.5, "US10Y": 0.5, "VIX": 1.0},
    }
    wt = W_WEIGHTS.get(symbol, W_WEIGHTS["BTCUSDT"])
    # Default weights for alts = ETH weights (same) - no 11 duplicate dict entries
    if symbol not in W_WEIGHTS: wt = {"DXY": 1.0, "NQ": 1.5, "SPX": 1.0, "GOLD": 0.5, "US10Y": 0.5, "VIX": 1.0}
    pc_long = 0.0; pc_total = 0.0; rs = []
    for _key, _is_long in [("DXY", w.get("DXY") is not None and w["DXY"] < -0.05), ("NQ", w.get("NQ") is not None and w["NQ"] > 0.05), ("SPX", w.get("SPX") is not None and w["SPX"] > 0.05), ("GOLD", w.get("GOLD") is not None and w["GOLD"] > 0.05), ("US10Y", w.get("US10Y") is not None and w["US10Y"] < -0.5), ("VIX", w.get("VIX") is not None and w["VIX"] < -0.5)]:
        _wgt = wt.get(_key, 1.0); pc_total += _wgt
        if _is_long: pc_long += _wgt
    coin_long = 0.0; coin_total = 0.0
    for _cond in [C["ag"] == "BUY", O["bias"] == "BID_WALL_STRONG", chg5 is not None and chg5 > 0, chg60 is not None and chg60 > 0]:
        coin_total += 1.5
        if _cond: coin_long += 1.5
    world_cert = round((pc_long + coin_long) / (pc_total + coin_total) * 100, 1) if pc_total + coin_total > 0 else 0
    direction = "LONG" if world_cert >= 60 else "SHORT" if world_cert <= 40 else "NONE"
    cert = world_cert; agree = round(world_cert / 100 * (pc_total + coin_total), 1); tot = round(pc_total + coin_total, 1)
    rs.append(f"Per-Coin World {world_cert}% {direction}")
    # Hunter - single pass, no double count OB+CVD
    spike, spike_ratio = vol_spike(k1)
    sc = 0; hrs = []; dom = L["dom"]; hd = "SHORT" if dom == "HUNT_LONGS_FIRST" else "LONG" if dom == "HUNT_SHORTS_FIRST" else "NONE"
    if dom != "NONE":
        sc += 2; hrs.append(f"Liq {dom} +2 [{L['src']}]")
        if L["total"] > 5000000: sc += 2; hrs.append("Liq >5M +2")
        elif L["total"] > 2000000: sc += 1; hrs.append("Liq >2M +1")
    ob_cvd_both_long = O["bias"] == "BID_WALL_STRONG" and C["ag"] == "BUY"
    ob_cvd_both_short = O["bias"] == "ASK_WALL_STRONG" and C["ag"] == "SELL"
    if ob_cvd_both_long: sc += 2; hrs.append("OB Bid + CVD BUY +2"); hd = hd if hd != "NONE" else "LONG"
    elif ob_cvd_both_short: sc += 2; hrs.append("OB Ask + CVD SELL +2"); hd = hd if hd != "NONE" else "SHORT"
    else:
        if O["bias"] == "BID_WALL_STRONG": sc += 1; hrs.append("OB Bid +1"); hd = hd if hd != "NONE" else "LONG"
        if O["bias"] == "ASK_WALL_STRONG": sc += 1; hrs.append("OB Ask +1"); hd = hd if hd != "NONE" else "SHORT"
        if C["ag"] == "BUY": sc += 1; hrs.append("CVD BUY +1"); hd = hd if hd != "NONE" else "LONG"
        if C["ag"] == "SELL": sc += 1; hrs.append("CVD SELL +1"); hd = hd if hd != "NONE" else "SHORT"
    if spike and hd == direction and direction != "NONE": sc += 2; hrs.append(f"VOL SPIKE {spike_ratio}x +2")
    elif spike: sc += 1; hrs.append(f"VOL SPIKE {spike_ratio}x +1")
    if chg5 is not None and hd != "NONE":
        if hd == "LONG" and chg5 > 0.1: sc += 1; hrs.append(f"Price +{chg5:.2f}% follow hunter +1")
        if hd == "SHORT" and chg5 < -0.1: sc += 1; hrs.append(f"Price {chg5:.2f}% follow hunter +1")
    tgt = al if hd == "SHORT" else ah if hd == "LONG" else None; dp = abs(price - tgt) / price * 100 if tgt and price else 9999
    if tgt and dp <= 0.5: sc += 2; hrs.append(f"{dp:.2f}% to tgt +2")
    elif tgt and dp <= 1.5: sc += 1; hrs.append(f"{dp:.2f}% to tgt +1")
    if R["ACTIVE"]:
        ag = sum(1 for k in R["ACTIVE"] if R.get(f"{k}_DIR") == hd); ds = sum(1 for k in R["ACTIVE"] if R.get(f"{k}_DIR") not in (hd, "NEUTRAL", "NO_DATA"))
        if ag >= len(R["ACTIVE"]) and ag > 0: sc += 1; hrs.append("Session hunt +1")
        elif ds >= len(R["ACTIVE"]) and ds > 0: sc -= 1; hrs.append("Session vs hunt -1")
    sc = max(0, min(9, sc)); hlab = "CERTAIN" if sc >= 6 else "TIER2" if sc >= 4 else "MAYBE" if sc >= 3 else "NO_HUNT"
    if symbol not in PILE: PILE[symbol] = {"up": 0, "down": 0, "last": 0}
    P = PILE[symbol]; cool = 150 if spike else 300
    if sc >= 3 and dp > 0.5 and time.time() - P["last"] > cool:
        if hd == "SHORT": P["down"] = min(3, P["down"] + 1)
        elif hd == "LONG": P["up"] = min(3, P["up"] + 1)
        P["last"] = time.time()
    if sc < 2: P["up"] = 0; P["down"] = 0
    sweep = "NONE"; done = False
    if k1 and al and ah:
        last = k1[-1]
        if last["l"] < al and last["c"] > al: sweep, done = "LONG", True
        elif last["h"] > ah and last["c"] < ah: sweep, done = "SHORT", True
    if done: rs.append(f"SWEEP DONE {sweep}")
    # Macro / Gold / News - agree only, no cert boost (V20.3 rule kept)
    ms = 0
    if w.get("DXY") is not None: ms += -1 if w["DXY"] > 0.05 else 1 if w["DXY"] < -0.05 else 0
    if w.get("US10Y") is not None: ms += -0.5 if w["US10Y"] > 0.5 else 0.5 if w["US10Y"] < -0.5 else 0
    if fund is not None: ms += 1 if fund < -0.01 else -1 if fund > 0.02 else 0
    if rv is not None: ms += 1 if rv < 25 else -1 if rv > 70 else 0
    if fng is not None and fng <= 10: ms += 0.5
    mbias = "LONG" if ms >= 1.5 else "SHORT" if ms <= -1.5 else "NEUTRAL"
    gb = "NONE"
    if w.get("GOLD") is not None and chg60 is not None:
        div = w["GOLD"] - chg60; gb = "LONG" if div > 1.5 else "SHORT" if div < -1.5 else "NONE"
    trap_dir, trap_mode = "NONE", "NONE"
    if done: trap_dir, trap_mode = sweep, "SWEEP"
    elif sc >= 5 and hd in ("LONG", "SHORT"): trap_dir, trap_mode = hd, "HUNTER"
    elif cert < 75 and sc < 5:
        if P["up"] >= 3: trap_dir, trap_mode = "LONG", "PILE"
        elif P["down"] >= 3: trap_dir, trap_mode = "SHORT", "PILE"
    spread = O.get("spread_pct") if O.get("spread_pct") is not None else 0.05
    min_move = round(0.2 + spread + 0.1, 3); tp1_need = 0.5; trade_ok = tp1_need > min_move
    rs.append(f"Fee guard {'OK' if trade_ok else 'SKIP'} spread {spread}% need {min_move}% TP1 {tp1_need}%")
    low_1h = min(x["l"] for x in k1[-60:]) if len(k1) >= 60 else min(x["l"] for x in k1) if k1 else price
    no_new_low = True
    if len(k1) >= 4:
        if min(x["l"] for x in k1[-3:]) < min(x["l"] for x in k1[-4:-3]) - 0.0001: no_new_low = False
    is_big = symbol in ("BTCUSDT", "ETHUSDT", "XAUTUSDT")
    mom_thresh_spike = 1.5 if is_big else 2.0; mom_thresh_big = 2.5 if is_big else 3.5; mom_thresh_light = 1.0 if is_big else 1.5
    mom_score = 0; mom_dir = "NONE"
    if chg1h > mom_thresh_spike and spike: mom_score = 3; mom_dir = "LONG"
    elif chg1h > mom_thresh_spike and chg5 is not None and chg5 > 0: mom_score = 3; mom_dir = "LONG"
    elif chg1h > mom_thresh_big: mom_score = 3; mom_dir = "LONG"
    elif chg1h > mom_thresh_light and spike: mom_score = 2; mom_dir = "LONG"
    elif chg1h < -mom_thresh_spike and spike: mom_score = 3; mom_dir = "SHORT"
    elif chg1h < -mom_thresh_spike and chg5 is not None and chg5 < 0: mom_score = 3; mom_dir = "SHORT"
    elif chg1h < -mom_thresh_big: mom_score = 3; mom_dir = "SHORT"
    if mom_dir == "LONG" and chg5 is not None and chg5 > 0.3: mom_score = min(4, mom_score + 1)
    fast_long = False; fast_score = 0
    if chg5 is not None and chg5 > 0.3 and sc >= 3 and hd == "LONG":
        fast_long = True; fast_score = 3
        if chg5 > 0.5 and sc >= 4: fast_score = 4
    if fast_long and C["ag"] == "BUY": fast_score = 4
    calm = abs(chg1h) <= 0.8 and not done
    sweep_low = k1[-1]["l"] if done and sweep == "LONG" else low_1h
    reclaim_pct = (price - sweep_low) / sweep_low * 100 if sweep_low and sweep_low > 0 else 0.0
    v_pump = False; v_score = 0
    if done and sweep == "LONG" and reclaim_pct >= 0.5 and spike and no_new_low: v_pump = True; v_score = 4
    elif done and sweep == "LONG" and reclaim_pct >= 0.5 and no_new_low: v_pump = True; v_score = 3
    # Real min - reuse O, no second orderbook call
    _rm, _bp, _tk, _mq, _mp, _sp = fetch_real_min_bybit(symbol, ob_result=O)
    return {"cert": cert, "world_cert": world_cert, "world_cert_global": world_cert, "direction": direction, "agree": agree, "total": tot, "wide_cert": cert >= 90, "grounded": 75 <= cert < 90,
        "hunt_score": sc, "hunt_label": hlab, "hunt_dir": hd, "hunt_target": tgt, "hunt_dist": round(abs(price - tgt), 4) if tgt else None, "hunt_dist_pct": round(dp, 3),
        "flip_allowed": hlab in ("TIER2", "CERTAIN") and cert >= 60 and hd != direction and hd != "NONE", "flip_dir": hd,
        "sweep_done": done, "sweep_dir": sweep, "trap_dir": trap_dir, "trap_mode": trap_mode, "pile_up": P["up"], "pile_down": P["down"],
        "cvd_buy_pct": C["pct"], "price": price, "asia_low": al, "asia_high": ah, "macro_bias": mbias, "fng": fng, "rsi": rv,
        "world": w, "regions": R, "news": N, "liq_src": L["src"],
        "spread_pct": spread, "min_move": min_move, "trade_ok": trade_ok, "vol_spike": spike, "vol_ratio": spike_ratio,
        "reasons": rs, "hunt_reasons": hrs, "k1_norm": k1, "symbol": symbol, "spot_only": True,
        "mom_score": mom_score, "mom_dir": mom_dir, "chg1h": round(chg1h, 3), "chg5": chg5, "chg60": chg60, "calm": calm,
        "low_1h": low_1h, "reclaim_pct": round(reclaim_pct, 3), "v_pump": v_pump, "v_score": v_score,
        "no_new_low": no_new_low, "is_big": is_big, "fast_long": fast_long, "fast_score": fast_score,
        "real_min": _rm, "real_min_base_prec": _bp, "real_min_tick": _tk, "real_min_qty": _mq, "real_min_price": _mp, "real_min_spread": _sp}

def get_price_and_candles(s="BTCUSDT"): return price_live(s), klines(s, "1", 60)
if __name__ == "__main__":
    p = price_live(); s = get_signal(p, symbol="BTCUSDT"); print(f"${p} World {s['world_cert']}% {s['direction']} Hunt {s['hunt_dir']} {s['hunt_score']}/9 Trap {s['trap_mode']} Sweep {s['sweep_done']} Spike {s['vol_spike']} Spread {s['spread_pct']}% Mom {s['mom_dir']} {s['mom_score']}/4 Fast {s['fast_long']} RealMin {s.get('real_min')}")
