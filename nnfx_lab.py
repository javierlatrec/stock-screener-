"""
nnfx_lab.py — Sistema NNFX (No Nonsense Forex) aplicado a acciones, en DIARIO y SEMANAL, largos y cortos
=======================================================================================================
Piezas (configuración clásica):
  ATR 14 · Línea base: Kijun-sen 26 · C1: SSL Channel 10 (o Aroon 25) · C2: Vortex 14 · Volumen: ADX 14 > 20 y subiendo
Entrada (al cierre):
  a) C1 da señal + precio al lado bueno de la línea base + C2 de acuerdo + ADX ok + precio a ≤1 ATR de la base
  b) el precio cruza la línea base + C1 ya a favor desde hace ≤7 velas + C2 + ADX + ≤1 ATR
Gestión (2 mitades): stop 1,5 ATR · la 1.ª mitad cobra a +1 ATR y la 2.ª pasa a stop en entrada (break-even)
  y sale cuando C1 gira en contra, el precio cruza la base en contra, o salta el stop.
Mide cada operación en R (múltiplos del riesgo) y en %: acierto, esperanza, año a año; con y sin filtro de mercado.
Guarda data/nnfx_trades.csv.gz y data/nnfx_bt.json.
Uso: QUICK=0 python nnfx_lab.py · TEST=1 (datos falsos)
"""
import json
import os
import time

import numpy as np
import pandas as pd

import strategies_lab as L

L.START = "2009-01-01"
OUT = os.path.join("data", "nnfx_bt.json")
TR = os.path.join("data", "nnfx_trades.csv.gz")


def log(*a):
    print(*a, flush=True)


def rma(x, n):
    return x.ewm(alpha=1 / n, adjust=False).mean()


def atr(g, n=14):
    pc = g["c"].shift()
    tr = pd.concat([g["h"] - g["l"], (g["h"] - pc).abs(), (g["l"] - pc).abs()], axis=1).max(axis=1)
    return rma(tr, n)


def indicators(g):
    h, l, c = g["h"], g["l"], g["c"]
    A = atr(g)
    base = (h.rolling(26).max() + l.rolling(26).min()) / 2                     # Kijun-sen
    # C1 · SSL channel 10
    sh, sl = h.rolling(10).mean(), l.rolling(10).mean()
    hlv = pd.Series(np.where(c > sh, 1, np.where(c < sl, -1, np.nan)), index=c.index).ffill().fillna(0)
    ssl = hlv                                                                  # +1 alcista, −1 bajista
    # C1 alternativo · Aroon 25
    n = 25
    up = h.rolling(n + 1).apply(lambda x: x.argmax(), raw=True) / n * 100
    dn = l.rolling(n + 1).apply(lambda x: x.argmin(), raw=True) / n * 100
    aroon = np.sign(up - dn)
    # C2 · Vortex 14
    pc = c.shift()
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    vip = (h - l.shift()).abs().rolling(14).sum() / tr.rolling(14).sum()
    vim = (l - h.shift()).abs().rolling(14).sum() / tr.rolling(14).sum()
    vortex = np.sign(vip - vim)
    # Volumen/volatilidad · ADX 14
    upm, dnm = h.diff(), -l.diff()
    pdm = pd.Series(np.where((upm > dnm) & (upm > 0), upm, 0.0), index=c.index)
    mdm = pd.Series(np.where((dnm > upm) & (dnm > 0), dnm, 0.0), index=c.index)
    pdi, mdi = 100 * rma(pdm, 14) / A, 100 * rma(mdm, 14) / A
    adx = rma(100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan), 14)
    vol_ok = (adx > 20) & (adx > adx.shift())
    return A, base, {"ssl": ssl, "aroon": aroon}, vortex, vol_ok


def simulate(g, c1name, side_allowed=("L", "S"), mkt=None):
    """Devuelve lista de operaciones. mkt: Serie booleana (True = mercado alcista) para filtrar."""
    A, base, C1s, C2, vol_ok = indicators(g)
    C1 = C1s[c1name]
    c, h, l = g["c"].values, g["h"].values, g["l"].values
    a, b, c1, c2, vk = A.values, base.values, C1.values, np.asarray(C2), vol_ok.values
    mk = mkt.reindex(g.index).ffill().fillna(False).astype(bool).values if mkt is not None else None
    n = len(c)
    c1_flip = np.r_[False, (c1[1:] != c1[:-1]) & (c1[1:] != 0)]
    last_flip = np.full(n, -999)
    lf = -999
    for i in range(n):
        if c1_flip[i]:
            lf = i
        last_flip[i] = lf
    trades = []
    pend = (0, -9)          # regla del retroceso: señal lejos de la base → se puede entrar en la vela siguiente
    i = 40
    while i < n - 1:
        if np.isnan(a[i]) or np.isnan(b[i]) or np.isnan(c2[i]):
            i += 1
            continue
        sig = 0
        for d in (1, -1):
            if (d == 1 and "L" not in side_allowed) or (d == -1 and "S" not in side_allowed):
                continue
            if mk is not None and ((d == 1 and not mk[i]) or (d == -1 and mk[i])):
                continue
            side_ok = (c[i] - b[i]) * d > 0
            near = abs(c[i] - b[i]) <= a[i]
            cross_base = side_ok and (c[i - 1] - b[i - 1]) * d <= 0
            a_ = c1_flip[i] and c1[i] == d and side_ok
            b_ = cross_base and c1[i] == d and i - last_flip[i] <= 7
            if (a_ or b_) and c2[i] == d and vk[i]:
                if near:
                    sig = d
                    break
                pend = (d, i)
            elif pend[0] == d and pend[1] == i - 1 and side_ok and near and c1[i] == d and c2[i] == d:
                sig = d
                break
        if not sig:
            i += 1
            continue
        d = sig
        e, risk = c[i], 1.5 * a[i]
        sl = e - d * risk
        tp = e + d * a[i]
        half_done, be = False, False
        r1 = None
        j = i + 1
        exit_px, why = None, ""
        while j < n:
            # stop (en el peor precio de la vela)
            worst = l[j] if d == 1 else h[j]
            best = h[j] if d == 1 else l[j]
            stop = e if be else sl
            if (worst - stop) * d <= 0:
                exit_px, why = stop, "stop"
                break
            if not half_done and (best - tp) * d >= 0:
                half_done, be, r1 = True, True, a[i] / risk       # +1 ATR = +0,67 R en la 1.ª mitad
            if (c1[j] == -d) or ((c[j] - b[j]) * d < 0):
                exit_px, why = c[j], "señal"
                break
            j += 1
        if exit_px is None:
            exit_px, why, j = c[n - 1], "abierta", n - 1
        r2 = (exit_px - e) * d / risk
        if not half_done:
            r_tot = r2                                             # ambas mitades salen juntas
        else:
            r_tot = (r1 + r2) / 2
        pct = r_tot * risk / e
        trades.append((g.index[i], d, e, r_tot, pct, j - i, why))
        i = j + 1
    return trades


