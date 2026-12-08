"""
indicator_lab.py — Laboratorio de indicadores de TradingView: ¿cuál caza los suelos y los techos?
================================================================================================
Objetivo: pillar los "puntos amarillos" (suelos antes de subidas grandes y techos antes de caídas grandes).

Definición objetiva (para medir, nunca para decidir):
  SUELO BUENO (mensual): el mínimo de la vela está a ≤25% del mínimo de ±6 meses y en 24 meses hace ×2.
  TECHO BUENO (mensual): el máximo de la vela está a ≤15% del máximo de ±6 meses y en 12 meses cae −40%.
  (semanal igual con ±26 semanas y 104/52 semanas)

Indicadores (los más usados en TradingView), con varias configuraciones:
  Williams Vix Fix (CM), Squeeze Momentum (LazyBear), SuperTrend, UT Bot, MACD, WaveTrend (Cipher),
  RSI, ADX/DI, Bollinger+RSI, ruptura de estructura (CHoCH), ASH, Heikin Ashi, media 10, ruptura 6 velas.
Combinaciones: AVISO (pánico) en las últimas N velas + GATILLO (giro) ahora. También multitemporal:
  aviso en mensual + gatillo en semanal.
Filtros: negocio sano, ventas creciendo, sin euforia, caída previa.
Salidas: cada señal de venta, y "solo cuando ya va ×2".
Cortos: señales de techo en empresas malas con el mercado débil.

Guarda: data/ind_bt.json (resumen) · data/ind_events_m.csv.gz / ind_events_w.csv.gz (todas las señales)
Uso: QUICK=1 python indicator_lab.py (muestra) · QUICK=0 (completo) · TEST=1 (datos falsos, sin internet)
"""
import json
import os
import time

import numpy as np
import pandas as pd

import strategies_lab as L
from ash_lab import ash_lines

L.START = "2009-01-01"
OUT = os.path.join("data", "ind_bt.json")
EV_M = os.path.join("data", "ind_events_m.csv.gz")
EV_W = os.path.join("data", "ind_events_w.csv.gz")
WATCH = ["META", "NVDA", "ASTS", "GRWG", "PLTR", "ORCL", "SNDK", "NET", "CVNA", "RKLB", "HOOD", "AFRM", "APP",
         "IONQ", "HIMS", "NIO", "CRWD", "SOUN", "OPEN", "DUOL", "TSLA", "AMD", "SHOP", "UPST", "COIN", "MSTR"]


def log(*a):
    print(*a, flush=True)


# ───────────────────────── indicadores ─────────────────────────
def rma(x, n):
    return x.ewm(alpha=1 / n, adjust=False).mean()


def true_range(g):
    pc = g["c"].shift()
    return pd.concat([g["h"] - g["l"], (g["h"] - pc).abs(), (g["l"] - pc).abs()], axis=1).max(axis=1)


def atr(g, n):
    return rma(true_range(g), n)


def cross_up(a, b):
    return (a > b) & (a.shift() <= b.shift())


def cross_dn(a, b):
    return (a < b) & (a.shift() >= b.shift())


def supertrend(g, p, m):
    hl2 = ((g["h"] + g["l"]) / 2).values
    a = atr(g, p).values
    c = g["c"].values
    n = len(c)
    up, dn, tr = np.full(n, np.nan), np.full(n, np.nan), np.ones(n, dtype=int)
    for i in range(n):
        if np.isnan(a[i]):
            continue
        u, d = hl2[i] - m * a[i], hl2[i] + m * a[i]
        if i > 0 and not np.isnan(up[i - 1]):
            u = max(u, up[i - 1]) if c[i - 1] > up[i - 1] else u
            d = min(d, dn[i - 1]) if c[i - 1] < dn[i - 1] else d
            t = tr[i - 1]
            tr[i] = 1 if (t == -1 and c[i] > dn[i - 1]) else (-1 if (t == 1 and c[i] < up[i - 1]) else t)
        up[i], dn[i] = u, d
    t = pd.Series(tr, index=g.index)
    return (t == 1) & (t.shift() == -1), (t == -1) & (t.shift() == 1)


def utbot(g, key, p):
    c = g["c"].values
    nl = key * atr(g, p).values
    n = len(c)
    s = np.full(n, np.nan)
    for i in range(1, n):
        if np.isnan(nl[i]):
            continue
        prev = s[i - 1] if not np.isnan(s[i - 1]) else c[i - 1]
        if c[i] > prev and c[i - 1] > prev:
            s[i] = max(prev, c[i] - nl[i])
        elif c[i] < prev and c[i - 1] < prev:
            s[i] = min(prev, c[i] + nl[i])
        elif c[i] > prev:
            s[i] = c[i] - nl[i]
        else:
            s[i] = c[i] + nl[i]
    s = pd.Series(s, index=g.index)
    return cross_up(g["c"], s), cross_dn(g["c"], s)


def wvf(g, pd_=22, bbl=20, mult=2.0, lb=50, ph=0.85, top=False):
    c, h, l = g["c"], g["h"], g["l"]
    if top:
        lc = c.rolling(pd_, min_periods=pd_).min()
        w = (h - lc) / lc * 100
    else:
        hc = c.rolling(pd_, min_periods=pd_).max()
        w = (hc - l) / hc * 100
    mid = w.rolling(bbl, min_periods=bbl).mean()
    upper = mid + mult * w.rolling(bbl, min_periods=bbl).std(ddof=0)
    rh = w.rolling(lb, min_periods=min(lb, 12)).max() * ph
    return ((w >= upper) | (w >= rh)).fillna(False)


