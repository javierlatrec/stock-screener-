"""
radar.py — Radar de asimétricos
================================
Puntúa cada activo (acciones, cripto y materias primas) para LARGO y para CORTO,
con los motivos de cada nota. Busca las condiciones que se repiten antes de los
movimientos grandes tipo CVNA:

  LARGO                                   CORTO
  - Momentum 12m fuerte / girando          - Momentum 12m débil
  - Hundida y recuperando la media 200     - Pierde la media 200 cerca de máximos
  - Volumen comprador, OBV, CMF            - Volumen vendedor, OBV, CMF
  - Ruptura tras compresión                - Rotura de mínimos tras compresión
  - Short interest alto + precio subiendo  - Deuda alta, quema de caja, ventas cayendo
  - Fundamentales mejorando                - Más débil que el mercado

Salida:  data/radar.json  (lo pinta html_generator.py en la pestaña 🎯 Radar)
         data/radar_history.json  (señales pasadas para medir si funciona)

Uso:     python3 radar.py
"""

import json
import math
import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd

DATA_DIR      = "data"
UNIVERSE_FULL = os.path.join(DATA_DIR, "universe_full.csv")
OUT_JSON      = os.path.join("docs", "data", "radar.json")   # lo lee la web directamente
HIST_JSON     = os.path.join(DATA_DIR, "radar_history.json")

PERIOD        = "3y"
BATCH         = 80
MIN_BARS      = 260
TOP_HISTORY   = 10     # cuántas señales por lado se guardan cada día en el historial
REPEAT_DAYS   = 10     # no repetir la misma señal antes de N días
HISTORY_DAYS  = 180    # ventana del historial que se muestra

# Small caps extra (no están en el S&P 500): se eligen por liquidez cada 7 días
INCLUDE_SMALLCAPS = False   # sustituido por universe_ext.py (todas las acciones de EE.UU.)
SMALL_CSV         = os.path.join(DATA_DIR, "universe_small.csv")
SMALL_MAX         = 700
SMALL_MIN_PRICE   = 2.0
SMALL_DOLLAR_VOL  = (3e6, 300e6)   # volumen medio diario en $ (rango small/mid)
SEC_UA            = (os.environ.get("SEC_USER_AGENT") or "CB Scanner personal research cbscanner@proton.me")

# Alertas de Telegram para ideas nuevas con nota alta
ALERT_MIN   = 75
ALERTED_JSON = os.path.join(DATA_DIR, "radar_alerted.json")

# Materias primas (futuros continuos de Yahoo) → (nombre, símbolo TradingView)
COMMODITIES = {
    "GC=F": ("Oro", "COMEX:GC1!"),
    "SI=F": ("Plata", "COMEX:SI1!"),
    "HG=F": ("Cobre", "COMEX:HG1!"),
    "PL=F": ("Platino", "NYMEX:PL1!"),
    "PA=F": ("Paladio", "NYMEX:PA1!"),
    "CL=F": ("Petróleo WTI", "NYMEX:CL1!"),
    "NG=F": ("Gas natural", "NYMEX:NG1!"),
    "ZC=F": ("Maíz", "CBOT:ZC1!"),
    "ZW=F": ("Trigo", "CBOT:ZW1!"),
    "ZS=F": ("Soja", "CBOT:ZS1!"),
    "KC=F": ("Café", "ICEUS:KC1!"),
    "CC=F": ("Cacao", "ICEUS:CC1!"),
    "SB=F": ("Azúcar", "ICEUS:SB1!"),
    "CT=F": ("Algodón", "ICEUS:CT1!"),
    "LE=F": ("Ganado vivo", "CME:LE1!"),
}

SECTORS_NO_RUNWAY = {"Utilities", "Financial Services", "Financials",
                     "Real Estate", "Banks", "Insurance", "Energy"}


# ═══════════════════════════════════════════════════════════════════
# UTILIDADES
# ═══════════════════════════════════════════════════════════════════

def _f(v):
    """float seguro (None si no es número)."""
    try:
        x = float(v)
        return None if math.isnan(x) or math.isinf(x) else x
    except (TypeError, ValueError):
        return None


def _round(v, n=4):
    v = _f(v)
    return None if v is None else round(v, n)


def tv_symbol(ticker, market, group=None):
    try:
        import universe_ext
        return universe_ext.tv_symbol(ticker, market, group)
    except Exception:
        pass
    if market == "Materias primas":
        return COMMODITIES.get(ticker, ("", ticker))[1]
    if ticker.endswith("-USD"):
        return "CRYPTO:" + ticker.replace("-USD", "USD")
    return ticker


