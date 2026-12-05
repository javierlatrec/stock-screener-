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
import zlib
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


def money_flow(g, period=60, mult=150):
    """Área de flujo de dinero del Cipher B (VuManChu): media de ((cierre-apertura)/(máx-mín))·150."""
    rng = (g["h"] - g["l"]).replace(0, np.nan)
    return (((g["c"] - g["o"]) / rng) * mult).rolling(period, min_periods=20).mean() - 2.5


def to_weekly(wk_index, m_dates, m_vals, event=False):
    """Pasa una serie mensual (meses CERRADOS) a las velas semanales."""
    s = pd.Series(m_vals, index=m_dates)
    if not event:
        return s.reindex(wk_index, method="ffill").fillna(False).values.astype(bool)
    out = np.zeros(len(wk_index), dtype=bool)
    for d in s.index[s.values.astype(bool)]:
        k = wk_index.searchsorted(d)
        if k < len(out):
            out[k] = True
    return out


def simulate_mtf(sw, bull_m, mdiv_w, mf, use_mf, exitk, wait=4):
    """Tendencia: ASH mensual en compradores. Entrada: punto verde SEMANAL en sobreventa
    (+ flujo de dinero > 0 si use_mf) en las 'wait' semanas siguientes. Salida según exitk."""
    dot, c, n = sw["dot_os"], sw["c"], len(sw["c"])
    w_bear = ~sw["bull"]
    out, i, last_dot = [], 1, -10 ** 9
    while i < n:
        if dot[i]:
            last_dot = i
        ok = bull_m[i] and i - last_dot <= wait and (not use_mf or mf[i] > 0)
        if ok and not np.isnan(c[i]):
            e, pe, j, px, why = i, c[i], i + 1, None, "abierta"
            last_wdiv = -10 ** 9
            while j < n:
                if sw["div"][j]:
                    last_wdiv = j
                if exitk == "wdiv" and sw["div"][j]:
                    px, why = c[j], "div semanal"
                    break
                if exitk == "wdiv_ash" and ((j - last_wdiv <= 4 and w_bear[j]) or mdiv_w[j]):
                    px, why = c[j], "div semanal + ASH" if j - last_wdiv <= 4 else "div mensual"
                    break
                if exitk == "mdiv" and mdiv_w[j]:
                    px, why = c[j], "div mensual"
                    break
                j += 1
            if px is None:
                j, px = n - 1, c[n - 1]
            out.append((e, j, pe, px, why))
            i, last_dot = j + 1, -10 ** 9
            continue
        i += 1
    return out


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
                    res[t] = x[["Open", "High", "Low", "Close"]].astype(float)
            except Exception:
                pass
        if (k0 // 80) % 10 == 0:
            log(f"   {k0 + len(b)}/{len(tickers)} · con datos {len(res)}")
        time.sleep(2)
    return res


def htf(df, rule):
    g = pd.DataFrame({"o": df["Open"].resample(rule).first(), "h": df["High"].resample(rule).max(),
                      "l": df["Low"].resample(rule).min(), "c": df["Close"].resample(rule).last()}).dropna()
    return g.iloc[:-1] if len(g) and g.index[-1] > df.index[-1] else g  # quita la vela en curso


def run():
    import universe_ext
    u = universe_ext.load()
    u = u[u["market"].isin(BENCH.keys())]
    if os.environ.get("QUICK", "1") == "1":
        # versión rápida: ~350 valores representativos (unos 10 minutos)
        full = pd.read_csv(os.path.join("data", "universe_full.csv"), keep_default_na=False, na_values=[""])
        big = full.sort_values("market_cap", ascending=False)["ticker"].astype(str).head(200).tolist()
        prof = pd.read_csv(os.path.join("data", "profiles.csv"), keep_default_na=False, na_values=[""])
        mid = prof[prof["market_cap"].between(3e8, 1e10)]["ticker"].astype(str)
        mid = sorted(mid, key=lambda t: zlib.crc32(t.encode()))[:100]
        keep = set(big) | set(mid)
        u = u[(u["market"] != "Acciones") | u["ticker"].astype(str).isin(keep)]
        u = pd.concat([u[u["market"] != "Cripto"], u[u["market"] == "Cripto"].head(30)])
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
        sigs = {}
        for tf, rule in TFS.items():
            g = htf(df, rule)
            if len(g) < (60 if tf == "W" else 30):
                continue
            sg = signals(g)
            sigs[tf] = (g, sg)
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
                    rows.append((t, m, f"{tf}|{dk}|{md}|w{wt}|{xk}", d0.strftime("%Y-%m-%d"), d1.strftime("%Y-%m-%d"),
                                 round(r, 4), None if np.isnan(br) else round(br, 4), why,
                                 round(float(sg["wt1"][e]), 1)))
        if "W" in sigs and "M" in sigs:
            gw, sw = sigs["W"]
            gm, sm = sigs["M"]
            bull_m = to_weekly(gw.index, gm.index, sm["bull"])
            mdiv_w = to_weekly(gw.index, gm.index, sm["div"], event=True)
            mf = money_flow(gw).values
            bc = bench_c.get(m)
            for use_mf, xk in itertools.product([False, True], ["wdiv", "wdiv_ash", "mdiv"]):
                for e, j, pe, pxe, why in simulate_mtf(sw, bull_m, mdiv_w, mf, use_mf, xk):
                    d0, d1 = sw["dates"][e], sw["dates"][j]
                    br = np.nan
                    if bc is not None:
                        b0, b1 = bc.asof(d0), bc.asof(d1)
                        if b0 and not np.isnan(b0):
                            br = b1 / b0 - 1
                    rows.append((t, m, f"MTF|{'flujo' if use_mf else 'sinflujo'}|{xk}", d0.strftime("%Y-%m-%d"),
                                 d1.strftime("%Y-%m-%d"), round(pxe / pe - 1, 4), None if np.isnan(br) else round(br, 4),
                                 why, round(float(sw["wt1"][e]), 1)))
    T = pd.DataFrame(rows, columns=["ticker", "market", "strat", "entry", "exit_date", "ret",
                                    "bench", "why", "wt_entry"])
    T.to_csv(TRADES, index=False, compression="gzip")
    log(f"✅ {TRADES}: {len(T)} operaciones")
    summary(T)


def summary(T):
    T = T.copy()
    T["r"] = T["ret"].clip(-0.95, 10)
    T["ex"] = T["r"] - T["bench"].clip(-0.95, 10)
    T["days"] = (pd.to_datetime(T["exit_date"]) - pd.to_datetime(T["entry"])).dt.days.clip(lower=1)
    T["y"] = T["entry"].str[:4]
    # Acciones de EE.UU.: repetir cada estrategia solo con empresas de NEGOCIO SANO en la fecha de entrada
    # (ventas +10% interanual, márgenes mejorando, caja > 1,5 años; datos SEC publicados antes de entrar)
    try:
        import rockets_research as RR
        if os.path.exists(RR.FUND):
            ff = RR.fund_features().sort_values("filed")
            us = T[T["market"] == "Acciones"].copy()
            us["ed"] = pd.to_datetime(us["entry"])
            us = pd.merge_asof(us.sort_values("ed"), ff.rename(columns={"filed": "avail"})[
                ["ticker", "avail", "rev_yoy", "gm_chg", "nm_chg", "runway_y"]], left_on="ed", right_on="avail",
                by="ticker", direction="backward", tolerance=pd.Timedelta(days=200))
            sano = (us["rev_yoy"] > 0.10) & ((us["gm_chg"] > 0) | (us["nm_chg"] > 0.05)) & (us["runway_y"] > 1.5)
            extra = us[sano][T.columns].copy()
            extra["strat"] = extra["strat"] + "+negocio"
            T = pd.concat([T, extra], ignore_index=True)
            log(f"Filtro de negocio: {len(extra)} operaciones de EE.UU. con negocio sano")
    except Exception as e:
        log(f"⚠️ filtro de negocio no disponible: {e}")
    out = []
    T2 = pd.concat([T, T.assign(market="TODOS")])
    for (mkt, st), g in T2.groupby(["market", "strat"]):
        if len(g) < 15:
            continue
        yy = g.groupby("y")["ex"].mean()
        out.append({"market": mkt, "strat": st, "n": int(len(g)), "mean": round(float(g["r"].mean()), 4),
                    "median": round(float(g["r"].median()), 4), "win": round(float((g["r"] > 0).mean()), 3),
                    "p2x": round(float((g["r"] > 1).mean()), 3), "crash": round(float((g["r"] < -0.5).mean()), 3),
                    "days": int(g["days"].mean()), "vs_bench": round(float(g["ex"].mean()), 4),
                    "beat": round(float((g["ex"] > 0).mean()), 3), "years_pos": f"{int((yy > 0).sum())}/{len(yy)}",
                    "per_year": round(float(g["ex"].sum() / max(g["days"].sum() / 365, 1e-9) / max(g["ticker"].nunique(), 1)), 4),
                    "open": round(float((g["why"] == "abierta").mean()), 3)})
    out.sort(key=lambda r: (r["market"], -r["vs_bench"]))
    with open(OUT, "w") as fh:
        json.dump({"generated": time.strftime("%Y-%m-%d %H:%M"), "results": out}, fh, ensure_ascii=False, indent=1)
    log(f"✅ {OUT}")
    show = ["M|any|state|w12|div", "M|any|cross|w6|div", "MTF|sinflujo|wdiv", "MTF|sinflujo|wdiv_ash", "MTF|sinflujo|mdiv",
            "MTF|flujo|mdiv", "M|any|cross|w6|div+negocio", "M|any|state|w12|div+negocio", "MTF|sinflujo|mdiv+negocio",
            "MTF|sinflujo|wdiv_ash+negocio", "MTF|sinflujo|wdiv+negocio"]
    for m in ["TODOS"] + list(BENCH):
        log(f"\n── {m} ──")
        rs = [r for r in out if r["market"] == m]
        best = rs[:8]
        for r in [x for x in rs if x["strat"] in show] + [x for x in best if x["strat"] not in show]:
            log(f"{r['strat']:24} n={r['n']:5} media={r['mean']:+7.1%} mediana={r['median']:+7.1%} gana={r['win']:.0%} "
                f"x2={r['p2x']:.0%} <-50%={r['crash']:.0%} días={r['days']:4} vs índice={r['vs_bench']:+7.1%} "
                f"le gana={r['beat']:.0%} años+={r['years_pos']}")

if __name__ == "__main__":
    run()
