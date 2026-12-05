"""
ash_lab.py — ¿Es rentable el Absolute Strength Histogram (ASH) por sí solo o combinado?
=====================================================================================
Compra cuando la línea de compradores cruza por encima de la de vendedores y vende con el cruce
contrario. Se prueba en mensual y semanal, con media simple o ponderada, y combinado con:
el ASH mensual como filtro de la semanal, el Cipher (no comprar sobrecomprado / vender con
divergencia), la media de 10 meses como salida y, en EE.UU., solo empresas con negocio sano.
Mismas medidas que el laboratorio: frente a la acción media, frente a aguantar, caída máxima, año a año.
Uso: QUICK=1 python ash_lab.py  (muestra aleatoria)  ·  QUICK=0 (todo)
"""
import os

import numpy as np
import pandas as pd

import strategies_lab as L

L.OUT = os.path.join("data", "ash_bt.json")
L.TRADES = os.path.join("data", "ash_trades.csv.gz")


def wma(x, n):
    w = np.arange(1, n + 1, dtype=float)
    return x.rolling(n, min_periods=n).apply(lambda a: np.dot(a, w) / w.sum(), raw=True)


def ash_lines(c, n=9, s=3, kind="sma"):
    dc = c.diff()
    bu, be = 0.5 * (dc.abs() + dc), 0.5 * (dc.abs() - dc)
    f = (lambda x, k: wma(x, k)) if kind == "wma" else (lambda x, k: x.rolling(k, min_periods=k).mean())
    return f(f(bu, n), s), f(f(be, n), s)


def crosses(b, s):
    up = (b > s) & (b.shift() <= s.shift())
    dn = (b < s) & (b.shift() >= s.shift())
    return up.fillna(False).values, dn.fillna(False).values


def mk(n=9, s=3, kind="sma"):
    def f(g):
        b, s_ = ash_lines(g["c"], n, s, kind)
        return crosses(b, s_)
    return f


def ash_m_cipher(m):
    b, s = ash_lines(m["c"])
    up, dn = crosses(b, s)
    wt1, _ = L.wavetrend(m)
    return up & (wt1 < 60).values, dn | L.bear_div(wt1, m["h"])


def ash_m_faber(m):
    b, s = ash_lines(m["c"])
    up, _ = crosses(b, s)
    return up, (m["c"] < L.sma(m["c"], 10)).values


def ash_m_strong(m):
    """Cruce mensual con la fuerza compradora subiendo con claridad (evita cruces flojos)."""
    b, s = ash_lines(m["c"])
    up, dn = crosses(b, s)
    return up & (b > b.shift()).values & (b > 1.15 * s).values, dn


STRATS = {
    "ash_m": ("M", mk()), "ash_m_wma": ("M", mk(kind="wma")), "ash_m_lento": ("M", mk(9, 6)),
    "ash_w": ("W", mk()), "ash_w_wma": ("W", mk(kind="wma")), "ash_w_lento": ("W", mk(14, 6)),
    "ash_m_cipher": ("M", ash_m_cipher), "ash_m_faber": ("M", ash_m_faber), "ash_m_fuerte": ("M", ash_m_strong),
}


def ash_w_con_m(w, m):
    """Cruce semanal al alza solo con el ASH mensual en compradores (mes cerrado); sale con el cruce semanal a la baja."""
    bw, sw = ash_lines(w["c"])
    up, dn = crosses(bw, sw)
    bm, sm = ash_lines(m["c"])
    bull_m = (bm > sm).reindex(w.index, method="ffill").fillna(False).values
    return up & bull_m, dn


def run():
    mkt = L.universe()
    tick = sorted(set(mkt) | {"SPY"})
    L.log(f"Descargando {len(tick)} valores…")
    px = L.load_prices(tick)
    L.log(f"Con precios: {len(px)}")
    ew = {r: L.ew_index(px, mkt, L.RULES[r]) for r in L.RULES}
    rows, assets = [], []
    for t, df in px.items():
        m = mkt.get(t)
        if m is None:
            continue
        fr = {tf: L.bars(df, rule) for tf, rule in L.RULES.items()}
        todo = list(STRATS.items()) + [("ash_w_con_m", ("W", None))]
        for name, (tf, fn) in todo:
            g = fr[tf]
            if len(g) < (80 if tf == "W" else 36):
                continue
            try:
                ent, ext = ash_w_con_m(fr["W"], fr["M"]) if fn is None else fn(g)
            except Exception:
                continue
            trades, pos = L.run_strategy(g, ent, ext)
            if not trades:
                continue
            st = L.equity_stats(g["c"], pos, 52 if tf == "W" else 12)
            assets.append((t, m, name, st["cagr"], st["bh_cagr"], st["dd"], st["bh_dd"], st["expo"], len(trades)))
            idx = ew[tf].get(m)
            for e, j, opened in trades:
                d0, d1 = g.index[e], g.index[j]
                r = g["c"].iloc[j] / g["c"].iloc[e] - 1
                er = idx.asof(d1) / idx.asof(d0) - 1 if idx is not None else np.nan
                rows.append((t, m, name, d0.strftime("%Y-%m-%d"), d1.strftime("%Y-%m-%d"), round(r, 4),
                             None if np.isnan(er) else round(er, 4), opened))
    T = pd.DataFrame(rows, columns=["ticker", "market", "strat", "entry", "exit", "ret", "ew", "open"])
    A = pd.DataFrame(assets, columns=["ticker", "market", "strat", "cagr", "bh_cagr", "dd", "bh_dd", "expo", "n"])
    # EE.UU.: repetir con solo empresas de negocio sano en la fecha de entrada (datos SEC)
    try:
        import rockets_research as RR
        ff = RR.fund_features().sort_values("filed")
        us = T[T["market"] == "Acciones"].copy()
        us["ed"] = pd.to_datetime(us["entry"])
        us = pd.merge_asof(us.sort_values("ed"), ff.rename(columns={"filed": "avail"})[
            ["ticker", "avail", "rev_yoy", "gm_chg", "nm_chg", "runway_y"]], left_on="ed", right_on="avail",
            by="ticker", direction="backward", tolerance=pd.Timedelta(days=200))
        sano = (us["rev_yoy"] > 0.10) & ((us["gm_chg"] > 0) | (us["nm_chg"] > 0.05)) & (us["runway_y"] > 1.5)
        extra = us[sano][T.columns].copy()
        extra["market"] = "EE.UU. negocio sano"
        T = pd.concat([T, extra], ignore_index=True)
        L.log(f"Negocio sano: {len(extra)} operaciones")
    except Exception as e:
        L.log(f"⚠️ sin filtro de negocio: {e}")
    T.to_csv(L.TRADES, index=False, compression="gzip")
    L.MARKETS = L.MARKETS + ["EE.UU. negocio sano"]
    L.summary(T, A)


if __name__ == "__main__":
    run()