def linreg(y, n):
    v = y.values.astype(float)
    ok = ~np.isnan(v)
    z = np.where(ok, v, 0.0)
    sy = pd.Series(z).rolling(n).sum().values
    sxy = np.convolve(z, np.arange(n - 1, -1, -1, dtype=float))[: len(z)]
    mx, sxx = (n - 1) / 2, n * (n * n - 1) / 12
    slope = (sxy - mx * sy) / sxx
    out = sy / n + slope * (n - 1 - mx)
    bad = pd.Series(~ok).rolling(n, min_periods=1).max().values.astype(bool)
    out[bad] = np.nan
    out[: n - 1] = np.nan
    return pd.Series(out, index=y.index)


def squeeze(g, n=20, kc=1.5):
    c, h, l = g["c"], g["h"], g["l"]
    ma = c.rolling(n).mean()
    sd = c.rolling(n).std(ddof=0)
    rng = true_range(g).rolling(n).mean()
    sqz_on = (ma - 2 * sd > ma - kc * rng) & (ma + 2 * sd < ma + kc * rng)
    val = linreg(c - ((h.rolling(n).max() + l.rolling(n).min()) / 2 + ma) / 2, n)
    rising = val > val.shift()
    up_neg = (val < 0) & rising & ~rising.shift(1, fill_value=True)
    dn_pos = (val > 0) & ~rising & rising.shift(1, fill_value=False)
    release = (~sqz_on) & sqz_on.shift(1, fill_value=False) & (val > 0)
    return up_neg, cross_up(val, pd.Series(0, index=val.index)), dn_pos, release


def macd(c, f=12, s=26, sg=9):
    m = c.ewm(span=f, adjust=False).mean() - c.ewm(span=s, adjust=False).mean()
    return m, m.ewm(span=sg, adjust=False).mean()


def adx(g, n=14):
    up, dn = g["h"].diff(), -g["l"].diff()
    pdm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=g.index)
    mdm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=g.index)
    a = atr(g, n)
    pdi, mdi = 100 * rma(pdm, n) / a, 100 * rma(mdm, n) / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return pdi, mdi, rma(dx, n)


def pivots_high(h, k=2):
    """Último máximo de pivote confirmado (k velas a cada lado), conocido en la vela actual."""
    hv = h.values
    n = len(hv)
    last = np.full(n, np.nan)
    cur = np.nan
    for i in range(2 * k, n):
        j = i - k
        if hv[j] == hv[j - k:i + 1].max():
            cur = hv[j]
        last[i] = cur
    return pd.Series(last, index=h.index)


def pivots_low(l, k=2):
    lv = l.values
    n = len(lv)
    last = np.full(n, np.nan)
    cur = np.nan
    for i in range(2 * k, n):
        j = i - k
        if lv[j] == lv[j - k:i + 1].min():
            cur = lv[j]
        last[i] = cur
    return pd.Series(last, index=l.index)


def heikin(g):
    ha_c = (g["o"] + g["h"] + g["l"] + g["c"]) / 4
    ha_o = np.empty(len(g))
    hc = ha_c.values
    ha_o[0] = (g["o"].iloc[0] + g["c"].iloc[0]) / 2
    for i in range(1, len(g)):
        ha_o[i] = (ha_o[i - 1] + hc[i - 1]) / 2
    return pd.Series(hc > ha_o, index=g.index)


def konkorde(g, m=15, ln=90):
    """Konkorde (Blai5): marrón (tendencia), media, verde (minoristas, PVI) y azul (manos fuertes, NVI)."""
    c, h, l, v = g["c"], g["h"], g["l"], g["v"]
    tp = (g["o"] + h + l + c) / 4
    ch = c.pct_change().fillna(0).values
    vv = v.values
    n = len(c)
    pvi, nvi = np.ones(n) * 1000, np.ones(n) * 1000
    for i in range(1, n):
        pvi[i] = pvi[i - 1] * (1 + ch[i]) if vv[i] > vv[i - 1] else pvi[i - 1]
        nvi[i] = nvi[i - 1] * (1 + ch[i]) if vv[i] < vv[i - 1] else nvi[i - 1]

    def osc(x):
        x = pd.Series(x, index=c.index)
        xm = x.ewm(span=m, adjust=False).mean()
        rng = xm.rolling(ln, min_periods=20).max() - xm.rolling(ln, min_periods=20).min()
        return (x - xm) * 100 / rng.replace(0, np.nan)
    oscp, azul = osc(pvi), osc(nvi)
    d = tp.diff()
    mf = tp * v
    pos = mf.where(d > 0, 0).rolling(14).sum()
    neg = mf.where(d < 0, 0).rolling(14).sum()
    xmf = 100 - 100 / (1 + pos / neg.replace(0, np.nan))
    basis, dev = tp.rolling(25).mean(), 2 * tp.rolling(25).std(ddof=0)
    boll = (tp - basis) / (2 * dev).replace(0, np.nan) * 100
    xrsi = L.rsi(tp, 14)
    st_ = (100 * (tp - l.rolling(21).min()) / (h.rolling(21).max() - l.rolling(21).min()).replace(0, np.nan)).rolling(3).mean()
    marron = (xrsi + xmf + boll + st_ / 3) / 2
    media = marron.ewm(span=m, adjust=False).mean()
    verde = marron + oscp
    return marron, media, verde, azul


