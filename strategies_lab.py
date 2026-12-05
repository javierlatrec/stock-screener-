"""
strategies_lab.py — Laboratorio de estrategias (semanal / mensual / diario)
===========================================================================
Prueba 10 estrategias de compra en todos los mercados y las compara de forma justa:
  · contra la ACCIÓN MEDIA del mismo mercado en las mismas fechas (¿elige mejor que al azar?)
  · contra COMPRAR Y AGUANTAR ese mismo valor (rentabilidad anual y caída máxima)
  · año a año
Todo con velas CERRADAS (sin mirar el futuro).

 1 faber       M  dentro si cierre > media de 10 meses
 2 mom12       M  dentro si rentabilidad 12 meses > 0
 3 max52       S  compra en máximo de 52 semanas · sale si pierde el mínimo de 20 semanas
 4 weinstein   S  cruza la media de 30 semanas (que sube) con volumen ≥ 2× · sale bajo la media de 30
 5 obv_acum    S  OBV en máximos de 52 semanas con el precio aún lejos → compra al romper máximos de 26 semanas
 6 obv_div     S  divergencia alcista del OBV en el suelo + confirmación (cierre > media de 10)
 7 squeeze     S  Bollinger en su punto más estrecho de 6 meses → compra al romper la banda alta con volumen
 8 cipher_conf S  punto verde del Cipher en sobreventa + confirmación (cierre > media de 10 y > máximo de esa vela)
 8b cipher_conf_m  igual en mensual
 9 rsi_conf    S  RSI semanal < 30 y después giro confirmado (cierre > media de 10 y RSI > 50)
10 rsi2        D  índices: cierre > media de 200 y RSI(2) < 10 → compra; sale al cerrar > media de 5
 (salidas de 5-9: cierre bajo la media de 30 semanas; 8 también con divergencia bajista del Cipher)

Uso: QUICK=1 python strategies_lab.py   (rápido: muestra aleatoria ~600 valores)
     QUICK=0 python strategies_lab.py   (completo)
"""

import json
import os
import time
import zlib

import numpy as np
import pandas as pd

START = "2008-01-01"
OUT = os.path.join("data", "lab_bt.json")
TRADES = os.path.join("data", "lab_trades.csv.gz")
MARKETS = ["Acciones", "España", "Europa", "Cripto", "Materias primas"]
INDEXES = ["SPY", "QQQ", "IWM", "DIA", "^IBEX", "^STOXX50E", "^GDAXI", "^FCHI", "EWP", "EZU", "GLD", "^N225"]


def log(*a):
    print(*a, flush=True)


# ─────────────── indicadores ───────────────
def sma(x, n):
    return x.rolling(n, min_periods=n).mean()


def rsi(c, n):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def wavetrend(g):
    ap = (g["h"] + g["l"] + g["c"]) / 3
    esa = ap.ewm(span=9, adjust=False).mean()
    d = (ap - esa).abs().ewm(span=9, adjust=False).mean()
    wt1 = ((ap - esa) / (0.015 * d.replace(0, np.nan))).ewm(span=12, adjust=False).mean()
    return wt1, wt1.rolling(4).mean()


def bear_div(wt1, h):
    w, hi = wt1.values, h.values
    out = np.zeros(len(w), dtype=bool)
    p_wt = p_hi = None
    p_k = -999
    for k in range(2, len(w)):
        if np.isnan(w[k]) or np.isnan(w[k - 1]) or np.isnan(w[k - 2]):
            continue
        if w[k - 1] > w[k - 2] and w[k - 1] >= w[k]:
            if p_wt is not None and k - p_k <= 60 and hi[k - 1] > p_hi and w[k - 1] < p_wt and w[k - 1] > 0:
                out[k] = True
            p_wt, p_hi, p_k = w[k - 1], hi[k - 1], k
    return out


def recent(flag, n):
    """True si 'flag' ocurrió en las últimas n velas (incluida la actual)."""
    return pd.Series(flag).astype(float).rolling(n + 1, min_periods=1).max().fillna(0).astype(bool).values


def bars(df, rule):
    g = pd.DataFrame({"o": df["Open"].resample(rule).first(), "h": df["High"].resample(rule).max(),
                      "l": df["Low"].resample(rule).min(), "c": df["Close"].resample(rule).last(),
                      "v": df["Volume"].resample(rule).sum()}).dropna(subset=["c"])
    if len(g) and g.index[-1] > df.index[-1]:
        g = g.iloc[:-1]  # vela en curso fuera
    return g


