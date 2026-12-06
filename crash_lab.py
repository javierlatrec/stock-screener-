"""
crash_lab.py — Caídas fuertes y recuperaciones explosivas: ¿qué gatillo acierta?
===============================================================================
Universos (cada fin de mes, solo con datos de ese momento):
  U1 post-OPV hundida   : < 5 años en bolsa y −70% o más desde su máximo tras salir
  U2 buena retrocedida  : negocio sano (ventas +10%, márgenes mejorando, caja >1,5 años; SEC) y −30% o más desde máx. 3 años
  U3 cualquier hundida  : −50% o más desde máx. 3 años
Gatillos (velas MENSUALES cerradas):
  A  punto verde del Cipher en sobreventa (wt2 ≤ −53)      A2 punto verde con la onda bajo cero
  B  cruce al alza del ASH                                 C  punto verde y el ASH confirma en ≤ 6 meses
  D  recupera la media de 10 meses                         E  rompe el máximo de 6 meses (sale de la base)
  F  OBV en máximo de 12 meses con el precio ≥20% bajo su máximo (acumulación)
  H  MACD mensual cruza al alza bajo cero                  I  RSI vuelve sobre 50 tras estar bajo 35 (≤ 6 meses)
  J  primera vela Heikin-Ashi verde tras 3+ rojas           K  volumen de capitulación (≥3× media) con cierre en la mitad alta
  CD, CE, AE: combinaciones
Resultado de cada señal: máximo y cierre a 12 y 24 meses, y una salida realista (divergencia bajista del Cipher
o ASH a la baja, lo que llegue antes). Se guarda TODO en data/crash_events.csv.gz para seguir afinando.
Uso: QUICK=0 python crash_lab.py
"""
import json
import os
import time

import numpy as np
import pandas as pd

import strategies_lab as L
from ash_lab import ash_lines

OUT = os.path.join("data", "crash_bt.json")
EVENTS = os.path.join("data", "crash_events.csv.gz")
L.START = "2009-06-01"


def log(*a):
    print(*a, flush=True)


def macd(c):
    m = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    return m, m.ewm(span=9, adjust=False).mean()


def heikin(g):
    ha_c = (g["o"] + g["h"] + g["l"] + g["c"]) / 4
    ha_o = ha_c.copy()
    for i in range(1, len(g)):
        ha_o.iloc[i] = (ha_o.iloc[i - 1] + ha_c.iloc[i - 1]) / 2
    return ha_c > ha_o