def recent(s, n):
    return s.astype(float).rolling(n + 1, min_periods=1).max().fillna(0).astype(bool)


# ───────────────────────── señales por vela ─────────────────────────
def signals(g, tf):
    """tf='M' o 'W'. Devuelve DataFrame de señales de compra (b_), venta (s_) y combinaciones (cb_, cs_)."""
    c, h, l = g["c"], g["h"], g["l"]
    S = {}
    # Williams Vix Fix (configuraciones)
    for tag, args in (("std", (22, 20, 2.0, 50, 0.85)), ("corto", (12, 20, 2.0, 24, 0.85)),
                      ("estricto", (22, 20, 2.5, 50, 0.95)), ("largo", (22, 20, 2.0, 100, 0.85))):
        gr = wvf(g, *args)
        S[f"b_wvf_{tag}"] = gr & ~gr.shift(1, fill_value=False)                 # primera barra verde
        S[f"b_wvf_fin_{tag}"] = (~gr) & gr.shift(1, fill_value=False)            # se apaga el verde
        S[f"_wvf_{tag}"] = gr
    gt = wvf(g, top=True)
    S["s_wvf_techo"] = gt & ~gt.shift(1, fill_value=False)
    S["s_wvf_techo_fin"] = (~gt) & gt.shift(1, fill_value=False)
    S["_wvft"] = gt
    # Squeeze Momentum
    for tag, kc in (("std", 1.5), ("ancho", 2.0)):
        un, x0, dp, rel = squeeze(g, 20, kc)
        S[f"b_sqz_giro_{tag}"], S[f"b_sqz_cero_{tag}"], S[f"s_sqz_giro_{tag}"] = un, x0, dp
        S[f"b_sqz_libera_{tag}"] = rel
    # SuperTrend
    for p, m in ((10, 3), (10, 2), (14, 4), (7, 3)):
        u, d = supertrend(g, p, m)
        S[f"b_st_{p}_{m}"], S[f"s_st_{p}_{m}"] = u, d
    # UT Bot
    for k, p in ((1, 10), (2, 10), (3, 10)):
        u, d = utbot(g, k, p)
        S[f"b_ut_{k}_{p}"], S[f"s_ut_{k}_{p}"] = u, d
    # MACD
    for f_, s_, sg in ((12, 26, 9), (8, 21, 5)):
        m, sgl = macd(c, f_, s_, sg)
        hist = m - sgl
        S[f"b_macd_{f_}"] = cross_up(m, sgl) & (m < 0)
        S[f"b_macd_hist_{f_}"] = (hist > hist.shift()) & (hist.shift() <= hist.shift(2)) & (hist < 0)
        S[f"s_macd_{f_}"] = cross_dn(m, sgl) & (m > 0)
    # WaveTrend (Cipher)
    wt1, wt2 = L.wavetrend(g)
    dot = cross_up(wt1, wt2)
    S["b_wt_53"], S["b_wt_40"], S["b_wt_0"] = dot & (wt2 <= -53), dot & (wt2 <= -40), dot & (wt1 < 0)
    S["s_wt_53"] = cross_dn(wt1, wt2) & (wt2 >= 53)
    S["s_wt_div"] = pd.Series(L.bear_div(wt1, h), index=g.index)
    # RSI
    r = L.rsi(c, 14)
    S["b_rsi_30"] = cross_up(r, pd.Series(30, index=r.index))
    S["b_rsi_30_50"] = recent(r < 30, 6) & cross_up(r, pd.Series(50, index=r.index))
    S["s_rsi_70"] = cross_dn(r, pd.Series(70, index=r.index))
    # ADX / DI
    pdi, mdi, ax = adx(g)
    S["b_di"] = cross_up(pdi, mdi) & (ax > 20)
    S["s_di"] = cross_dn(pdi, mdi) & (ax > 20)
    # Bollinger + RSI (ChartArt)
    ma, sd = c.rolling(20).mean(), c.rolling(20).std(ddof=0)
    S["b_bb_rsi"] = cross_up(c, ma - 2 * sd) & recent(r < 35, 3)
    S["s_bb_rsi"] = cross_dn(c, ma + 2 * sd) & recent(r > 65, 3)
    # Estructura de mercado (CHoCH): tras marcar mínimo de 2 años, rompe el último máximo de pivote
    ph, pl = pivots_high(h), pivots_low(l)
    look = 24 if tf == "M" else 104
    low_made = recent(l <= l.rolling(look, min_periods=12).min(), 6 if tf == "M" else 26)
    S["b_choch"] = cross_up(c, ph) & low_made
    hi_made = recent(h >= h.rolling(look, min_periods=12).max(), 6 if tf == "M" else 26)
    S["s_choch"] = cross_dn(c, pl) & hi_made
    # ASH
    bu, be = ash_lines(c)
    S["b_ash"], S["s_ash"] = cross_up(bu, be), cross_dn(bu, be)
    bu6, be6 = ash_lines(c, 9, 6)
    S["b_ash_lento"], S["s_ash_lento"] = cross_up(bu6, be6), cross_dn(bu6, be6)
    # Heikin Ashi / media 10 / rupturas
    hg = heikin(g)
    S["b_ha"] = hg & ~hg.shift(1, fill_value=True) & ~hg.shift(2, fill_value=True) & ~hg.shift(3, fill_value=True)
    S["s_ha"] = ~hg & hg.shift(1, fill_value=False) & hg.shift(2, fill_value=False) & hg.shift(3, fill_value=False)
    m10 = c.rolling(10).mean()
    S["b_ma10"], S["s_ma10"] = cross_up(c, m10), cross_dn(c, m10)
    nb = 6 if tf == "M" else 13
    S["b_rompe"] = cross_up(c, h.rolling(nb).max().shift())
    S["s_pierde"] = cross_dn(c, l.rolling(nb).min().shift())
    # Konkorde (Blai5)
    mar, med, ver, az = konkorde(g)
    z0 = pd.Series(0.0, index=g.index)
    low_mar = recent(mar < 20, 6 if tf == "M" else 13)
    S["b_kk_azul0"] = cross_up(az, z0)                                   # manos fuertes pasan a comprar
    S["b_kk_azul0_suelo"] = cross_up(az, z0) & low_mar                   # … tras estar la marrón muy abajo
    S["b_kk_marron"] = cross_up(mar, med) & (mar < 40)                   # marrón cruza su media desde abajo
    S["b_kk_marron_azul"] = cross_up(mar, med) & (mar < 40) & (az > 0)   # … con manos fuertes comprando
    acc = (az > 0) & (ver < 0)                                           # fuertes compran, minoristas venden
    S["b_kk_acumula"] = acc & ~acc.shift(1, fill_value=False)
    S["b_kk_acumula_suelo"] = S["b_kk_acumula"] & low_mar
    S["s_kk_marron"] = cross_dn(mar, med) & (mar > 60)
    S["s_kk_azul0"] = cross_dn(az, z0)
    dist = (az < 0) & (ver > 0)                                          # fuertes venden, minoristas compran
    S["s_kk_distrib"] = dist & ~dist.shift(1, fill_value=False)
    S["_kk_acc"] = acc
    D = pd.DataFrame(S, index=g.index).fillna(False).astype(bool)

    # ── combinaciones AVISO + GATILLO ──
    avisos = {"wvf": D["_wvf_std"], "wvf_est": D["_wvf_estricto"], "wt": D["b_wt_40"] | D["b_wt_53"],
              "rsi": r < 30, "sqz": D["b_sqz_giro_std"], "kk": D["_kk_acc"]}
    gatillos = {"st": D["b_st_10_3"], "ut": D["b_ut_2_10"], "macd": D["b_macd_12"] | D["b_macd_hist_12"],
                "ash": D["b_ash"], "choch": D["b_choch"], "rompe": D["b_rompe"], "ma10": D["b_ma10"],
                "sqz0": D["b_sqz_cero_std"], "ha": D["b_ha"], "wvf_fin": D["b_wvf_fin_std"],
                "kk": D["b_kk_marron"], "kkaz": D["b_kk_azul0"]}
    C = {}
    for an, a in avisos.items():
        for n_ in ((3, 6) if tf == "M" else (6, 13)):
            ra = recent(a, n_)
            for gn, gg in gatillos.items():
                if (an == "wvf" and gn == "wvf_fin") or (an == "kk" and gn == "kkaz"):
                    continue
                C[f"cb_{an}{n_}+{gn}"] = ra & gg
    tops = {"wvft": D["_wvft"], "rsi70": r > 70, "wt53": wt2 >= 53, "div": D["s_wt_div"],
            "kkdist": (az < 0) & (ver > 0)}
    trig_s = {"st": D["s_st_10_3"], "ut": D["s_ut_2_10"], "macd": D["s_macd_12"], "ash": D["s_ash"],
              "ma10": D["s_ma10"], "sqz": D["s_sqz_giro_std"], "choch": D["s_choch"], "pierde": D["s_pierde"],
              "kk": D["s_kk_marron"]}
    for an, a in tops.items():
        n_ = 3 if tf == "M" else 8
        ra = recent(a, n_)
        for gn, gg in trig_s.items():
            C[f"cs_{an}{n_}+{gn}"] = ra & gg
    D = pd.concat([D, pd.DataFrame(C, index=g.index).fillna(False).astype(bool)], axis=1)
    return D


