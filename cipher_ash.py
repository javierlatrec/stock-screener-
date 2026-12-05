"""
cipher_ash.py — Backtest: punto verde del Market Cipher + cruce del ASH → compra;
divergencia bajista del Cipher → venta.
====================================================================================
Cipher = WaveTrend (fórmula pública de LazyBear, base del Market Cipher B):
  ap = hlc3 · esa = EMA(ap, 9) · d = EMA(|ap − esa|, 9) · ci = (ap − esa) / (0,015·d)
  wt1 = EMA(ci, 12) · wt2 = SMA(wt1, 4)
  Punto verde = wt1 cruza por encima de wt2 (variante "sobreventa": con wt2 ≤ −53)
  Divergencia bajista = techo del wt1 (confirmado una vela después) más bajo que el techo
  anterior (≤ 60 velas) mientras el máximo del precio es más alto; techo de wt1 > 0.
ASH (Absolute Strength Histogram, método RSI, 9/3): compradores cruzan por encima de vendedores.

Entrada: punto verde en la vela i y cruce del ASH en i…i+espera (al cierre de esa vela).
Salida: divergencia bajista (+ seguros opcionales: ASH cruza a la baja, o stop −30%).
Todo con velas CERRADAS (sin mirar el futuro). Mercados: acciones EE.UU., España, Europa,
top-100 cripto y materias primas. Temporalidades: semanal y mensual.

Salida: data/cipher_ash_bt.json (resumen) y data/cipher_trades.csv.gz (todas las operaciones).
"""

import itertools
import json
import os
import time

import numpy as np
import pandas as pd

START = "2010-01-01"
OUT = os.path.join("data", "cipher_ash_bt.json")
TRADES = os.path.join("data", "cipher_trades.csv.gz")
BENCH = {"Acciones": "SPY", "España": "^IBEX", "Europa": "^STOXX50E", "Cripto": "BTC-USD", "Materias primas": "DBC"}
TFS = {"W": "W-FRI", "M": "ME"}
DOTS = ["any", "os"]
WAITS = [3, 6, 12, 24]
EXITS = ["div", "div_ash", "div_stop"]
MODES = ["cross", "state"]   # ASH: el cruce, o basta con que esté en compradores


def log(*a):
    print(*a, flush=True)


# ── indicadores ──
def ema(x, n):
    return x.ewm(span=n, adjust=False).mean()


def wavetrend(h, l, c):
    ap = (h + l + c) / 3
    esa = ema(ap, 9)
    d = ema((ap - esa).abs(), 9)
    ci = (ap - esa) / (0.015 * d.replace(0, np.nan))
    wt1 = ema(ci, 12)
    return wt1, wt1.rolling(4).mean()


def ash(c, n=9, s=3):
    dc = c.diff()
    bulls, bears = 0.5 * (dc.abs() + dc), 0.5 * (dc.abs() - dc)
    return bulls.rolling(n).mean().rolling(s).mean(), bears.rolling(n).mean().rolling(s).mean()


def signals(g):
    """g: velas HTF con h, l, c. Devuelve arrays de señales."""
    wt1, wt2 = wavetrend(g["h"], g["l"], g["c"])
    b, s = ash(g["c"])
    dot = (wt1 > wt2) & (wt1.shift() <= wt2.shift())
    dot_os = dot & (wt2 <= -53)
    a_up = (b > s) & (b.shift() <= s.shift())
    a_dn = (b < s) & (b.shift() >= s.shift())
    # divergencia bajista: techo en k-1 confirmado en k
    w = wt1.values
    hi = g["h"].values
    div = np.zeros(len(g), dtype=bool)
    p_wt = p_hi = None
    p_k = -999
    for k in range(2, len(g)):
        if np.isnan(w[k]) or np.isnan(w[k - 1]) or np.isnan(w[k - 2]):
            continue
        if w[k - 1] > w[k - 2] and w[k - 1] >= w[k]:
            if p_wt is not None and k - p_k <= 60 and hi[k - 1] > p_hi and w[k - 1] < p_wt and w[k - 1] > 0:
                div[k] = True
            p_wt, p_hi, p_k = w[k - 1], hi[k - 1], k
    return {"dot": dot.fillna(False).values, "dot_os": dot_os.fillna(False).values, "a_up": a_up.fillna(False).values,
            "a_dn": a_dn.fillna(False).values, "bull": (b > s).fillna(False).values, "div": div, "c": g["c"].values, "l": g["l"].values,
            "wt1": wt1.values, "dates": g.index}