# ═══════════════════════════════════════════════════════════════════
# UNIVERSO Y DATOS
# ═══════════════════════════════════════════════════════════════════

PROFILES_CSV = os.path.join(DATA_DIR, "profiles.csv")
PROFILE_KEYS = ["float_shares", "shares_short", "days_to_cover", "short_pct_float", "short_change", "short_date",
                "inst_pct", "insider_pct", "rec_key", "rec_mean", "n_analysts", "target_mean", "target_high",
                "target_low", "rev_growth", "eps_growth", "gross_margin", "profit_margin", "debt_eq", "fcf",
                "cash", "pe", "pe_fwd", "ps", "market_cap", "industry", "country", "next_earnings", "updated", "long_name"]


SUMMARIES = {}


def load_profiles():
    if not os.path.exists(PROFILES_CSV):
        return {}
    try:
        df = pd.read_csv(PROFILES_CSV, keep_default_na=False, na_values=[""])
    except Exception:
        return {}
    out = {}
    for _, r in df.iterrows():
        d = {}
        for k in PROFILE_KEYS:
            v = r.get(k)
            if isinstance(v, float) and math.isnan(v):
                v = None
            d[k] = v
        out[r["ticker"]] = d
        sm = r.get("summary")
        if isinstance(sm, str):
            SUMMARIES[r["ticker"]] = sm
        if isinstance(r.get("website"), str):
            d["website"] = r["website"]
    return out


def load_universe():
    assets = []
    if os.path.exists(UNIVERSE_FULL):
        df = pd.read_csv(UNIVERSE_FULL, keep_default_na=False, na_values=[""])
        for _, r in df.iterrows():
            is_crypto = str(r.get("is_crypto")).lower() == "true"
            assets.append({
                "ticker": r["ticker"],
                "name": r.get("name") if isinstance(r.get("name"), str) else r["ticker"],
                "market": "Cripto" if is_crypto else "Acciones",
                "sector": r.get("sector") if isinstance(r.get("sector"), str) else "",
                "market_cap": _f(r.get("market_cap")),
                "short_pct": _f(r.get("short_pct_float")),
                "rev_growth": _f(r.get("revenue_growth")),
                "debt_eq": _f(r.get("debt_to_equity")),
                "fcf": _f(r.get("free_cashflow")),
                "runway": _f(r.get("cash_runway_years")),
                "insider_pct": _f(r.get("insider_pct")),
                "upside": _f(r.get("upside_pct")),
                "industry": r.get("industry") if isinstance(r.get("industry"), str) else "",
                "next_earnings": r.get("next_earnings_date") if isinstance(r.get("next_earnings_date"), str) else None,
                "target": _f(r.get("target_price")),
                "summary": r.get("long_summary") if isinstance(r.get("long_summary"), str) else None,
            })
    else:
        print(f"⚠️  No existe {UNIVERSE_FULL}: solo se analizarán materias primas")
    if INCLUDE_SMALLCAPS:
        try:
            known = {a["ticker"] for a in assets}
            small = build_smallcaps(known)
            for _, r in small.iterrows():
                if r["ticker"] not in known:
                    assets.append({"ticker": r["ticker"], "name": r["name"], "market": "Acciones",
                                   "sector": "Small cap", "small": True})
        except Exception as e:
            print(f"  ⚠️  Small caps no disponibles hoy: {e}")
    # Universo ampliado: todas las de EE.UU., España, Europa, top 100 cripto, ETFs y futuros
    try:
        import universe_ext
        ext = universe_ext.load()
        known = {a["ticker"] for a in assets}
        sp500 = set(known)
        for r in ext.itertuples():
            if r.ticker in known:
                for a in assets:
                    if a["ticker"] == r.ticker and not a.get("group"):
                        a["group"] = r.group
                        break
                continue
            assets.append({"ticker": r.ticker, "name": r.name if isinstance(r.name, str) else r.ticker,
                           "market": r.market, "sector": r.group if r.market != "Acciones" else "",
                           "group": r.group, "small": r.market == "Acciones" and r.ticker not in sp500})
            known.add(r.ticker)
    except Exception as e:
        print(f"  ⚠️  Universo ampliado no disponible: {e}")
    # Empresas con compras recientes de insiders (del último intel.json): que tengan ficha y plan
    try:
        with open(os.path.join(DATA_DIR, "intel.json")) as f:
            ins = (json.load(f).get("insiders") or {}).get("data") or []
        known = {a["ticker"] for a in assets}
        for x in ins:
            t = str(x.get("ticker", "")).upper()
            if t and t not in known and t.replace(".", "").isalpha():
                assets.append({"ticker": t.replace(".", "-"), "name": x.get("company") or t, "market": "Acciones",
                               "sector": "Insider", "small": True})
                known.add(t)
    except Exception:
        pass
    prof = load_profiles()
    for a in assets:
        p = prof.get(a["ticker"])
        if not p:
            continue
        a["profile"] = p
        # Los perfiles (semanales) completan o actualizan los fundamentales (mensuales)
        if p.get("short_pct_float") is not None:
            a["short_pct"] = _f(p["short_pct_float"])
        # La ficha semanal es más reciente que universe_full: manda ella
        for k_a, k_p in (("rev_growth", "rev_growth"), ("debt_eq", "debt_eq"), ("fcf", "fcf"),
                         ("market_cap", "market_cap"), ("insider_pct", "insider_pct"), ("target", "target_mean")):
            if _f(p.get(k_p)) is not None:
                a[k_a] = _f(p[k_p])
        if a.get("runway") is None and _f(p.get("fcf")) is not None and _f(p["fcf"]) < 0 and _f(p.get("cash")):
            a["runway"] = _f(p["cash"]) / abs(_f(p["fcf"]))
        if isinstance(p.get("next_earnings"), str) and p["next_earnings"] > (a.get("next_earnings") or ""):
            a["next_earnings"] = p["next_earnings"]
        if p.get("industry") and not a.get("industry"):
            a["industry"] = p["industry"]
        if p.get("long_name") and (not a.get("name") or a["name"] == a["ticker"] or a["name"].isupper()):
            a["name"] = p["long_name"]
        if not a.get("summary") and SUMMARIES.get(a["ticker"]):
            a["summary"] = SUMMARIES[a["ticker"]]
    known = {a["ticker"] for a in assets}
    for t, (name, _) in COMMODITIES.items():
        if t not in known:
            assets.append({"ticker": t, "name": name, "market": "Materias primas", "sector": "Commodities"})
    for a in assets:
        if a["market"] == "Acciones" and not a.get("sector") and a.get("profile") and a["profile"].get("industry"):
            a["sector"] = a["profile"]["industry"]
    return assets