def outcomes(g, tf):
    c, h, l = g["c"], g["h"], g["l"]
    k = {"M": 1, "W": 4.35, "D": 21}[tf]
    H6, H12, H24 = int(6 * k), int(12 * k), int(24 * k)
    fmax = lambda n: h[::-1].rolling(n, min_periods=1).max()[::-1].shift(-1)
    fmin = lambda n: l[::-1].rolling(n, min_periods=1).min()[::-1].shift(-1)
    O = pd.DataFrame(index=g.index)
    O["c"] = c
    O["r6"], O["r12"], O["r24"] = c.shift(-H6) / c - 1, c.shift(-H12) / c - 1, c.shift(-H24) / c - 1
    O["max12"], O["max24"] = fmax(H12) / c - 1, fmax(H24) / c - 1
    O["min12"], O["min24"] = fmin(H12) / c - 1, fmin(H24) / c - 1
    # distancia al suelo/techo de la zona (±6 meses alrededor) — cuánto "afina"
    win = 2 * H6 + 1
    zlo = l.rolling(win, center=True, min_periods=H6).min()
    zhi = h.rolling(win, center=True, min_periods=H6).max()
    O["sobre_suelo"] = c / zlo - 1
    O["bajo_techo"] = c / zhi - 1
    O["suelo_bueno"] = ((l <= zlo * 1.25) & (O["max24"] >= 1.0)).astype(float)
    O["techo_bueno"] = ((h >= zhi * 0.85) & (O["min12"] <= -0.40)).astype(float)
    O["dd3y"] = c / h.rolling(int(36 * k), min_periods=int(12 * k)).max() - 1
    O["dvol"] = (c * g["v"]) / {"M": 21, "W": 5, "D": 1}[tf]
    O.loc[O.index[-H24:], "suelo_bueno"] = np.nan   # sin futuro suficiente: no se sabe
    O.loc[O.index[-H12:], "techo_bueno"] = np.nan
    return O