def fake():
    rng = np.random.default_rng(5)
    idx = pd.bdate_range("2009-01-01", "2026-11-30")
    out = {}
    for k in range(25):
        r = rng.normal(0.0003, 0.02, len(idx)) + 0.002 * np.sin(np.arange(len(idx)) / (60 + 5 * k))
        c = 30 * np.exp(np.cumsum(r))
        o = np.r_[c[0], c[:-1]]
        hi = np.maximum(o, c) * (1 + np.abs(rng.normal(0, 0.01, len(idx))))
        lo = np.minimum(o, c) * (1 - np.abs(rng.normal(0, 0.01, len(idx))))
        out[f"F{k}" if k else "SPY"] = pd.DataFrame({"Open": o, "High": hi, "Low": lo, "Close": c,
                                                     "Volume": rng.integers(1e5, 1e7, len(idx)).astype(float)}, index=idx)
    return out


def summarize(T):
    res = {}
    T = T.copy()
    T["y"] = pd.to_datetime(T["fecha"]).dt.year
    log(f"\n{'variante':44} {'n':>7} {'acierto':>7} {'R medio':>8} {'% medio':>8} {'velas':>6}  años+ (R>0)")
    for key, z in T.groupby(["tf", "c1", "lado", "filtro"]):
        if len(z) < 50:
            continue
        yr = z.groupby("y")["R"].mean()
        d = {"n": len(z), "acierto": float((z["R"] > 0).mean()), "R": float(z["R"].mean()),
             "pct": float(z["pct"].mean()), "velas": float(z["velas"].mean()),
             "anos": f"{int((yr > 0).sum())}/{len(yr)}",
             "R_por_ano": {int(k): round(float(v), 3) for k, v in yr.items()}}
        name = " · ".join(key)
        res[name] = d
        log(f"{name:44} {d['n']:7} {d['acierto']:7.0%} {d['R']:+8.3f} {d['pct']:+8.2%} {d['velas']:6.1f}  {d['anos']}")
    return res


def run():
    test = os.environ.get("TEST") == "1"
    if test:
        batches = [None]
    else:
        mk = L.universe()
        tick = sorted(t for t, m in mk.items() if m == "Acciones")
        log(f"Acciones de EE.UU.: {len(tick)}")
        batches = [["SPY"]] + [tick[i:i + 80] for i in range(0, len(tick), 80)]
    rows = []
    mkt = {}
    t0 = time.time()
    for bi, b in enumerate(batches):
        px = fake() if b is None else L.load_prices(b)
        if "SPY" in px and not mkt:
            for tf, rule in (("D", None), ("W", "W-FRI")):
                s = px["SPY"]["Close"] if rule is None else px["SPY"]["Close"].resample(rule).last()
                mkt[tf] = s > s.rolling(200 if tf == "D" else 40).mean()
        for t, df in px.items():
            if t == "SPY":
                continue
            try:
                dvol = (df["Close"] * df["Volume"]).rolling(20).mean()
                if dvol.iloc[-260:].median() < 1e6 or df["Close"].iloc[-1] < 3:
                    continue
                for tf, rule in (("D", None), ("W", "W-FRI")):
                    g = (pd.DataFrame({"o": df["Open"], "h": df["High"], "l": df["Low"], "c": df["Close"], "v": df["Volume"]})
                         if rule is None else L.bars(df, rule))
                    for c1 in ("ssl", "aroon"):
                        for filt, mm in (("sin filtro", None), ("con mercado", mkt.get(tf))):
                            for tr in simulate(g, c1, mkt=mm):
                                rows.append((t, tf, c1, "largo" if tr[1] == 1 else "corto", filt) + tr[:1] + tr[2:])
            except Exception as e:
                log(f"   ⚠️ {t}: {str(e)[:80]}")
        if bi % 10 == 0:
            log(f"   lote {bi + 1}/{len(batches)} · {len(rows)} operaciones · {time.time() - t0:.0f}s")
    T = pd.DataFrame(rows, columns=["ticker", "tf", "c1", "lado", "filtro", "fecha", "entrada", "R", "pct", "velas", "salida"])
    os.makedirs("data", exist_ok=True)
    T.to_csv(TR, index=False, compression="gzip", float_format="%.4g")
    log(f"✅ {TR}: {len(T)} operaciones · {os.path.getsize(TR) / 1e6:.1f} MB")
    res = summarize(T)
    with open(OUT, "w") as f:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "res": res}, f, ensure_ascii=False)


if __name__ == "__main__":
    run()