def simulate(sg, dotk, wait, exitk, mode="cross"):
    dot = sg["dot_os"] if dotk == "os" else sg["dot"]
    a_up = sg["bull"] if mode == "state" else sg["a_up"]
    c, low, n = sg["c"], sg["l"], len(sg["c"])
    ex = sg["div"] | (sg["a_dn"] if exitk == "div_ash" else False)
    out, i, last_dot = [], 1, -10 ** 9
    while i < n:
        if dot[i]:
            last_dot = i
        if a_up[i] and i - last_dot <= wait and not np.isnan(c[i]):
            e, pe = i, c[i]
            j, px, why = e + 1, None, "abierta"
            while j < n:
                if exitk == "div_stop" and low[j] <= pe * 0.7:
                    px, why = pe * 0.7, "stop"
                    break
                if ex[j]:
                    px, why = c[j], "divergencia" if sg["div"][j] else "ASH baja"
                    break
                j += 1
            if px is None:
                j, px = n - 1, c[n - 1]
            out.append((e, j, pe, px, why))
            i, last_dot = j + 1, -10 ** 9
            continue
        i += 1
    return out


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
                if len(x) > 260:
                    res[t] = x[["High", "Low", "Close"]].astype(float)
            except Exception:
                pass
        if (k0 // 80) % 10 == 0:
            log(f"   {k0 + len(b)}/{len(tickers)} · con datos {len(res)}")
        time.sleep(2)
    return res


def htf(df, rule):
    g = pd.DataFrame({"h": df["High"].resample(rule).max(), "l": df["Low"].resample(rule).min(),
                      "c": df["Close"].resample(rule).last()}).dropna()
    return g.iloc[:-1] if len(g) and g.index[-1] > df.index[-1] else g  # quita la vela en curso


def run():
    import universe_ext
    u = universe_ext.load()
    u = u[u["market"].isin(BENCH.keys())]
    tick = sorted(set(u["ticker"].astype(str).str.replace(".", "-", regex=False)
                      .where(~u["market"].isin(["España", "Europa"]), u["ticker"].astype(str))))
    mk = {}
    for t, m in zip(u["ticker"].astype(str), u["market"]):
        mk[t if m in ("España", "Europa") else t.replace(".", "-")] = m
    tick = sorted(set(tick) | set(BENCH.values()))
    log(f"Descargando {len(tick)} valores desde {START}…")
    px = load_prices(tick)
    log(f"Con precios: {len(px)}")
    bench_c = {m: px[b]["Close"] for m, b in BENCH.items() if b in px}
    rows = []
    for t, df in px.items():
        m = mk.get(t)
        if m is None:
            continue
        for tf, rule in TFS.items():
            g = htf(df, rule)
            if len(g) < (60 if tf == "W" else 30):
                continue
            sg = signals(g)
            bc = bench_c.get(m)
            for dk, wt, xk, md in itertools.product(DOTS, WAITS, EXITS, MODES):
                for e, j, pe, pxe, why in simulate(sg, dk, wt, xk, md):
                    d0, d1 = sg["dates"][e], sg["dates"][j]
                    r = pxe / pe - 1
                    br = np.nan
                    if bc is not None:
                        b0, b1 = bc.asof(d0), bc.asof(d1)
                        if b0 and not np.isnan(b0):
                            br = b1 / b0 - 1
                    rows.append((t, m, tf, dk, wt, xk, md, d0.strftime("%Y-%m-%d"), d1.strftime("%Y-%m-%d"),
                                 round(r, 4), None if np.isnan(br) else round(br, 4), why,
                                 round(float(sg["wt1"][e]), 1)))
    T = pd.DataFrame(rows, columns=["ticker", "market", "tf", "dot", "wait", "exit", "mode", "entry", "exit_date", "ret",
                                    "bench", "why", "wt_entry"])
    T.to_csv(TRADES, index=False, compression="gzip")
    log(f"✅ {TRADES}: {len(T)} operaciones")
    summary(T)


def summary(T):
    T = T.copy()
    T["r"] = T["ret"].clip(-0.95, 10)
    T["ex"] = T["r"] - T["bench"].clip(-0.95, 10)
    T["days"] = (pd.to_datetime(T["exit_date"]) - pd.to_datetime(T["entry"])).dt.days
    T["y"] = T["entry"].str[:4]
    out = []
    for key, g in T.groupby(["market", "tf", "dot", "wait", "exit", "mode"]):
        if len(g) < 15:
            continue
        yy = g.groupby("y")["ex"].mean()
        out.append({"market": key[0], "tf": key[1], "dot": key[2], "wait": int(key[3]), "exit": key[4], "mode": key[5],
                    "n": int(len(g)), "mean": round(float(g["r"].mean()), 4), "median": round(float(g["r"].median()), 4),
                    "win": round(float((g["r"] > 0).mean()), 3), "p2x": round(float((g["r"] > 1).mean()), 3),
                    "crash": round(float((g["r"] < -0.5).mean()), 3), "days": int(g["days"].mean()),
                    "vs_bench": round(float(g["ex"].mean()), 4), "beat": round(float((g["ex"] > 0).mean()), 3),
                    "years_pos": f"{int((yy > 0).sum())}/{len(yy)}",
                    "open": round(float((g["why"] == "abierta").mean()), 3)})
    out.sort(key=lambda r: (r["market"], -r["vs_bench"]))
    with open(OUT, "w") as fh:
        json.dump({"generated": time.strftime("%Y-%m-%d %H:%M"), "results": out}, fh, ensure_ascii=False, indent=1)
    log(f"✅ {OUT}")
    for m in BENCH:
        rs = [r for r in out if r["market"] == m][:6]
        log(f"\n── {m} (mejores 6 por exceso frente a {BENCH[m]}) ──")
        for r in rs:
            log(f"{r['tf']} punto:{r['dot']:3} ASH:{r['mode']:5} espera:{r['wait']:2} salida:{r['exit']:8} n={r['n']:5} media={r['mean']:+7.1%} "
                f"mediana={r['median']:+7.1%} gana={r['win']:.0%} x2={r['p2x']:.0%} <-50%={r['crash']:.0%} días={r['days']} "
                f"vs índice={r['vs_bench']:+7.1%} años+={r['years_pos']}")


if __name__ == "__main__":
    run()