# ─────────────── estrategias: (entrada, salida) ───────────────
def s_faber(m):
    inn = m["c"] > sma(m["c"], 10)
    return (inn & ~inn.shift(1, fill_value=False)).values, (~inn).values


def s_mom12(m):
    inn = m["c"] / m["c"].shift(12) - 1 > 0
    return (inn & ~inn.shift(1, fill_value=False)).values, (~inn).values


def s_max52(w):
    c = w["c"]
    return (c >= c.rolling(52, min_periods=52).max()).values, (c < w["l"].rolling(20).min().shift(1)).values


def s_weinstein(w):
    c, ma = w["c"], sma(w["c"], 30)
    cross = (c > ma) & (c.shift() <= ma.shift())
    ent = cross & (ma > ma.shift()) & (w["v"] >= 2 * w["v"].rolling(10).mean().shift())
    return ent.values, (c < ma).values


def obv(w):
    return (np.sign(w["c"].diff()).fillna(0) * w["v"]).cumsum()


def s_obv_acum(w):
    c, o = w["c"], obv(w)
    acum = (o >= o.rolling(52, min_periods=52).max()) & (c < 0.95 * c.rolling(52, min_periods=52).max())
    ent = pd.Series(recent(acum.values, 13), index=w.index) & (c >= c.rolling(26, min_periods=26).max())
    return ent.values, (c < sma(c, 30)).values


def s_obv_div(w):
    l, o, c = w["l"].values, obv(w).values, w["c"]
    flag = np.zeros(len(l), dtype=bool)
    p_l = p_o = None
    p_k = -999
    for k in range(2, len(l)):
        if l[k - 1] < l[k - 2] and l[k - 1] <= l[k]:
            if p_l is not None and k - p_k <= 52 and l[k - 1] < p_l and o[k - 1] > p_o:
                flag[k] = True
            p_l, p_o, p_k = l[k - 1], o[k - 1], k
    ent = recent(flag, 8) & (c > sma(c, 10)).values
    return ent, (c < sma(c, 30)).values


def s_squeeze(w):
    c, mid = w["c"], sma(w["c"], 20)
    sd = c.rolling(20).std()
    width = 4 * sd / mid
    sq = width <= 1.1 * width.rolling(26, min_periods=26).min()
    ent = recent(sq.values, 4) & ((c > mid + 2 * sd) & (w["v"] > 1.5 * w["v"].rolling(10).mean().shift())).values
    return ent, (c < sma(c, 30)).values


def s_cipher_conf(g, ma_conf=10, ma_exit=30, look=8):
    wt1, wt2 = wavetrend(g)
    dot = ((wt1 > wt2) & (wt1.shift() <= wt2.shift()) & (wt2 <= -53)).values
    c = g["c"]
    dot_hi = pd.Series(np.where(dot, g["h"], np.nan), index=g.index).ffill(limit=look)
    ent = recent(dot, look) & (c > sma(c, ma_conf)).values & (c > dot_hi).fillna(False).values
    ext = (c < sma(c, ma_exit)).values | bear_div(wt1, g["h"])
    return ent, ext


def s_cipher_conf_m(m):
    return s_cipher_conf(m, ma_conf=5, ma_exit=10, look=6)


def s_rsi_conf(w):
    c, r = w["c"], rsi(w["c"], 14)
    ent = recent((r < 30).values, 8) & ((c > sma(c, 10)) & (r > 50)).values
    return ent, (c < sma(c, 30)).values


def s_rsi2(d):
    c = d["c"]
    return ((c > sma(c, 200)) & (rsi(c, 2) < 10)).values, (c > sma(c, 5)).values


STRATS = {"faber": ("M", s_faber), "mom12": ("M", s_mom12), "max52": ("W", s_max52), "weinstein": ("W", s_weinstein),
          "obv_acum": ("W", s_obv_acum), "obv_div": ("W", s_obv_div), "squeeze": ("W", s_squeeze),
          "cipher_conf": ("W", s_cipher_conf), "cipher_conf_m": ("M", s_cipher_conf_m), "rsi_conf": ("W", s_rsi_conf)}
RULES = {"W": "W-FRI", "M": "ME"}


def run_strategy(g, ent, ext):
    """Devuelve operaciones [(i_entrada, i_salida, abierta)] y la posición vela a vela."""
    ent = np.asarray(ent, dtype=bool)
    ext = np.asarray(ext, dtype=bool)
    n = len(g)
    pos = np.zeros(n, dtype=bool)
    trades, i = [], 0
    while i < n:
        if ent[i]:
            j = i + 1
            while j < n and not ext[j]:
                j += 1
            closed = j < n
            j = min(j, n - 1)
            pos[i + 1:j + 1] = True       # expuesto desde la vela siguiente a la entrada hasta la de salida
            trades.append((i, j, not closed))
            i = j + 1
            continue
        i += 1
    return trades, pos