def features(t, df):
    g = L.bars(df, "ME")
    if len(g) < 24:
        return None
    c, h, l, v = g["c"], g["h"], g["l"], g["v"]
    out = pd.DataFrame(index=g.index)
    out["c"] = c
    # universos
    first = df.index[0]
    age_m = ((g.index - first).days / 30.44).astype(int)
    ipo = first > pd.Timestamp("2010-06-30")
    peak_ipo = h.cummax()
    out["age_m"] = age_m
    out["dd_ipo"] = c / peak_ipo - 1
    out["u1"] = ipo & (age_m <= 60) & (out["dd_ipo"] <= -0.70)
    out["dd3y"] = c / h.rolling(36, min_periods=12).max() - 1
    out["dvol"] = (c * v) / 21
    # indicadores
    wt1, wt2 = L.wavetrend(g)
    dot = (wt1 > wt2) & (wt1.shift() <= wt2.shift())
    out["A"] = dot & (wt2 <= -53)
    out["A2"] = dot & (wt1 < 0)
    b, s = ash_lines(c)
    ash_up = (b > s) & (b.shift() <= s.shift())
    ash_dn = (b < s) & (b.shift() >= s.shift())
    out["B"] = ash_up
    recent_dot = pd.Series(L.recent(out["A"].values, 6), index=g.index)
    out["C"] = recent_dot & ((b > s) & ~((b > s).shift(1, fill_value=False) & recent_dot.shift(1, fill_value=False)))
    ma10 = L.sma(c, 10)
    out["D"] = (c > ma10) & (c.shift() <= ma10.shift())
    out["E"] = c > h.rolling(6).max().shift()
    o = L.obv(g)
    out["F"] = (o >= o.rolling(12, min_periods=12).max()) & (c <= 0.8 * h.rolling(12).max())
    m_, sg = macd(c)
    out["H"] = (m_ > sg) & (m_.shift() <= sg.shift()) & (m_ < 0)
    r = L.rsi(c, 14)
    out["I"] = pd.Series(L.recent((r < 35).values, 6), index=g.index) & (r > 50) & (r.shift() <= 50)
    hg = heikin(g)
    out["J"] = hg & (~hg.shift(1, fill_value=True)) & (~hg.shift(2, fill_value=True)) & (~hg.shift(3, fill_value=True))
    out["K"] = (v >= 3 * v.rolling(12).mean().shift()) & (c >= (h + l) / 2)
    out["CD"] = out["C"] & (c > ma10)
    out["CE"] = out["C"] & pd.Series(L.recent(out["E"].values, 2), index=g.index)
    out["AE"] = pd.Series(L.recent(out["A"].values, 6), index=g.index) & out["E"]
    # resultados (sin mirar el futuro al decidir; solo para medir)
    fut_max = lambda n: h[::-1].rolling(n, min_periods=1).max()[::-1].shift(-1)
    out["max12"] = fut_max(12) / c - 1
    out["max24"] = fut_max(24) / c - 1
    out["r12"] = c.shift(-12) / c - 1
    out["r24"] = c.shift(-24) / c - 1
    out["min24"] = l[::-1].rolling(24, min_periods=1).min()[::-1].shift(-1) / c - 1
    # salida realista: divergencia bajista del Cipher o ASH a la baja (mensual)
    ex = L.bear_div(wt1, h) | ash_dn.values
    idx = np.arange(len(g))
    nxt = np.full(len(g), -1)
    last = -1
    for i in range(len(g) - 1, -1, -1):
        nxt[i] = last
        if ex[i]:
            last = i
    ex_i = np.where(nxt >= 0, nxt, len(g) - 1)
    out["r_exit"] = c.values[ex_i] / c.values - 1
    out["m_exit"] = ex_i - idx
    out["exit_open"] = nxt < 0
    out["ticker"] = t
    return out


TRIG = ["A", "A2", "B", "C", "D", "E", "F", "H", "I", "J", "K", "CD", "CE", "AE"]


def run():
    mk = L.universe()
    tick = sorted(t for t, m in mk.items() if m == "Acciones")
    log(f"Descargando {len(tick)} acciones de EE.UU.…")
    px = L.load_prices(tick + ["SPY"])
    log(f"Con precios: {len(px)}")
    parts = [f for t, df in px.items() if t != "SPY" for f in [features(t, df)] if f is not None]
    P = pd.concat(parts).reset_index().rename(columns={"index": "date", "Date": "date"})
    P = P.rename(columns={P.columns[0]: "date"})
    # amplitud del mercado (euforia / pánico)
    above = P.assign(a=P["c"] > P.groupby("ticker")["c"].transform(lambda s: s.rolling(10).mean())).groupby("date")["a"].mean()
    P["breadth"] = P["date"].map(above)
    # negocio sano (SEC)
    try:
        import rockets_research as RR
        ff = RR.fund_features().sort_values("filed")
        P = pd.merge_asof(P.sort_values("date"), ff.rename(columns={"filed": "avail"})[
            ["ticker", "avail", "rev_yoy", "gm_chg", "nm_chg", "runway_y", "shares"]],
            left_on="date", right_on="avail", by="ticker", direction="backward", tolerance=pd.Timedelta(days=200))
        P["sano"] = (P["rev_yoy"] > 0.10) & ((P["gm_chg"] > 0) | (P["nm_chg"] > 0.05)) & (P["runway_y"] > 1.5)
    except Exception as e:
        log(f"⚠️ sin datos de negocio: {e}")
        P["sano"] = False
    P["u2"] = P["sano"] & (P["dd3y"] <= -0.30)
    P["u3"] = P["dd3y"] <= -0.50
    P = P[(P["c"] >= 1) & (P["dvol"] >= 5e5)]
    keep = ["date", "ticker", "c", "age_m", "dd_ipo", "dd3y", "breadth", "sano", "u1", "u2", "u3"] + TRIG + \
           ["max12", "max24", "r12", "r24", "min24", "r_exit", "m_exit", "exit_open", "rev_yoy", "nm_chg", "runway_y"]
    E = P[(P["u1"] | P["u2"] | P["u3"])][[k for k in keep if k in P.columns]]
    E.to_csv(EVENTS, index=False, compression="gzip", float_format="%.4g")
    log(f"✅ {EVENTS}: {len(E)} meses-acción en algún universo")
    summary(E)


