"""
entries_exits.py — ¿Qué indicador da mejores ENTRADAS y SALIDAS?
================================================================
Usa las candidatas de la investigación de cohetes (rk_fund + rk_tech) y simula con precios diarios
varias formas de entrar y de salir. Así se ve qué indicador mejora de verdad la operación frente a
"comprar y aguantar 12 meses".

Entradas (desde el fin de mes en que salta la regla; si no se da en 60 días, no se entra):
  E0 directa · E1 ruptura de máximos de 20 días · E2 retroceso a la media de 20 (en tendencia)
  E3 RSI vuelve por encima de 50 tras bajar de 45 · E4 cruce MACD al alza
Salidas (máximo 12 meses):
  X0 aguantar 12 m · X1 stop fijo −20 % · X2 trailing 25 % · X3 chandelier 3×ATR · X4 cierre bajo la media de 50
  X5 Supertrend (10, 3) · X6 cierre bajo la media de 200 · X7 vender la mitad en +100 % y trailing 25 % el resto
  X8 RSI > 80 o trailing 25 %
Indicadores personalizados (los de tu TradingView):
  E5/X9 Absolute Strength Histogram semanal (compradores cruzan a vendedores) · E7/X11 ASH mensual
  E6/X10 OBV sobre su media de 20 semanas con CMF positivo (tu CB_Acum) · X12 ASH semanal o trailing 30 %
Las salidas aguantan hasta 2 años (X0, 12 meses fijos, es la referencia).

Uso: python entries_exits.py "<nombre de regla>"   (por defecto C3: ventas +25% acelerando, márgenes mejorando, caja suficiente y despegando)
"""

import json
import os
import sys
import time

import numpy as np
import pandas as pd

import rockets_research as RR

OUT = os.path.join("data", "entries_exits.json")
MAX_HOLD = 504   # hasta 2 años: los cohetes de verdad duran más de 12 meses (salvo X0)
WAIT = 60


def setups(p, rule):
    u = p[p["mcap"].between(3e8, 1e10) & (p["price"] >= 2) & (p["dvol20"] >= 1e6)].copy()
    turn = (u["dist200"] > 0) & (u["slope200"] > -0.02) & (u["mom3"] > 0.2)
    accel = (u["rev_yoy"] > 0.25) & (u["rev_accel"] > 0)
    margin = (u["gm_chg"] > 0) | (u["nm_chg"] > 0.05)
    cash = (u["runway_y"] > 1.5) & (u["dil"].fillna(0) < 0.25)
    R = {"C1": accel & turn, "C2": accel & margin & turn, "T2": turn, "F2": accel,
         "C3": accel & margin & cash & turn, "C3S": accel & margin & cash & turn & (u["mcap"] < 2e9),
         "C4": (u["dd3y"] < -0.5) & accel & margin & turn}
    x = u[R.get(rule, R["C3"])].sort_values("date")
    ev, last = [], {}
    for t, d in zip(x["ticker"], x["date"]):
        if t in last and (d - last[t]).days < 180:
            continue
        last[t] = d
        ev.append((t, d))
    return ev


def _atr(h, l, c, n=22):
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()


def _supertrend(h, l, c, n=10, k=3):
    atr = _atr(h, l, c, n)
    mid = (h + l) / 2
    up, dn = (mid + k * atr).values, (mid - k * atr).values
    cl = c.values
    trend = np.ones(len(c))
    fu, fd = up.copy(), dn.copy()
    start = int(np.argmax(~np.isnan(up))) + 1 if np.isnan(up).any() else 1
    for i in range(start, len(c)):
        fu[i] = up[i] if (up[i] < fu[i - 1] or cl[i - 1] > fu[i - 1]) else fu[i - 1]
        fd[i] = dn[i] if (dn[i] > fd[i - 1] or cl[i - 1] < fd[i - 1]) else fd[i - 1]
        trend[i] = 1 if cl[i] > fu[i - 1] else (-1 if cl[i] < fd[i - 1] else trend[i - 1])
    return pd.Series(trend, c.index)