def build_smallcaps(known):
    """Lista de small/mid caps líquidas de NYSE/Nasdaq a partir del listado oficial de la SEC."""
    import requests
    import yfinance as yf
    if os.path.exists(SMALL_CSV):
        age = (datetime.now().timestamp() - os.path.getmtime(SMALL_CSV)) / 86400
        if age < 7:
            return pd.read_csv(SMALL_CSV, keep_default_na=False, na_values=[""])
    print("  🔎 Actualizando universo de small caps (cada 7 días)…")
    js = requests.get("https://www.sec.gov/files/company_tickers_exchange.json",
                      headers={"User-Agent": SEC_UA}, timeout=60).json()
    df = pd.DataFrame(js["data"], columns=js["fields"])
    df = df[df["exchange"].isin(["Nasdaq", "NYSE"])]
    df = df[df["ticker"].str.fullmatch(r"[A-Z]{1,5}") & ~df["ticker"].isin(known)]
    tick = df["ticker"].drop_duplicates().tolist()
    rows = []
    for i in range(0, len(tick), 200):
        batch = tick[i:i + 200]
        try:
            data = yf.download(batch, period="3mo", interval="1d", group_by="ticker",
                               auto_adjust=True, progress=False, threads=True)
        except Exception:
            continue
        for t in batch:
            try:
                sub = data[t].dropna(subset=["Close"])
                if len(sub) < 40:
                    continue
                px = float(sub["Close"].iloc[-1])
                dv = float((sub["Close"] * sub["Volume"]).iloc[-20:].mean())
                if px >= SMALL_MIN_PRICE and SMALL_DOLLAR_VOL[0] <= dv <= SMALL_DOLLAR_VOL[1]:
                    rows.append({"ticker": t, "dollar_vol": dv})
            except Exception:
                pass
    out = pd.DataFrame(rows)
    if out.empty:
        raise RuntimeError("sin small caps")
    names = df.drop_duplicates("ticker").set_index("ticker")["name"]
    out["name"] = out["ticker"].map(names).fillna(out["ticker"]).str.title()
    out = out.sort_values("dollar_vol", ascending=False).head(SMALL_MAX)
    out.to_csv(SMALL_CSV, index=False)
    print(f"  ✅ {len(out)} small caps")
    return out


