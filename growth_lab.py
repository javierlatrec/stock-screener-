"""
growth_lab.py — Estrategias de "acciones líderes" en DIARIO
===========================================================
A) MINERVINI (Trend Template + base estrecha / VCP + ruptura con volumen + fuerza relativa)
   Trend Template: precio > MA50 > MA150 > MA200, MA200 subiendo 1 mes, precio ≥ 1,3× mínimo 52s y ≥ 0,75× máximo 52s.
   Base: rango de 40 días ≤ 30%, últimos 10 días ≤ 12%, volumen secándose (media 10 < media 50).
   Ruptura: cierre por encima del máximo de los 40 días previos con volumen ≥ 1,4× la media de 50.
   Fuerza relativa (RS): percentil semanal entre todas las acciones de 0,4·r3m + 0,2·r6m + 0,2·r9m + 0,2·r12m.
   Gestión: stop −8%; a +20% el stop pasa a la entrada; salida al cerrar bajo la MA50 (o 12 meses).
B) SUBIDA TRAS RESULTADOS (PEAD aproximado): hueco al alza ≥ 5% con volumen ≥ 3× en acción sana
   (sobre la MA200, a ≤ 25% de máximos); compra al cierre; se mide a 20, 60, 120 y 250 sesiones.
   Se compara con un día cualquiera de acciones sanas.
Se cruza con el negocio (ventas, margen) y se simula una cartera de 10 posiciones.
Uso: QUICK=0 python growth_lab.py · TEST=1 (datos falsos)
"""
import json
import os
import time
import zlib

import numpy as np
import pandas as pd

import indicator_lab as IL
import strategies_lab as L

L.START = "2009-01-01"
OUT = os.path.join("data", "growth_bt.json")


def log(*a):
    print(*a, flush=True)


def per_ticker(t, df):
    c, h, l, o, v = df["Close"], df["High"], df["Low"], df["Open"], df["Volume"]
    n = len(c)
    if n < 300:
        return None, None, None
    dvol = (c * v).rolling(20).mean()
    ma50, ma150, ma200 = c.rolling(50).mean(), c.rolling(150).mean(), c.rolling(200).mean()
    lo52, hi52 = l.rolling(252, min_periods=200).min(), h.rolling(252, min_periods=200).max()
    tt = (c > ma50) & (ma50 > ma150) & (ma150 > ma200) & (ma200 > ma200.shift(21)) & (c >= 1.3 * lo52) & (c >= 0.75 * hi52)
    hi40 = h.rolling(40).max().shift()
    lo40 = l.rolling(40).min().shift()
    rng40 = hi40 / lo40 - 1
    rng10 = h.rolling(10).max().shift() / l.rolling(10).min().shift() - 1
    v50, v10 = v.rolling(50).mean().shift(), v.rolling(10).mean().shift()
    base = (rng40 <= 0.30) & (rng10 <= 0.12) & (v10 < v50)
    brk = (c > hi40) & (c.shift() <= hi40.shift()) & (v >= 1.4 * v50)
    ok = (c >= 5) & (dvol >= 5e6)
    rs_raw = 0.4 * (c / c.shift(63) - 1) + 0.2 * (c / c.shift(126) - 1) + 0.2 * (c / c.shift(189) - 1) + 0.2 * (c / c.shift(252) - 1)
    wk = rs_raw.resample("W-FRI").last().dropna()
    # ── A) Minervini: simular cada operación
    cv, lv, m50 = c.values, l.values, ma50.values
    trades = []
    for flag, kind in ((tt & base & brk & ok, "vcp"), (tt & brk & ok, "tt_rompe")):
        idx = np.where(flag.values)[0]
        last_exit = -1
        for i in idx:
            if i <= last_exit or i + 5 >= n:
                continue
            e = cv[i]
            stop = e * 0.92
            j = i + 1
            ex = None
            while j < n and j - i <= 252:
                if lv[j] <= stop:
                    ex = (min(stop, cv[j]) if cv[j] < stop else stop, "stop")
                    break
                if cv[j] >= e * 1.2:
                    stop = max(stop, e)               # ya ganó un 20%: no se permite perder
                if stop >= e and cv[j] < m50[j]:      # en ganancias, sale al perder la MA50
                    ex = (cv[j], "MA50")
                    break
                j += 1
            if ex is None:
                j = min(j, n - 1)
                ex = (cv[j], "fin" if j < n - 1 else "abierta")
            r = ex[0] / e - 1
            r6 = cv[i + 126] / e - 1 if i + 126 < n else np.nan
            mx = h.values[i + 1:min(i + 253, n)].max() / e - 1 if i + 1 < n else np.nan
            trades.append((t, kind, c.index[i], e, r, j - i, ex[1], r6, mx, float(rs_raw.iloc[i]) if not np.isnan(rs_raw.iloc[i]) else np.nan))
            last_exit = j
    # ── B) Hueco tras resultados
    gap = o / c.shift() - 1
    vr = v / v50
    sano = (c > ma200) & (c >= 0.75 * hi52) & ok
    pead = (gap >= 0.05) & (vr >= 3) & (c >= o) & sano
    rnd = pd.Series(np.random.default_rng(zlib.crc32(t.encode())).random(n) < 0.01, index=c.index) & sano
    ev = []
    for flag, kind in ((pead, "hueco"), (rnd, "azar")):
        for i in np.where(flag.values)[0]:
            row = [t, kind, c.index[i], gap.iloc[i], vr.iloc[i]]
            for k in (20, 60, 120, 250):
                row.append(cv[i + k] / cv[i] - 1 if i + k < n else np.nan)
            row.append(bool(c.iloc[i] >= hi52.iloc[i] * 0.98))
            ev.append(row)
    return trades, ev, wk