def indicators(df):
    c, h, l = df["Close"], df["High"], df["Low"]
    d = pd.DataFrame(index=df.index)
    d["c"], d["h"], d["l"] = c, h, l
    d["ema20"] = c.ewm(span=20, adjust=False).mean()
    d["ma50"], d["ma200"] = c.rolling(50).mean(), c.rolling(200).mean()
    d["hi20"] = c.rolling(20).max().shift(1)
    d["atr"] = _atr(h, l, c)
    d["rsi"] = RR._rsi(c)
    m = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    d["macd"], d["sig"] = m, m.ewm(span=9, adjust=False).mean()
    d["st"] = _supertrend(h, l, c)
    v = df["Volume"].fillna(0)
    for tag, rule in (("w", "W-FRI"), ("m", "ME")):
        g = pd.DataFrame({"c": c.resample(rule).last(), "h": h.resample(rule).max(), "l": l.resample(rule).min(),
                          "v": v.resample(rule).sum()}).dropna()
        bulls, bears = ash(g["c"])
        d[f"ash_{tag}"] = (bulls - bears).reindex(d.index, method="ffill")
        if tag == "w":
            obv = (np.sign(g["c"].diff()).fillna(0) * g["v"]).cumsum()
            mfm = ((g["c"] - g["l"]) - (g["h"] - g["c"])) / (g["h"] - g["l"]).replace(0, np.nan)
            cmf = (mfm * g["v"]).rolling(20).sum() / g["v"].rolling(20).sum().replace(0, np.nan)
            d["obv_up"] = ((obv > obv.rolling(20).mean()) & (cmf > 0)).astype(float).reindex(d.index, method="ffill")
            d["obv_dn"] = ((obv < obv.rolling(20).mean()) & (cmf < 0)).astype(float).reindex(d.index, method="ffill")
    return d


def ash(c, length=9, smooth=3):
    """Absolute Strength Histogram (método RSI): fuerza compradora vs vendedora suavizadas."""
    dc = c.diff()
    bulls = 0.5 * (dc.abs() + dc)
    bears = 0.5 * (dc.abs() - dc)
    b1, b2 = bulls.rolling(length).mean(), bears.rolling(length).mean()
    return b1.rolling(smooth).mean(), b2.rolling(smooth).mean()


def entry_index(d, i0, kind):
    end = min(i0 + (WAIT * 2 if kind in ("E5", "E6", "E7") else WAIT), len(d) - 2)
    if kind == "E0":
        return i0 + 1 if i0 + 1 < len(d) else None
    dipped = False
    for i in range(i0 + 1, end + 1):
        r = d.iloc[i]
        if kind == "E1" and r.c > r.hi20:
            return i
        if kind == "E2" and r.l <= r.ema20 and r.c > r.ma50:
            return i
        if kind == "E3":
            if r.rsi < 45:
                dipped = True
            elif dipped and r.rsi > 50:
                return i
        if kind == "E4" and r.macd > r.sig and d.iloc[i - 1].macd <= d.iloc[i - 1].sig:
            return i
        p = d.iloc[i - 1]
        if kind == "E5" and r.ash_w > 0 and not p.ash_w > 0:
            return i
        if kind == "E6" and r.obv_up == 1 and p.obv_up != 1:
            return i
        if kind == "E7" and r.ash_m > 0 and not p.ash_m > 0:
            return i
    return None


def exit_return(d, ie, kind):
    p0 = d.c.iloc[ie]
    last = min(ie + (252 if kind == "X0" else MAX_HOLD), len(d) - 1)
    hi = p0
    stop_ch = p0 - 3 * d.atr.iloc[ie]
    half = None
    for i in range(ie + 1, last + 1):
        r = d.iloc[i]
        hi = max(hi, r.c)
        if kind == "X1" and r.c <= p0 * 0.8:
            return r.c / p0 - 1, i - ie
        if kind in ("X2", "X8") and r.c <= hi * 0.75:
            return r.c / p0 - 1, i - ie
        if kind == "X8" and r.rsi > 80:
            return r.c / p0 - 1, i - ie
        if kind == "X3":
            stop_ch = max(stop_ch, hi - 3 * r.atr) if not np.isnan(r.atr) else stop_ch
            if r.c < stop_ch:
                return r.c / p0 - 1, i - ie
        if kind == "X4" and i - ie >= 20 and r.c < r.ma50:
            return r.c / p0 - 1, i - ie
        if kind == "X5" and r.st < 0 and d.st.iloc[i - 1] > 0:
            return r.c / p0 - 1, i - ie
        if kind == "X6" and r.c < r.ma200:
            return r.c / p0 - 1, i - ie
        if kind == "X9" and r.ash_w < 0 and not d.ash_w.iloc[i - 1] < 0:
            return r.c / p0 - 1, i - ie
        if kind == "X10" and r.obv_dn == 1:
            return r.c / p0 - 1, i - ie
        if kind == "X11" and r.ash_m < 0 and not d.ash_m.iloc[i - 1] < 0:
            return r.c / p0 - 1, i - ie
        if kind == "X12" and (r.ash_w < 0 and not d.ash_w.iloc[i - 1] < 0 or r.c <= hi * 0.7):
            return r.c / p0 - 1, i - ie
        if kind == "X7":
            if half is None and r.c >= p0 * 2:
                half = r.c / p0 - 1
            if r.c <= hi * 0.75:
                rest = r.c / p0 - 1
                return (rest if half is None else (half + rest) / 2), i - ie
    rest = d.c.iloc[last] / p0 - 1
    return (rest if half is None or kind != "X7" else (half + rest) / 2), last - ie