def reps_near(X, tf):
    """Suelos y techos buenos (uno por zona) y si cada señal saltó a ±3 velas (M) / ±8 (W)."""
    w = 3 if tf == "M" else 8
    sig = [c for c in X.columns if c[:2] in ("b_", "s_") or c[:3] in ("cb_", "cs_")]
    A = X[sig].values.astype(bool)
    n = len(X)
    near = A.copy()
    for k in range(1, w + 1):
        near[k:] |= A[:-k]
        near[:-k] |= A[k:]
    out = []
    for kind, key, asc in (("suelo", "sobre_suelo", True), ("techo", "bajo_techo", False)):
        z = (X[f"{kind}_bueno"] == 1).values
        run = np.cumsum(np.r_[True, z[1:] != z[:-1]])
        for r_ in np.unique(run[z]):
            idx = np.where((run == r_) & z)[0]
            vals = X[key].values[idx]
            if np.all(np.isnan(vals)):
                continue
            j = idx[np.nanargmin(vals) if asc else np.nanargmax(vals)]
            row = dict(zip(sig, near[j]))
            row.update(kind=kind, tf=tf, date=X.index[j], c=X["c"].iat[j], dvol=X["dvol"].iat[j])
            out.append(row)
    return out


def per_ticker(t, df):
    out, reps = {}, []
    for tf, rule in (("M", "ME"), ("W", "W-FRI")):
        g = L.bars(df, rule)
        if len(g) < (24 if tf == "M" else 104):
            continue
        D = signals(g, tf)
        O = outcomes(g, tf)
        X = pd.concat([O, D], axis=1)
        X["ticker"] = t
        reps += reps_near(X, tf)
        out[tf] = X
    for r in reps:
        r["ticker"] = t
    out["reps"] = reps
    return out


# ───────────────────────── resumen ─────────────────────────
def stats(E, col, sell=False, recall_base=None):
    x = E[E[col]]
    x = x[x["r24"].notna() if not sell else x["r12"].notna()]
    if len(x) < 30:
        return None
    y = pd.to_datetime(x["date"]).dt.year
    if not sell:
        yr = x.groupby(y)["r24"].median()
        d = {"n": len(x), "x2": float((x["max24"] >= 1).mean()), "x3": float((x["max24"] >= 2).mean()),
             "med24": float(x["r24"].median()), "media24": float(x["r24"].clip(-1, 10).mean()),
             "hunde40": float((x["min24"] <= -0.4).mean()), "suelo": float(x["suelo_bueno"].mean()),
             "afina": float(x["sobre_suelo"].median()), "anos": f"{int((yr > 0).sum())}/{len(yr)}"}
    else:
        yr = x.groupby(y)["r12"].median()
        d = {"n": len(x), "cae30": float((x["min12"] <= -0.3).mean()), "cae40": float((x["min12"] <= -0.4).mean()),
             "med12": float(x["r12"].median()), "sube50": float((x["max12"] >= 0.5).mean()),
             "techo": float(x["techo_bueno"].mean()), "afina": float(x["bajo_techo"].median()),
             "anos": f"{int((yr < 0).sum())}/{len(yr)}"}
    if recall_base is not None:
        d["pilla"] = recall_base(col)
    return d


def enrich(P, ff, tf):
    P = P.sort_values("date")
    if ff is not None:
        P["date"] = pd.to_datetime(P["date"]).astype("datetime64[ns]")
        f = ff.rename(columns={"filed": "avail"}).copy()
        f["avail"] = pd.to_datetime(f["avail"]).astype("datetime64[ns]")
        f = f.sort_values("avail")
        P = pd.merge_asof(P, f[["ticker", "avail", "rev_yoy", "gm_chg", "nm", "nm_chg", "runway_y", "dil"]],
                          left_on="date", right_on="avail", by="ticker", direction="backward",
                          tolerance=pd.Timedelta(days=200))
    for k in ("rev_yoy", "gm_chg", "nm", "nm_chg", "runway_y", "dil"):
        if k not in P:
            P[k] = np.nan
    P["sano"] = (P["rev_yoy"] > 0.10) & ((P["gm_chg"] > 0) | (P["nm_chg"] > 0.05)) & (P["runway_y"] > 1.5)
    P["crece"] = P["rev_yoy"] > 0.20
    P["malo"] = (P["rev_yoy"] < 0.05) & (P["nm"] < 0)
    return P