def fake():
    rng = np.random.default_rng(9)
    idx = pd.bdate_range("2009-01-01", "2026-11-30")
    out = {}
    for k in range(30):
        r = rng.normal(0.0006, 0.022, len(idx))
        r[rng.random(len(idx)) < 0.004] += 0.08
        c = 30 * np.exp(np.cumsum(r))
        o = c / (1 + r) * (1 + np.where(r > 0.06, r * 0.8, 0))
        out[f"G{k}"] = pd.DataFrame({"Open": o, "High": np.maximum(o, c) * 1.01, "Low": np.minimum(o, c) * 0.99,
                                     "Close": c, "Volume": rng.integers(1e6, 3e6, len(idx)) * (1 + 5 * (r > 0.06))}, index=idx)
    return out


def portfolio(T, slots=10, cost=0.002):
    """Cartera: hasta `slots` posiciones iguales, entran por orden de fecha (y RS), sin repetir valor abierto."""
    T = T.sort_values(["date", "rs_pct"], ascending=[True, False])
    T["exit_date"] = T["date"] + pd.to_timedelta(T["dias"] * 1.45, unit="D")
    open_pos, closed = [], []
    for r in T.itertuples():
        still = []
        for p in open_pos:
            (still if p[1] > r.date else closed).append(p)
        open_pos = still
        if len(open_pos) >= slots or any(p[0] == r.ticker for p in open_pos):
            continue
        open_pos.append((r.ticker, r.exit_date, r.r - cost, r.date))
    closed += open_pos
    if not closed:
        return None
    C = pd.DataFrame(closed, columns=["ticker", "exit", "r", "entry"])
    # rentabilidad anual aproximada: cada posición pesa 1/slots del capital
    C["y"] = pd.to_datetime(C["exit"]).dt.year
    yr = C.groupby("y")["r"].sum() / slots
    eq = (1 + yr).cumprod()
    cagr = eq.iloc[-1] ** (1 / len(yr)) - 1 if len(yr) else np.nan
    return {"cagr": float(cagr), "anos": f"{int((yr > 0).sum())}/{len(yr)}", "por_ano": {int(k): round(float(v), 3) for k, v in yr.items()},
            "ops": len(C)}