def summary(E):
    E = E[E["r24"].notna() | E["max24"].notna()].copy()
    E["y"] = pd.to_datetime(E["date"]).dt.year
    res = []
    for u, name in (("u1", "Post-OPV hundida"), ("u2", "Buena retrocedida"), ("u3", "Cualquier hundida")):
        U = E[E[u].astype(bool)]
        if U.empty:
            continue
        log(f"\n══ {name} ══  ({U['ticker'].nunique()} empresas)")
        rows = [("Cualquier mes (referencia)", U)]
        for t in TRIG:
            x = U[U[t].astype(bool)].sort_values("date")
            # una señal por empresa cada 12 meses
            x = x[x.groupby("ticker")["date"].transform(lambda d: pd.to_datetime(d).diff().dt.days.fillna(9999)) > 365]
            rows.append((t, x))
            xs = x[x["breadth"] <= 0.65]
            rows.append((t + " sin euforia", xs))
        base_y = U.groupby("y")["r24"].mean()
        for lbl, x in rows:
            if len(x) < 15:
                continue
            r24 = x["r24"].clip(-0.95, 10)
            yy = x.groupby("y")["r24"].apply(lambda s: s.clip(-0.95, 10).mean()) - base_y
            d = {"universe": name, "trigger": lbl, "n": int(len(x)), "x3": round(float((x["max24"] >= 2).mean()), 3),
                 "x5": round(float((x["max24"] >= 4).mean()), 3), "hunde": round(float((x["min24"] <= -0.5).mean()), 3),
                 "r24_media": round(float(r24.mean()), 3), "r24_mediana": round(float(x["r24"].median()), 3),
                 "salida_media": round(float(x["r_exit"].clip(-0.95, 10).mean()), 3),
                 "salida_mediana": round(float(x["r_exit"].median()), 3), "meses": round(float(x["m_exit"].mean()), 1),
                 "años+": f"{int((yy.dropna() > 0).sum())}/{int(yy.notna().sum())}"}
            res.append(d)
            log(f"{lbl:28} n={d['n']:5} ×3={d['x3']:5.0%} ×5={d['x5']:5.0%} se hunde -50%={d['hunde']:4.0%} | "
                f"24m media {d['r24_media']:+6.0%} mediana {d['r24_mediana']:+6.0%} | con salida {d['salida_media']:+6.0%} "
                f"(mediana {d['salida_mediana']:+5.0%}, {d['meses']} meses) | años+ {d['años+']}")
        best = U[U["C"].astype(bool)].sort_values("max24", ascending=False).drop_duplicates("ticker").head(15)
        log("  Mejores con gatillo C: " + ", ".join(f"{r.ticker} {str(r.date)[:7]} ×{1 + r.max24:.1f}" for r in best.itertuples()))
    with open(OUT, "w") as fh:
        json.dump({"generated": time.strftime("%Y-%m-%d %H:%M"), "results": res}, fh, ensure_ascii=False, indent=1)
    log(f"✅ {OUT}")


if __name__ == "__main__":
    run()