def summary(M, W, R, BW):
    res = {"generado": time.strftime("%Y-%m-%d %H:%M")}
    for tf, E in (("M", M), ("W", W)):
        if E is None or not len(E):
            continue
        E = E[(E["c"] >= 1) & (E["dvol"] >= 5e5)].copy()
        Rt = R[(R["tf"] == tf) & (R["c"] >= 1) & (R["dvol"] >= 5e5)]
        Rs, Rh = Rt[Rt["kind"] == "suelo"], Rt[Rt["kind"] == "techo"]
        rb = lambda col: float(Rs[col].mean()) if col in Rs and len(Rs) else None
        rs = lambda col: float(Rh[col].mean()) if col in Rh and len(Rh) else None
        Bz = E if tf == "M" else BW[(BW["c"] >= 1) & (BW["dvol"] >= 5e5)]
        base_b = {"n": len(Bz), "x2": float((Bz["max24"] >= 1).mean()), "med24": float(Bz["r24"].median()),
                  "suelo": float((Bz["suelo_bueno"] == 1).mean()), "suelos_buenos": len(Rs)}
        base_s = {"cae40": float((Bz["min12"] <= -0.4).mean()), "med12": float(Bz["r12"].median()),
                  "techo": float((Bz["techo_bueno"] == 1).mean()), "techos_buenos": len(Rh)}
        bcols = [c for c in E.columns if (c.startswith("b_") or c.startswith("cb_") or c.startswith("mtf_"))]
        scols = [c for c in E.columns if c.startswith("s_") or c.startswith("cs_")]
        B = {c: stats(E, c, False, rb) for c in bcols}
        S = {c: stats(E, c, True, rs) for c in scols}
        B = {k: v for k, v in B.items() if v}
        S = {k: v for k, v in S.items() if v}
        rank_b = sorted(B, key=lambda k: -(B[k]["med24"] + B[k]["x2"] + B[k]["suelo"] - B[k]["hunde40"]))
        rank_s = sorted(S, key=lambda k: -(S[k]["cae40"] + S[k]["techo"] - S[k]["med12"] - S[k]["sube50"]))
        log(f"\n════════ {tf} · COMPRAS (base: x2 {base_b['x2']:.0%} · mediana24 {base_b['med24']:+.0%} · "
            f"suelo {base_b['suelo']:.1%}) ════════")
        log(f"{'señal':32} {'n':>6} {'×2':>5} {'×3':>5} {'med24':>6} {'hunde':>6} {'suelo':>6} {'pilla':>6} {'afina':>6} años")
        for k in rank_b[:40]:
            v = B[k]
            log(f"{k:32} {v['n']:6} {v['x2']:5.0%} {v['x3']:5.0%} {v['med24']:+6.0%} {v['hunde40']:6.0%} "
                f"{v['suelo']:6.1%} {v['pilla'] or 0:6.0%} {v['afina']:+6.0%} {v['anos']}")
        log(f"\n════════ {tf} · VENTAS (base: cae40 {base_s['cae40']:.0%} · mediana12 {base_s['med12']:+.0%} · "
            f"techo {base_s['techo']:.1%}) ════════")
        for k in rank_s[:25]:
            v = S[k]
            log(f"{k:32} {v['n']:6} cae30 {v['cae30']:4.0%} cae40 {v['cae40']:4.0%} med12 {v['med12']:+5.0%} "
                f"sube50 {v['sube50']:4.0%} techo {v['techo']:5.1%} pilla {v['pilla'] or 0:4.0%} {v['anos']}")
        # filtros sobre las 12 mejores compras
        F = {"todas": E["c"] > 0, "sano": E["sano"], "crece>20%": E["crece"], "sin_euforia": E["breadth"] < 0.65,
             "caida>30%": E["dd3y"] <= -0.3, "caida>50%": E["dd3y"] <= -0.5,
             "sano+caida30": E["sano"] & (E["dd3y"] <= -0.3), "crece+caida50": E["crece"] & (E["dd3y"] <= -0.5),
             "panico_mercado": E["breadth"] < 0.35}
        filt = {}
        log(f"\n── {tf} · filtros sobre las mejores compras (n · ×2 · mediana24 · hunde40 · años) ──")
        for k in rank_b[:12]:
            row = {}
            for fn, fm in F.items():
                v = stats(E[fm.fillna(False)], k)
                if v:
                    row[fn] = v
            filt[k] = row
            log(k + ": " + " | ".join(f"{fn} {v['n']} {v['x2']:.0%} {v['med24']:+.0%} {v['hunde40']:.0%} {v['anos']}"
                                     for fn, v in row.items()))
        # cortos: techo + empresa mala + mercado flojo
        shorts = {}
        log(f"\n── {tf} · CORTOS (empresa mala, mercado < 50% sobre la media) ──")
        bad = E["malo"].fillna(False) & (E["breadth"] < 0.5)
        for k in rank_s[:12]:
            v = stats(E[bad], k, True)
            if v:
                shorts[k] = v
                log(f"{k:32} n {v['n']:5} ganancia corto 12m mediana {-v['med12']:+.0%} · cae40 {v['cae40']:.0%} · "
                    f"riesgo sube50 {v['sube50']:.0%} · años {v['anos']}")
        res[tf] = {"base_compra": base_b, "base_venta": base_s, "compras": {k: B[k] for k in rank_b[:60]},
                   "ventas": {k: S[k] for k in rank_s[:40]}, "filtros": filt, "cortos": shorts}
    return res