def run():
    test = os.environ.get("TEST") == "1"
    if test:
        batches = [None]
    else:
        mk = L.universe()
        tick = sorted(t for t, m in mk.items() if m == "Acciones")
        log(f"Acciones de EE.UU.: {len(tick)}")
        batches = [tick[i:i + 80] for i in range(0, len(tick), 80)]
    TR, EV, WK = [], [], {}
    t0 = time.time()
    for bi, b in enumerate(batches):
        px = fake() if b is None else L.load_prices(b)
        for t, df in px.items():
            try:
                tr, ev, wk = per_ticker(t, df)
                if tr is None:
                    continue
                TR += tr
                EV += ev
                WK[t] = wk
            except Exception as e:
                log(f"   ⚠️ {t}: {str(e)[:100]}")
        if bi % 10 == 0:
            log(f"   lote {bi + 1}/{len(batches)} · {len(TR)} operaciones · {time.time() - t0:.0f}s")
    T = pd.DataFrame(TR, columns=["ticker", "tipo", "date", "entrada", "r", "dias", "salida", "r6m", "max12", "rs_raw"])
    E = pd.DataFrame(EV, columns=["ticker", "tipo", "date", "gap", "vr", "r20", "r60", "r120", "r250", "max52"])
    # percentil RS semanal
    W = pd.DataFrame(WK)
    P = W.rank(axis=1, pct=True)
    T["date"] = pd.to_datetime(T["date"]).astype("datetime64[ns]")
    E["date"] = pd.to_datetime(E["date"]).astype("datetime64[ns]")
    Pl = P.stack().rename("rs_pct").reset_index().rename(columns={"level_0": "wk", "level_1": "ticker"})
    Pl.columns = ["wk", "ticker", "rs_pct"]
    Pl["wk"] = pd.to_datetime(Pl["wk"]).astype("datetime64[ns]") + pd.Timedelta(days=1)
    Pl = Pl.sort_values("wk")
    T = pd.merge_asof(T.sort_values("date"), Pl, left_on="date", right_on="wk", by="ticker", direction="backward")
    E = pd.merge_asof(E.sort_values("date"), Pl, left_on="date", right_on="wk", by="ticker", direction="backward")
    # negocio
    try:
        import rockets_research as RR
        ff = RR.fund_features().sort_values("filed")
        ff["filed"] = pd.to_datetime(ff["filed"]).astype("datetime64[ns]")
        cols = ["ticker", "filed", "rev_yoy", "nm", "nm_chg", "rev_accel"]
        cols = [c for c in cols if c in ff]
        T = pd.merge_asof(T.sort_values("date"), ff[cols], left_on="date", right_on="filed", by="ticker",
                          direction="backward", tolerance=pd.Timedelta(days=200))
        E = pd.merge_asof(E.sort_values("date"), ff[cols], left_on="date", right_on="filed", by="ticker",
                          direction="backward", tolerance=pd.Timedelta(days=200))
    except Exception as e:
        log(f"⚠️ sin negocio: {e}")
        for k in ("rev_yoy", "nm", "nm_chg"):
            T[k] = np.nan
            E[k] = np.nan
    T["y"], E["y"] = T["date"].dt.year, E["date"].dt.year
    os.makedirs("artefacto", exist_ok=True)
    T.to_csv("artefacto/growth_trades.csv.gz", index=False, compression="gzip", float_format="%.4g")
    E.to_csv("artefacto/growth_huecos.csv.gz", index=False, compression="gzip", float_format="%.4g")
    res = {"minervini": {}, "huecos": {}}
    log("\n══ A) MINERVINI — cada operación (stop −8%, break-even a +20%, salida bajo MA50) ══")
    crece = (T["rev_yoy"] > 0.25) & (T["nm_chg"] > 0)
    for kind in ("vcp", "tt_rompe"):
        for fn, fm in (("todas", T["rs_pct"] >= 0), ("RS≥80", T["rs_pct"] >= 0.8), ("RS≥90", T["rs_pct"] >= 0.9),
                       ("RS≥80 + ventas>25% y margen↑", (T["rs_pct"] >= 0.8) & crece),
                       ("RS≥90 + ventas>25% y margen↑", (T["rs_pct"] >= 0.9) & crece)):
            z = T[(T["tipo"] == kind) & fm.fillna(False)]
            if len(z) < 30:
                continue
            yr = z.groupby("y")["r"].mean()
            d = {"n": len(z), "acierto": float((z.r > 0).mean()), "media": float(z.r.mean()), "mediana": float(z.r.median()),
                 "ganadoras_media": float(z.r[z.r > 0].mean()), "perdedoras_media": float(z.r[z.r <= 0].mean()),
                 "x2_12m": float((z.max12 >= 1).mean()), "dias": float(z.dias.mean()), "anos": f"{int((yr > 0).sum())}/{len(yr)}",
                 "cartera10": portfolio(z)}
            res["minervini"][f"{kind} · {fn}"] = d
            p = d["cartera10"] or {}
            log(f"{kind:9} {fn:30} n {d['n']:6} acierto {d['acierto']:4.0%} media {d['media']:+6.1%} mediana {d['mediana']:+6.1%} "
                f"gana {d['ganadoras_media']:+5.0%} pierde {d['perdedoras_media']:+5.0%} ×2 {d['x2_12m']:4.0%} días {d['dias']:4.0f} "
                f"años {d['anos']} | cartera 10: {p.get('cagr', np.nan):+.1%}/año {p.get('anos', '')}")
    log("\n══ B) HUECO AL ALZA ≥5% CON VOLUMEN ≥3× EN ACCIÓN SANA (≈ resultados) ══")
    for fn, fm in (("día cualquiera (sana)", E["tipo"] == "azar"), ("hueco", E["tipo"] == "hueco"),
                   ("hueco ≥10%", (E["tipo"] == "hueco") & (E["gap"] >= 0.10)),
                   ("hueco + máximos 52s", (E["tipo"] == "hueco") & E["max52"]),
                   ("hueco + RS≥80", (E["tipo"] == "hueco") & (E["rs_pct"] >= 0.8)),
                   ("hueco + ventas>25%", (E["tipo"] == "hueco") & (E["rev_yoy"] > 0.25)),
                   ("hueco + ventas>25% + RS≥80", (E["tipo"] == "hueco") & (E["rev_yoy"] > 0.25) & (E["rs_pct"] >= 0.8)),
                   ("hueco ≥10% + ventas>25% + máximos", (E["tipo"] == "hueco") & (E["gap"] >= 0.10) & (E["rev_yoy"] > 0.25) & E["max52"])):
        z = E[fm.fillna(False)]
        if len(z) < 30:
            continue
        d = {"n": len(z)}
        for k in ("r20", "r60", "r120", "r250"):
            d[k] = float(z[k].median())
            d[k + "_gana"] = float((z[k] > 0).mean())
        yr = z.groupby("y")["r120"].median()
        d["anos"] = f"{int((yr > 0).sum())}/{len(yr)}"
        res["huecos"][fn] = d
        log(f"{fn:36} n {d['n']:6} mediana: 1m {d['r20']:+5.1%} · 3m {d['r60']:+5.1%} · 6m {d['r120']:+5.1%} · 12m {d['r250']:+5.1%} "
            f"| gana 6m {d['r120_gana']:4.0%} · años+ (6m) {d['anos']}")
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w") as f:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "res": res}, f, ensure_ascii=False, default=float)


if __name__ == "__main__":
    run()