ENTRIES = ["E0", "E1", "E2", "E3", "E4", "E5", "E6", "E7"]
EXITS = ["X0", "X1", "X2", "X3", "X4", "X5", "X6", "X7", "X8", "X9", "X10", "X11", "X12"]
NAMES = {"E0": "Directa", "E1": "Ruptura 20 días", "E2": "Retroceso a media 20", "E3": "RSI rebota sobre 50",
         "E4": "Cruce MACD", "E5": "ASH semanal al alza", "E6": "OBV+CMF semanal al alza", "E7": "ASH mensual al alza",
         "X9": "ASH semanal a la baja", "X10": "OBV+CMF semanal a la baja", "X11": "ASH mensual a la baja",
         "X12": "ASH semanal o trailing 30%", "X0": "Aguantar 12 m", "X1": "Stop fijo −20%", "X2": "Trailing 25%",
         "X3": "Chandelier 3×ATR", "X4": "Cierre bajo media 50", "X5": "Supertrend", "X6": "Cierre bajo media 200",
         "X7": "Mitad en +100% + trailing", "X8": "RSI>80 o trailing 25%"}


def run(rule="C3"):
    p = RR.panel()
    ev = setups(p, rule)
    print(f"Regla {rule}: {len(ev)} señales (una por empresa cada 6 meses)", flush=True)
    tick = sorted({t for t, _ in ev})
    prices = {}
    import yfinance as yf
    for i in range(0, len(tick), 80):
        b = tick[i:i + 80]
        for k in range(4):
            try:
                data = yf.download([x.replace(".", "-") for x in b], start=RR.START, group_by="ticker", auto_adjust=True,
                                   progress=False, threads=False)
                break
            except Exception:
                time.sleep(20 * (k + 1))
                data = None
        if data is None or data.empty:
            continue
        for t in b:
            try:
                x = (data[t.replace(".", "-")] if isinstance(data.columns, pd.MultiIndex) else data).dropna(subset=["Close"])
                if len(x) > 260:
                    prices[t] = indicators(x)
            except Exception:
                pass
        time.sleep(2)
    print(f"Precios diarios de {len(prices)} empresas", flush=True)
    res = {(e, x): [] for e in ENTRIES for x in EXITS}
    for t, dt in ev:
        d = prices.get(t)
        if d is None:
            continue
        i0 = int(d.index.searchsorted(dt, side="right")) - 1
        if i0 < 200 or i0 + 5 >= len(d):
            continue
        for e in ENTRIES:
            ie = entry_index(d, i0, e)
            if ie is None:
                continue
            for xk in EXITS:
                r, days = exit_return(d, ie, xk)
                res[(e, xk)].append((max(-0.95, min(5, r)), days, d.c.iloc[ie] / d.c.iloc[i0] - 1, dt.year))
    rows = []
    for (e, xk), v in res.items():
        if len(v) < 20:
            continue
        a = np.array([x[0] for x in v])
        days = np.array([x[1] for x in v])
        yrs = pd.Series(a).groupby([x[3] for x in v]).mean()
        rows.append({"entry": e, "exit": xk, "entry_name": NAMES[e], "exit_name": NAMES[xk], "n": len(a),
                     "mean": round(float(a.mean()), 4), "median": round(float(np.median(a)), 4),
                     "win": round(float((a > 0).mean()), 3), "p2x": round(float((a > 1).mean()), 3),
                     "loss30": round(float((a < -0.3).mean()), 3), "days": int(days.mean()),
                     "per_month": round(float(a.mean() / max(days.mean(), 1) * 21), 4),
                     "slip_entry": round(float(np.mean([x[2] for x in v])), 4),
                     "years_pos": f"{int((yrs > 0).sum())}/{len(yrs)}"})
    rows.sort(key=lambda r: -r["mean"])
    with open(OUT, "w") as fh:
        json.dump({"rule": rule, "n_signals": len(ev), "results": rows}, fh, ensure_ascii=False, indent=1)
    print(f"{'entrada':22} {'salida':26} {'n':>5} {'media':>7} {'mediana':>8} {'gana':>5} {'x2':>5} {'<-30%':>6} {'días':>5} {'/mes':>6} años+")
    for r in rows:
        print(f"{r['entry_name']:22} {r['exit_name']:26} {r['n']:5} {r['mean']:+7.1%} {r['median']:+8.1%} {r['win']:5.0%} {r['p2x']:5.0%} {r['loss30']:6.0%} {r['days']:5} {r['per_month']:+6.1%} {r['years_pos']}")


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else "C3")