def exits_test(M, top_buys, sells):
    """Para las mejores compras mensuales: ¿qué venta da más? (salida en la 1.ª señal, o solo tras ×2)."""
    out = {}
    full = M.sort_values(["ticker", "date"]).reset_index(drop=True)
    tick = full["ticker"].values
    c = full["c"].values.astype(float)
    n = len(full)
    end = np.r_[np.where(tick[1:] != tick[:-1])[0], n - 1]       # última fila de cada valor
    last_of = np.empty(n, dtype=int)
    st = 0
    for e in end:
        last_of[st:e + 1] = e
        st = e + 1

    def next_true(flag):
        nx = np.full(n, n, dtype=int)
        nxt = n
        for i in range(n - 1, -1, -1):
            if flag[i]:
                nxt = i
            nx[i] = nxt
            if i in END:
                nxt = n
        return nx
    END = set(end.tolist())
    NX = {s_: next_true(full[s_].values.astype(bool)) for s_ in sells}
    ok = (full["c"] >= 1) & (full["dvol"] >= 5e5)
    for b in top_buys:
        idx = np.where(full[b].values.astype(bool) & ok.values)[0]
        idx = idx[idx + 24 <= last_of[idx]]
        if len(idx) < 30:
            continue
        rows = []
        for i0 in idx:
            lo = last_of[i0]
            cap = min(i0 + 60, lo)
            p0 = c[i0]
            seg = c[i0 + 1:cap + 1]
            hit = np.where(seg >= 2 * p0)[0]
            ix2 = i0 + 1 + hit[0] if len(hit) else None
            res = {"hold24": c[i0 + 24] / p0 - 1, "hold36": c[min(i0 + 36, lo)] / p0 - 1, "hold60": c[cap] / p0 - 1,
                   "hold24|m": 24, "hold36|m": min(36, lo - i0), "hold60|m": cap - i0}
            for s_ in sells:
                j = NX[s_][i0 + 1] if i0 + 1 <= lo else n
                j = j if j <= cap else cap
                res[f"{s_}|1a"], res[f"{s_}|1a|m"] = c[j] / p0 - 1, j - i0
                if ix2 is None or ix2 - i0 > 24:
                    j = min(i0 + 24, lo)
                else:
                    j = NX[s_][ix2]
                    j = j if j <= cap else cap
                res[f"{s_}|tras_x2"], res[f"{s_}|tras_x2|m"] = c[j] / p0 - 1, j - i0
            rows.append(res)
        R = pd.DataFrame(rows)
        tab = {}
        for col in R.columns:
            if col.endswith("|m"):
                continue
            v = R[col].clip(-1, 15)
            tab[col] = {"media": float(v.mean()), "mediana": float(v.median()), "gana": float((v > 0).mean()),
                        "x3": float((v >= 2).mean()), "pierde40": float((v <= -0.4).mean()),
                        "meses": float(R[col + "|m"].mean())}
        best = sorted(tab, key=lambda k: -(tab[k]["media"] + tab[k]["mediana"]) / max(tab[k]["meses"], 6) * 12)[:12]
        best = list(dict.fromkeys(["hold24", "hold36"] + best))
        log(f"\n── Salidas para {b} (n={len(R)}) · ordenado por rentabilidad por año ──")
        for k in best:
            v = tab[k]
            log(f"   {k:34} media {v['media']:+6.0%} mediana {v['mediana']:+5.0%} gana {v['gana']:4.0%} "
                f"×3 {v['x3']:4.0%} pierde40 {v['pierde40']:4.0%} meses {v['meses']:4.1f}")
        out[b] = {k: tab[k] for k in best}
    return out


def watch_table(M, top_b, top_s):
    out = {}
    for t in WATCH:
        x = M[M["ticker"] == t]
        if not len(x):
            continue
        d = {}
        for k in top_b + top_s:
            ds = pd.to_datetime(x.loc[x[k], "date"]).dt.strftime("%Y-%m").tolist()
            if ds:
                d[k] = ds
        out[t] = d
    return out


# ───────────────────────── principal ─────────────────────────
def fake_prices(n=40):
    rng = np.random.default_rng(1)
    idx = pd.bdate_range("2009-01-01", "2026-11-30")
    px = {}
    for k in range(n):
        r = rng.normal(0.0004, 0.03, len(idx)) + np.sin(np.arange(len(idx)) / (200 + 10 * k)) * 0.004
        c = 20 * np.exp(np.cumsum(r))
        o = c * (1 + rng.normal(0, 0.01, len(idx)))
        px[f"T{k}" if k else "META"] = pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.01,
                                                      "Low": np.minimum(o, c) * 0.99, "Close": c,
                                                      "Volume": rng.integers(1e5, 1e7, len(idx)).astype(float)}, index=idx)
    return px