def equity_stats(c, pos, per_year):
    r = c.pct_change().fillna(0).values
    eq = np.cumprod(1 + np.where(pos, r, 0))
    bh = c.values / c.values[0]
    yrs = max(len(c) / per_year, 0.5)
    dd = lambda e: float((e / np.maximum.accumulate(e) - 1).min())
    return {"cagr": eq[-1] ** (1 / yrs) - 1, "bh_cagr": bh[-1] ** (1 / yrs) - 1, "dd": dd(eq), "bh_dd": dd(bh),
            "expo": float(pos.mean())}


# ─────────────── datos ───────────────
def universe():
    import universe_ext
    u = universe_ext.load()
    u = u[u["market"].isin(MARKETS)].copy()
    u["t"] = np.where(u["market"].isin(["España", "Europa"]), u["ticker"].astype(str),
                      u["ticker"].astype(str).str.replace(".", "-", regex=False))
    if os.environ.get("QUICK", "1") == "1":
        us = u[u["market"] == "Acciones"]["t"].tolist()
        keep = set(sorted(us, key=lambda t: zlib.crc32(t.encode()))[:400])   # muestra ALEATORIA (sin sesgo a grandes)
        u = u[(u["market"] != "Acciones") | u["t"].isin(keep)]
        u = pd.concat([u[u["market"] != "Cripto"], u[u["market"] == "Cripto"].head(40)])
    return dict(zip(u["t"], u["market"]))