def download_prices(tickers):
    import time
    import yfinance as yf
    out = {}
    tickers = list(dict.fromkeys(tickers))
    for i in range(0, len(tickers), BATCH):
        batch = tickers[i:i + BATCH]
        print(f"  ⬇️  Descargando {i + 1}-{i + len(batch)} de {len(tickers)} · {len(out)} ok")
        data = None
        for k in range(4):
            try:
                data = yf.download(batch, period=PERIOD, interval="1d", group_by="ticker",
                                   auto_adjust=True, progress=False, threads=True)
                if data is not None and not data.empty:
                    break
            except Exception as e:
                print(f"    reintento {k + 1}: {str(e)[:80]}")
            time.sleep(15 * (k + 1))   # Yahoo limita: esperar cada vez más
        if data is None or data.empty:
            continue
        for t in batch:
            try:
                sub = data[t] if isinstance(data.columns, pd.MultiIndex) else data
                sub = sub[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
                if len(sub) >= MIN_BARS:
                    out[t] = sub
            except Exception:
                pass
        time.sleep(2)
    return out


# ═══════════════════════════════════════════════════════════════════
# INDICADORES
# ═══════════════════════════════════════════════════════════════════

def _rsi(c, n=14):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up / dn.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def compute_metrics(df, bench_close=None):
    c, h, l = df["Close"], df["High"], df["Low"]
    v = df["Volume"].fillna(0)
    n = len(c)
    last = float(c.iloc[-1])

    sma50 = c.rolling(50).mean()
    sma200 = c.rolling(200).mean()
    s200 = float(sma200.iloc[-1])
    slope200 = float(sma200.iloc[-1] / sma200.iloc[-21] - 1)

    above200 = c > sma200
    cross_up = (above200 & ~above200.shift(1, fill_value=False)).iloc[-30:].any()
    cross_dn = (~above200 & above200.shift(1, fill_value=False)).iloc[-30:].any()

    mom12 = float(c.iloc[-22] / c.iloc[-253] - 1) if n > 253 else None
    mom6 = float(last / c.iloc[-127] - 1)
    mom3 = float(last / c.iloc[-64] - 1)

    high_all = float(c.max())
    low52, high52 = float(l.iloc[-252:].min()), float(h.iloc[-252:].max())

    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = float(tr.rolling(20).mean().iloc[-1])

    diff = c.diff()
    up_v = v.where(diff > 0, 0).iloc[-50:].sum()
    dn_v = v.where(diff < 0, 0).iloc[-50:].sum()
    has_vol = v.iloc[-50:].sum() > 0
    udr = float(up_v / dn_v) if has_vol and dn_v > 0 else None

    obv = (np.sign(diff).fillna(0) * v).cumsum()
    obv_high = bool(has_vol and obv.iloc[-1] >= obv.iloc[-50:].max())
    obv_low = bool(has_vol and obv.iloc[-1] <= obv.iloc[-50:].min())

    rng = (h - l).replace(0, np.nan)
    mfv = (((c - l) - (h - c)) / rng).fillna(0) * v
    cmf = float(mfv.iloc[-20:].sum() / v.iloc[-20:].sum()) if has_vol and v.iloc[-20:].sum() > 0 else None

    sma20 = c.rolling(20).mean()
    bbw = 4 * c.rolling(20).std() / sma20
    bbw_pct = bbw.rolling(252, min_periods=120).rank(pct=True)
    compressed = bool(bbw_pct.iloc[-15:].min() <= 0.2)

    breakout50 = bool(last >= h.iloc[-51:-1].max())
    breakdown50 = bool(last <= l.iloc[-51:-1].min())

    rs6 = None
    if bench_close is not None:
        b = bench_close.reindex(c.index).ffill()
        if b.notna().iloc[-127:].all():
            rs6 = float((1 + mom6) / (b.iloc[-1] / b.iloc[-127]) - 1)

    vol20 = float(v.iloc[-21:-1].mean()) if has_vol else 0.0
    sp = c.iloc[-120:].iloc[::3]
    lo, hi = float(sp.min()), float(sp.max())
    ALPH = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    spark = "".join(ALPH[int(round((float(x) - lo) / (hi - lo) * 61)) if hi > lo else 30] for x in sp)
    p6m = float(last / sp.iloc[0] - 1)
    return {
        "spark": spark, "p6m": p6m,
        "chg1d": float(last / c.iloc[-2] - 1),
        "perf_1w": float(last / c.iloc[-6] - 1), "perf_1m": float(last / c.iloc[-22] - 1),
        "perf_3m": mom3, "perf_1y": float(last / c.iloc[-253] - 1) if n > 253 else None,
        "rel_vol": float(v.iloc[-1] / vol20) if vol20 > 0 else None,
        "new_high": bool(float(h.iloc[-1]) >= high52 * 0.999), "new_low": bool(float(l.iloc[-1]) <= low52 * 1.001),
        "price": last,
        "above200": bool(last > s200), "above50": bool(last > float(sma50.iloc[-1])),
        "dist200": last / s200 - 1, "slope200": slope200,
        "reclaim200": bool(cross_up and last > s200), "lost200": bool(cross_dn and last < s200),
        "mom12": mom12, "mom6": mom6, "mom3": mom3,
        "dd": last / high_all - 1, "from_low52": last / low52 - 1, "from_high52": last / high52 - 1,
        "atr_pct": atr / last if last else None,
        "rsi": float(_rsi(c).iloc[-1]),
        "udr": udr, "obv_high": obv_high, "obv_low": obv_low, "cmf": cmf,
        "compressed": compressed, "breakout50": breakout50, "breakdown50": breakdown50,
        "rs6": rs6,
    }


# ═══════════════════════════════════════════════════════════════════
# PUNTUACIÓN
# ═══════════════════════════════════════════════════════════════════

def score_long(m, a, rank):
    s, R, W, setup = 0.0, [], [], None
    # Tendencia (25)
    if rank is not None:
        s += 15 * rank
        if rank >= 0.8:
            R.append(f"Momentum 12m en el top {max(1, round((1 - rank) * 100))}%")
    if m["above200"] and m["slope200"] > 0:
        s += 10
        R.append("Sobre la media de 200 y subiendo")
    # Giro (20)
    if m["dd"] <= -0.6 and m["reclaim200"]:
        s += 20
        setup = "Giro tipo CVNA"
        R.append(f"Hundida {m['dd']:.0%} desde máximos y recuperando la media de 200")
    elif m["dd"] <= -0.5 and m["from_low52"] >= 0.5 and m["above200"]:
        s += 12
        setup = "Giro desde suelo"
        R.append(f"+{m['from_low52']:.0%} desde mínimos de 52s tras caer {m['dd']:.0%}")
    # Flujo (20)
    if m["udr"] is not None and m["udr"] >= 1.3:
        s += 8
        R.append(f"Volumen comprador {m['udr']:.1f}x el vendedor (50 días)")
    if m["obv_high"]:
        s += 6
        R.append("OBV en máximos de 50 días")
    if m["cmf"] is not None and m["cmf"] >= 0.1:
        s += 6
        R.append(f"CMF +{m['cmf']:.2f}: cierres en la parte alta con volumen")
    # Ruptura (10)
    if m["breakout50"] and m["compressed"]:
        s += 10
        setup = setup or "Ruptura tras compresión"
        R.append("Rompe máximos de 50 días tras compresión de volatilidad")
    elif m["breakout50"]:
        s += 5
        R.append("En máximos de 50 días")
    # Combustible (15)
    sp = a.get("short_pct")
    if sp is not None and sp >= 15 and m["above50"]:
        pts = 15 if sp >= 25 else 8
        s += pts
        setup = setup or "Squeeze"
        R.append(f"Short interest {sp:.0f}% con el precio subiendo (combustible de squeeze)")
    # Fundamentales (10)
    rg, fcf, rw = a.get("rev_growth"), a.get("fcf"), a.get("runway")
    if rg is not None and rg >= 15:
        s += 4
        R.append(f"Ventas +{rg:.0f}%")
    if fcf is not None and fcf > 0:
        s += 3
        R.append("Genera caja (FCF positivo)")
    elif fcf is not None and fcf < 0 and rw is not None and rw < 1.5 and a.get("sector") not in SECTORS_NO_RUNWAY:
        W.append(f"Quema caja: {rw:.1f} años de caja → riesgo de ampliación")
    if a.get("insider_pct") is not None and a["insider_pct"] >= 10:
        s += 3
        R.append(f"Insiders con el {a['insider_pct']:.0f}%")
    # Fuerza relativa (5)
    if m["rs6"] is not None and m["rs6"] >= 0.2:
        s += 5
        R.append(f"Bate al mercado en {m['rs6']:.0%} (6 meses)")
    # Penalizaciones
    if not m["above200"] and m["slope200"] < 0:
        s *= 0.5
        W.append("Por debajo de la media de 200 y bajando")
    if m["rsi"] >= 80:
        W.append(f"RSI {m['rsi']:.0f}: sobrecomprado, mejor esperar retroceso")
    if not setup and s >= 50:
        setup = "Tendencia + flujo"
    return min(100, round(s)), R, W, setup


def score_short(m, a, rank):
    s, R, W, setup = 0.0, [], [], None
    # Tendencia (25)
    if rank is not None:
        s += 15 * (1 - rank)
        if rank <= 0.2:
            R.append(f"Momentum 12m en el peor {max(1, round(rank * 100))}%")
    if not m["above200"] and m["slope200"] < 0:
        s += 10
        R.append("Bajo la media de 200 y cayendo")
    # Techo (10)
    if m["lost200"] and m["from_high52"] > -0.35:
        s += 10
        setup = "Rotura de techo"
        R.append("Acaba de perder la media de 200 cerca de máximos")
    # Flujo (20)
    if m["udr"] is not None and 0 < m["udr"] <= 0.77:
        s += 8
        R.append(f"Volumen vendedor {1 / m['udr']:.1f}x el comprador (50 días)")
    if m["obv_low"]:
        s += 6
        R.append("OBV en mínimos de 50 días")
    if m["cmf"] is not None and m["cmf"] <= -0.1:
        s += 6
        R.append(f"CMF {m['cmf']:.2f}: cierres en la parte baja con volumen")
    # Rotura (10)
    if m["breakdown50"] and m["compressed"]:
        s += 10
        setup = setup or "Rotura bajista tras compresión"
        R.append("Rompe mínimos de 50 días tras compresión de volatilidad")
    elif m["breakdown50"]:
        s += 5
        R.append("En mínimos de 50 días")
    # Fundamentales (20)
    de, fcf, rw, rg = a.get("debt_eq"), a.get("fcf"), a.get("runway"), a.get("rev_growth")
    if de is not None and de >= 200 and a.get("sector") not in SECTORS_NO_RUNWAY:
        s += 5
        R.append(f"Deuda/patrimonio {de:.0f}%")
    if fcf is not None and fcf < 0:
        if rw is not None and rw < 1.5 and a.get("sector") not in SECTORS_NO_RUNWAY:
            s += 8
            setup = setup or "Quema de caja"
            R.append(f"Quema caja: solo {rw:.1f} años de caja")
        else:
            s += 3
            R.append("FCF negativo")
    if rg is not None and rg <= -3:
        s += 4
        R.append(f"Ventas {rg:.0f}%")
    # Fuerza relativa (5)
    if m["rs6"] is not None and m["rs6"] <= -0.2:
        s += 5
        R.append(f"Peor que el mercado en {abs(m['rs6']):.0%} (6 meses)")
    # Peligros del corto
    sp = a.get("short_pct")
    if sp is not None and sp >= 20 and m["above50"]:
        s -= 20
        W.append(f"Short {sp:.0f}% y precio sobre la media de 50: riesgo de squeeze")
    if m["rsi"] <= 25:
        s -= 10
        W.append(f"RSI {m['rsi']:.0f}: muy sobrevendido, riesgo de rebote")
    if m["above200"] and m["slope200"] > 0:
        s *= 0.5
        W.append("Sigue sobre la media de 200 subiendo")
    if not setup and s >= 50:
        setup = "Distribución"
    return max(0, min(100, round(s))), R, W, setup


# ═══════════════════════════════════════════════════════════════════
# HISTORIAL (para medir si las señales funcionan)
# ═══════════════════════════════════════════════════════════════════

def update_history(results, prices, today):
    hist = {"entries": []}
    if os.path.exists(HIST_JSON):
        try:
            with open(HIST_JSON) as f:
                hist = json.load(f)
        except Exception:
            pass
    entries = hist.get("entries", [])

    recent = {(e["ticker"], e["side"]) for e in entries
              if (pd.Timestamp(today) - pd.Timestamp(e["date"])).days < REPEAT_DAYS}
    for side, key in (("LARGO", "long_score"), ("CORTO", "short_score")):
        top = [r for r in results if r["side"] == side]
        top = sorted(top, key=lambda r: -r[key])[:TOP_HISTORY]
        for r in top:
            if (r["ticker"], side) in recent:
                continue
            entries.append({"date": today, "ticker": r["ticker"], "market": r["market"],
                            "side": side, "score": r[key], "price": r["price"],
                            "setup": r.get("setup_long") if side == "LARGO" else r.get("setup_short")})

    # Rentabilidad actual de cada señal
    spy = prices.get("SPY")
    view = []
    for e in entries:
        days = (pd.Timestamp(today) - pd.Timestamp(e["date"])).days
        if days > HISTORY_DAYS or e["ticker"] not in prices:
            continue
        px = float(prices[e["ticker"]]["Close"].iloc[-1])
        ret = px / e["price"] - 1
        if e["side"] == "CORTO":
            ret = -ret
        spy_ret = None
        if spy is not None:
            sc = spy["Close"]
            past = sc[sc.index <= pd.Timestamp(e["date"])]
            if len(past):
                spy_ret = float(sc.iloc[-1] / past.iloc[-1] - 1)
                if e["side"] == "CORTO":
                    spy_ret = -spy_ret
        view.append({**e, "days": days, "ret": _round(ret), "spy_ret": _round(spy_ret)})

    def stats(side):
        xs = [x for x in view if x["side"] == side and x["days"] >= 5]
        if not xs:
            return None
        rets = [x["ret"] for x in xs]
        bench = [x["spy_ret"] for x in xs if x["spy_ret"] is not None]
        return {"n": len(xs), "avg": _round(np.mean(rets)), "hit": _round(np.mean([r > 0 for r in rets])),
                "avg_spy": _round(np.mean(bench)) if bench else None}

    hist["entries"] = entries
    with open(HIST_JSON, "w") as f:
        json.dump(hist, f)
    view.sort(key=lambda x: x["date"], reverse=True)
    return view, {"LARGO": stats("LARGO"), "CORTO": stats("CORTO")}


# ═══════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════

def send_alerts(results, today):
    try:
        from telegram_alert import send_telegram
    except Exception:
        return
    alerted = {}
    if os.path.exists(ALERTED_JSON):
        try:
            with open(ALERTED_JSON) as f:
                alerted = json.load(f)
        except Exception:
            pass
    new = []
    for r in results:
        for side, key, setup, reasons in (("LARGO", "long_score", "setup_long", "reasons_long"),
                                          ("CORTO", "short_score", "setup_short", "reasons_short")):
            if r["side"] != side or r[key] < ALERT_MIN:
                continue
            k = f"{r['ticker']}|{side}"
            last = alerted.get(k)
            if last and (pd.Timestamp(today) - pd.Timestamp(last)).days < 7:
                continue
            new.append((r, side, key, setup, reasons))
            alerted[k] = today
    if not new:
        return
    new.sort(key=lambda x: -x[0][x[2]])
    lines = ["🎯 <b>Radar · ideas nuevas</b>"]
    for r, side, key, setup, reasons in new[:10]:
        atr = r.get("atr_pct") or 0
        stop = r["price"] * (1 - 2.5 * atr) if side == "LARGO" else r["price"] * (1 + 2.5 * atr)
        icon = "🟢" if side == "LARGO" else "🔴"
        lines.append(f"\n{icon} <b>{r['ticker']}</b> {side} {r[key]}/100 · {r.get(setup) or ''}"
                     f"\n   Precio {r['price']:.2f} · stop {stop:.2f}"
                     f"\n   " + " · ".join((r.get(reasons) or [])[:3]))
    if send_telegram("\n".join(lines)):
        with open(ALERTED_JSON, "w") as f:
            json.dump(alerted, f)


def run(prices=None):
    assets = load_universe()
    print(f"🎯 Radar de asimétricos · {len(assets)} activos")
    if prices is None:
        prices = download_prices(["SPY", "BTC-USD", "^IBEX", "^STOXX50E"] + [a["ticker"] for a in assets])
    BENCH = {"Acciones": "SPY", "ETFs": "SPY", "Cripto": "BTC-USD", "España": "^IBEX", "Europa": "^STOXX50E"}
    bclose = {m: prices[t]["Close"] for m, t in BENCH.items() if t in prices}

    rows = []
    for a in assets:
        df = prices.get(a["ticker"])
        if df is None:
            continue
        bench = None if a["ticker"] in ("BTC-USD", "SPY") else bclose.get(a["market"])
        try:
            m = compute_metrics(df, bench)
        except Exception as e:
            print(f"  ! {a['ticker']}: {e}")
            continue
        rows.append((a, m))

    # Ranking de momentum dentro de cada mercado
    by_market = {}
    for a, m in rows:
        if m["mom12"] is not None:
            by_market.setdefault(a["market"], []).append(m["mom12"])
    def rank_of(market, x):
        xs = by_market.get(market) or []
        if x is None or len(xs) < 5:
            return None
        return float(np.mean([y <= x for y in xs]))

    results = []
    for a, m in rows:
        rk = rank_of(a["market"], m["mom12"])
        try:
            ls, lr, lw, lset = score_long(m, a, rk)
            ss, sr, sw, sset = score_short(m, a, rk)
        except Exception as e:
            print(f"  ! {a['ticker']}: {e}")
            continue
        side = "LARGO" if ls >= 50 and ls > ss else ("CORTO" if ss >= 50 and ss > ls else "NEUTRAL")
        atr = m["atr_pct"] or 0
        dte = None
        if a.get("next_earnings"):
            try:
                dte = (pd.Timestamp(a["next_earnings"]).normalize() - pd.Timestamp.now().normalize()).days
                if dte < 0:
                    dte = None
                    a["next_earnings"] = None
            except Exception:
                dte = None
        if dte is not None and dte <= 10:
            w = f"Resultados en {dte} días: riesgo de gap"
            lw.append(w)
            sw.append(w)
        results.append({
            "ticker": a["ticker"], "name": a["name"], "market": a["market"], "sector": a.get("sector", ""),
            "tv": tv_symbol(a["ticker"], a["market"], a.get("group")),
            "price": _round(m["price"], 6), "side": side,
            "long_score": ls, "short_score": ss,
            "setup_long": lset, "setup_short": sset,
            "reasons_long": lr, "reasons_short": sr, "warn_long": lw, "warn_short": sw,
            "stop_long": _round(m["price"] * (1 - 2.5 * atr), 6),
            "stop_short": _round(m["price"] * (1 + 2.5 * atr), 6),
            "stop_pct": _round(2.5 * atr),
            "mom12": _round(m["mom12"]), "mom3": _round(m["mom3"]), "dd": _round(m["dd"]),
            "dist200": _round(m["dist200"]), "rsi": _round(m["rsi"], 1), "udr": _round(m["udr"], 2),
            "cmf": _round(m["cmf"], 3), "rs6": _round(m["rs6"]), "short_pct": _round(a.get("short_pct"), 1),
            "market_cap": a.get("market_cap"),
            "atr_pct": _round(atr), "industry": a.get("industry", ""),
            "next_earnings": a.get("next_earnings"), "days_to_earnings": dte,
            "analyst_target": _round(a.get("target"), 4),
            "chg1d": _round(m["chg1d"]), "perf_1w": _round(m["perf_1w"]), "perf_1m": _round(m["perf_1m"]),
            "perf_3m": _round(m["perf_3m"]), "perf_1y": _round(m["perf_1y"]), "rel_vol": _round(m["rel_vol"], 2),
            "from_high52": _round(m["from_high52"]), "from_low52": _round(m["from_low52"]),
            "new_high": m["new_high"], "new_low": m["new_low"], "small": bool(a.get("small")), "above50": m["above50"],
            "spark": m["spark"], "p6m": _round(m["p6m"]), "group": a.get("group", ""),
            "dtc": _round((a.get("profile") or {}).get("days_to_cover"), 1),
            "float_m": _round(((a.get("profile") or {}).get("float_shares") or 0) / 1e6, 1) or None,
        })
        if side == "NEUTRAL" and max(ls, ss) < 40:
            for k in ("reasons_long", "reasons_short", "warn_long", "warn_short"):
                results[-1][k] = []
        results[-1] = {k: v for k, v in results[-1].items()
                       if not (v is None or v is False or (isinstance(v, (str, list)) and len(v) == 0))
                       and k not in ("stop_long", "stop_short", "stop_pct", "market_cap")}

    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    history, hstats = update_history(results, prices, today)
    send_alerts(results, today)

    out = {
        "scan_date": now.isoformat(),
        "scan_date_human": now.strftime("%Y-%m-%d %H:%M"),
        "total": len(results),
        "count_long": sum(r["side"] == "LARGO" for r in results),
        "count_short": sum(r["side"] == "CORTO" for r in results),
        "results": results,
        "history": history[:300],
        "history_stats": hstats,
    }
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"✅ {len(results)} activos · {out['count_long']} largos · {out['count_short']} cortos → {OUT_JSON}")
    for side, key in (("LARGO", "long_score"), ("CORTO", "short_score")):
        top = sorted([r for r in results if r["side"] == side], key=lambda r: -r[key])[:5]
        print(f"   Top {side}: " + ", ".join(f"{r['ticker']} {r[key]}" for r in top))
    return out


if __name__ == "__main__":
    run()