def run():
    test = os.environ.get("TEST") == "1"
    if test:
        tick = None
    else:
        mk = L.universe()
        tick = sorted(t for t, m in mk.items() if m == "Acciones")
        tick = sorted(set(tick) | set(WATCH))
        log(f"Acciones de EE.UU.: {len(tick)}")
    Ms, Ws, Reps, BWs = [], [], [], []
    batches = [None] if test else [tick[i:i + 80] for i in range(0, len(tick), 80)]
    t0 = time.time()
    for bi, b in enumerate(batches):
        px = fake_prices() if test else L.load_prices(b)
        for t, df in px.items():
            try:
                r = per_ticker(t, df)
            except Exception as e:
                log(f"   ⚠️ {t}: {str(e)[:80]}")
                continue
            if "M" in r:
                Ms.append(r["M"])
            Reps += r["reps"]
            if "W" in r:
                w = r["W"]
                BWs.append(w[["c", "dvol", "max24", "r24", "min12", "r12", "suelo_bueno", "techo_bueno"]]
                           .astype("float32"))
                sig = [c for c in w.columns if c[:2] in ("b_", "s_") or c[:3] in ("cb_", "cs_")]
                keep = [c for c in w.columns if not c.startswith("_")]
                Ws.append(w.loc[w[sig].any(axis=1) | w["_wvf_std"] | w["_wvf_estricto"], keep])
        if bi % 10 == 0:
            log(f"   lote {bi + 1}/{len(batches)} · {len(Ms)} valores · {time.time() - t0:.0f}s")
    M = pd.concat(Ms).rename_axis("date").reset_index()
    W = pd.concat(Ws).rename_axis("date").reset_index()
    M["date"] = pd.to_datetime(M["date"]).astype("datetime64[ns]")
    W["date"] = pd.to_datetime(W["date"]).astype("datetime64[ns]")
    BW = pd.concat(BWs)
    del BWs
    R = pd.DataFrame(Reps)
    log(f"Suelos buenos: M {((R.tf == 'M') & (R.kind == 'suelo')).sum()} · W {((R.tf == 'W') & (R.kind == 'suelo')).sum()}"
        f" · techos buenos: M {((R.tf == 'M') & (R.kind == 'techo')).sum()} · W {((R.tf == 'W') & (R.kind == 'techo')).sum()}")
    # amplitud del mercado (mensual) — % de valores sobre su media de 10 meses
    M["_above"] = M["c"] > M.groupby("ticker")["c"].transform(lambda s: s.rolling(10).mean())
    br = M.groupby("date")["_above"].mean()
    M["breadth"] = M["date"].map(br)
    brw = br.copy()
    brw.index = pd.DatetimeIndex(brw.index).astype("datetime64[ns]") + pd.offsets.MonthEnd(0)
    W = W.sort_values("date")
    W["breadth"] = pd.merge_asof(W[["date"]], brw.rename("b").reset_index().rename(columns={"index": "date"})
                                 .assign(date=lambda d: d["date"] + pd.Timedelta(days=1)).sort_values("date"),
                                 on="date", direction="backward")["b"].values
    # multitemporal: aviso MENSUAL (mes cerrado anterior) + gatillo SEMANAL
    mset = M[["ticker", "date", "_wvf_std", "_wvf_estricto", "b_wt_40", "b_wt_53", "b_rsi_30", "dd3y"]].copy()
    mset["m_wvf"] = mset.groupby("ticker")["_wvf_std"].transform(lambda s: recent(s, 3))
    mset["m_wt"] = mset.groupby("ticker")["b_wt_40"].transform(lambda s: recent(s, 3))
    mset["m_panic"] = mset["dd3y"] <= -0.5
    mset["date"] = mset["date"] + pd.Timedelta(days=1)  # solo se conoce al cerrar el mes
    mset["date"] = mset["date"].astype("datetime64[ns]")
    W = pd.merge_asof(W.sort_values("date"), mset.sort_values("date")[["ticker", "date", "m_wvf", "m_wt", "m_panic"]],
                      on="date", by="ticker", direction="backward")
    for a in ("m_wvf", "m_wt", "m_panic"):
        W[a] = W[a].fillna(False).astype(bool)
        for gn in ("b_st_10_3", "b_ut_2_10", "b_macd_12", "b_ash", "b_choch", "b_rompe", "b_sqz_cero_std", "b_ma10"):
            W[f"mtf_{a[2:]}M+{gn[2:]}W"] = W[a] & W[gn]
    # negocio (SEC)
    ff = None
    try:
        import rockets_research as RR
        ff = RR.fund_features()
        ff["dil"] = ff["dil"] if "dil" in ff else np.nan
    except Exception as e:
        log(f"⚠️ sin datos de negocio: {e}")
    M, W = enrich(M, ff, "M"), enrich(W, ff, "W")
    res = summary(M, W, R, BW)
    top_b = list(res.get("M", {}).get("compras", {}))[:6]
    sells = [s for s in list(res.get("M", {}).get("ventas", {}))[:10]] + ["s_ma10", "s_st_10_3", "s_ut_2_10",
                                                                          "s_wt_div", "s_ash", "s_wvf_techo"]
    sells = list(dict.fromkeys(s for s in sells if s in M.columns))
    res["salidas"] = exits_test(M, top_b, sells)
    res["vigiladas"] = watch_table(M, list(res.get("M", {}).get("compras", {}))[:10],
                                   list(res.get("M", {}).get("ventas", {}))[:6])
    for t, d in res["vigiladas"].items():
        log(f"\n{t}: " + " · ".join(f"{k}: {', '.join(v[-6:])}" for k, v in list(d.items())[:8]))
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w") as f:
        json.dump(res, f, ensure_ascii=False, default=float)
    # eventos: filas con alguna señal (para seguir afinando en local)
    def dump(E, path, only=None):
        sig = [c for c in E.columns if c[:2] in ("b_", "s_") or c[:3] in ("cb_", "cs_") or c.startswith("mtf_")]
        if only is not None:
            E = E.drop(columns=[c for c in sig if c not in only])
            sig = [c for c in sig if c in only]
        E = E[(E["c"] >= 1) & (E["dvol"] >= 5e5)]
        E = E[E[sig].any(axis=1)].copy()
        for c in sig:
            E[c] = E[c].astype("int8")
        E = E.drop(columns=[c for c in E.columns if c.startswith("_") or c in ("avail", "first")], errors="ignore")
        E.to_csv(path, index=False, compression="gzip", float_format="%.4g")
        log(f"✅ {path}: {len(E)} filas · {os.path.getsize(path) / 1e6:.1f} MB")
    dump(M, EV_M)
    top_w = set(list(res.get("W", {}).get("compras", {}))[:25] + list(res.get("W", {}).get("ventas", {}))[:10])
    top_w |= {c for c in W.columns if c.startswith("mtf_") or "kk" in c}
    dump(W, EV_W, top_w)


if __name__ == "__main__":
    run()