def load_prices(tickers):
    import yfinance as yf
    res = {}
    for k0 in range(0, len(tickers), 80):
        b = tickers[k0:k0 + 80]
        data = None
        for k in range(4):
            try:
                data = yf.download(b, start=START, interval="1d", group_by="ticker", auto_adjust=True,
                                   progress=False, threads=False)
                if data is not None and not data.empty:
                    break
            except Exception as e:
                log(f"   reintento {k + 1}: {str(e)[:70]}")
            time.sleep(20 * (k + 1))
        if data is None or data.empty:
            continue
        for t in b:
            try:
                x = (data[t] if isinstance(data.columns, pd.MultiIndex) else data).dropna(subset=["Close"])
                if len(x) > 260 and x["Close"].iloc[-1] > 0:
                    res[t] = x[["Open", "High", "Low", "Close", "Volume"]].astype(float)
            except Exception:
                pass
        if (k0 // 80) % 10 == 0:
            log(f"   {k0 + len(b)}/{len(tickers)} · con datos {len(res)}")
        time.sleep(2)
    return res


def ew_index(px, mk, rule):
    """Índice de 'la acción media' de cada mercado (media de rentabilidades, recortadas)."""
    out = {}
    for m in MARKETS:
        rets = [bars(df, rule)["c"].pct_change().clip(-0.5, 1) for t, df in px.items() if mk.get(t) == m]
        if rets:
            out[m] = (1 + pd.concat(rets, axis=1).mean(axis=1).fillna(0)).cumprod()
    return out


def run():
    mk = universe()
    tick = sorted(set(mk) | set(INDEXES))
    log(f"Descargando {len(tick)} valores desde {START}…")
    px = load_prices(tick)
    log(f"Con precios: {len(px)}")
    ew = {r: ew_index(px, mk, RULES[r]) for r in RULES}
    rows, assets = [], []
    for t, df in px.items():
        m = mk.get(t)
        if m is None:
            continue
        frames = {tf: bars(df, rule) for tf, rule in RULES.items()}
        for name, (tf, fn) in STRATS.items():
            g = frames[tf]
            if len(g) < (80 if tf == "W" else 36):
                continue
            try:
                ent, ext = fn(g)
            except Exception:
                continue
            trades, pos = run_strategy(g, ent, ext)
            if not trades:
                continue
            st = equity_stats(g["c"], pos, 52 if tf == "W" else 12)
            assets.append((t, m, name, st["cagr"], st["bh_cagr"], st["dd"], st["bh_dd"], st["expo"], len(trades)))
            idx = ew[tf].get(m)
            for e, j, opened in trades:
                d0, d1 = g.index[e], g.index[j]
                r = g["c"].iloc[j] / g["c"].iloc[e] - 1
                er = idx.asof(d1) / idx.asof(d0) - 1 if idx is not None else np.nan
                rows.append((t, m, name, d0.strftime("%Y-%m-%d"), d1.strftime("%Y-%m-%d"), round(r, 4),
                             None if np.isnan(er) else round(er, 4), opened))
    # RSI(2) diario en índices
    for t in INDEXES:
        if t not in px:
            continue
        d = px[t].rename(columns={"Open": "o", "High": "h", "Low": "l", "Close": "c", "Volume": "v"})
        ent, ext = s_rsi2(d)
        trades, pos = run_strategy(d, ent, ext)
        st = equity_stats(d["c"], pos, 252)
        assets.append((t, "Índices", "rsi2", st["cagr"], st["bh_cagr"], st["dd"], st["bh_dd"], st["expo"], len(trades)))
        for e, j, opened in trades:
            rows.append((t, "Índices", "rsi2", d.index[e].strftime("%Y-%m-%d"), d.index[j].strftime("%Y-%m-%d"),
                         round(d["c"].iloc[j] / d["c"].iloc[e] - 1, 4), None, opened))
    T = pd.DataFrame(rows, columns=["ticker", "market", "strat", "entry", "exit", "ret", "ew", "open"])
    A = pd.DataFrame(assets, columns=["ticker", "market", "strat", "cagr", "bh_cagr", "dd", "bh_dd", "expo", "n"])
    T.to_csv(TRADES, index=False, compression="gzip")
    A.to_csv(TRADES.replace("trades", "assets"), index=False, compression="gzip")
    log(f"✅ {len(T)} operaciones · {len(A)} combinaciones valor-estrategia")
    summary(T, A)


def summary(T, A):
    T = T.copy()
    T["r"] = T["ret"].clip(-0.95, 10)
    T["ex"] = T["r"] - T["ew"].clip(-0.95, 10)
    T["days"] = (pd.to_datetime(T["exit"]) - pd.to_datetime(T["entry"])).dt.days.clip(lower=1)
    T["y"] = T["entry"].str[:4]
    out = []
    for (m, s), g in T.groupby(["market", "strat"]):
        a = A[(A["market"] == m) & (A["strat"] == s)]
        if len(g) < 10:
            continue
        yy = g.dropna(subset=["ex"]).groupby("y")["ex"].mean()
        out.append({"market": m, "strat": s, "n": int(len(g)), "assets": int(len(a)),
                    "mean": round(float(g["r"].mean()), 4), "median": round(float(g["r"].median()), 4),
                    "win": round(float((g["r"] > 0).mean()), 3), "days": int(g["days"].mean()),
                    "vs_media": None if g["ex"].isna().all() else round(float(g["ex"].mean()), 4),
                    "le_gana": None if g["ex"].isna().all() else round(float((g["ex"] > 0).mean()), 3),
                    "years_pos": f"{int((yy > 0).sum())}/{len(yy)}",
                    "cagr": round(float(a["cagr"].median()), 4), "bh_cagr": round(float(a["bh_cagr"].median()), 4),
                    "beats_bh": round(float((a["cagr"] > a["bh_cagr"]).mean()), 3),
                    "dd": round(float(a["dd"].median()), 3), "bh_dd": round(float(a["bh_dd"].median()), 3),
                    "expo": round(float(a["expo"].median()), 3)})
    with open(OUT, "w") as fh:
        json.dump({"generated": time.strftime("%Y-%m-%d %H:%M"), "results": out}, fh, ensure_ascii=False, indent=1)
    log(f"✅ {OUT}")
    for m in MARKETS + ["Índices"]:
        rs = sorted([r for r in out if r["market"] == m], key=lambda r: -(r["vs_media"] if r["vs_media"] is not None else r["cagr"]))
        if not rs:
            continue
        log(f"\n── {m} ──  (vs media = lo que saca cada operación a la acción media del mercado en las mismas fechas)")
        for r in rs:
            vm = "   —  " if r["vs_media"] is None else f"{r['vs_media']:+6.1%}"
            lg = " — " if r["le_gana"] is None else f"{r['le_gana']:.0%}"
            log(f"{r['strat']:14} n={r['n']:6} media={r['mean']:+6.1%} mediana={r['median']:+6.1%} gana={r['win']:.0%} "
                f"días={r['days']:4} | vs media={vm} le gana={lg} años+={r['years_pos']:5} | "
                f"anual {r['cagr']:+5.1%} vs aguantar {r['bh_cagr']:+5.1%} (mejor en {r['beats_bh']:.0%}) | "
                f"caída máx {r['dd']:.0%} vs {r['bh_dd']:.0%} | dentro {r['expo']:.0%}")


if __name__ == "__main__":
    run()
