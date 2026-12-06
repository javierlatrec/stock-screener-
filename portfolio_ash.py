"""
portfolio_ash.py — Cartera real con el ASH mensual
==================================================
Simula lo que te habría quedado a ti, mes a mes, desde 2010:
  · Cada fin de mes se miran las acciones con CRUCE AL ALZA del ASH mensual (variante elegida).
  · Si hay hueco en la cartera (máx. N posiciones), se compran con 1/N del dinero de ese momento.
    Si hay más señales que huecos, primero las más fuertes de 12 meses.
  · Cada posición se vende cuando el ASH mensual cruza a la baja. El dinero sin invertir queda en liquidez (0%).
  · Comisión + deslizamiento: 0,2% en cada compra y en cada venta. Solo valores con precio ≥ 2 y ≥ 1 M$/día.
Universos: EE.UU. · EE.UU. con negocio sano (datos SEC publicados antes de comprar) · España + Europa.
Resultado: rentabilidad anual, caída máxima, año a año, frente al S&P 500 y frente a la acción media.
Uso: QUICK=0 python portfolio_ash.py (todo)  ·  QUICK=1 (muestra aleatoria)
"""
import json
import os
import time

import numpy as np
import pandas as pd

import strategies_lab as L
from ash_lab import ash_lines

OUT = os.path.join("data", "portfolio_ash.json")
START_SIM = "2010-01-31"
COST = 0.002
VARIANTS = {"normal": (9, 3, 1.0), "lento": (9, 6, 1.0), "fuerte": (9, 3, 1.15)}
SIZES = [10, 20]


def log(*a):
    print(*a, flush=True)


def monthly_panel(px, mk):
    C, V, M = {}, {}, {}
    for t, df in px.items():
        if mk.get(t) not in ("Acciones", "España", "Europa"):
            continue
        g = L.bars(df, "ME")
        if len(g) < 30:
            continue
        C[t] = g["c"]
        V[t] = (g["c"] * g["v"]) / 21.0          # volumen medio diario en dinero (aprox.)
        M[t] = mk[t]
    return pd.DataFrame(C).sort_index(), pd.DataFrame(V).sort_index(), M


def signals(C, n, s, k):
    up, dn = {}, {}
    for t in C.columns:
        c = C[t].dropna()
        if len(c) < 20:
            continue
        b, se = ash_lines(c, n, s)
        u = (b > se) & (b.shift() <= se.shift())
        if k > 1:
            u = u & (b > b.shift()) & (b > k * se)
        d = (b < se) & (b.shift() >= se.shift())
        up[t], dn[t] = u.reindex(C.index).fillna(False), d.reindex(C.index).fillna(False)
    return pd.DataFrame(up), pd.DataFrame(dn)


def healthy_mask(C):
    try:
        import rockets_research as RR
        ff = RR.fund_features().sort_values("filed")
    except Exception as e:
        log(f"⚠️ sin datos de negocio: {e}")
        return None
    sano = ((ff["rev_yoy"] > 0.10) & ((ff["gm_chg"] > 0) | (ff["nm_chg"] > 0.05)) & (ff["runway_y"] > 1.5))
    ff = ff.assign(sano=sano.astype(float))
    out = pd.DataFrame(0.0, index=C.index, columns=C.columns)
    for t, g in ff.groupby("ticker"):
        if t not in out.columns:
            continue
        s = g.set_index("filed")["sano"]
        s = s[~s.index.duplicated(keep="last")]
        out[t] = s.reindex(C.index, method="ffill", tolerance=pd.Timedelta(days=200)).fillna(0).values
    return out.astype(bool)


def simulate(C, V, up, dn, cols, N, allow=None):
    C, V = C[cols], V[cols]
    R = C.pct_change()
    mom = C / C.shift(12) - 1
    dates = C.index[C.index >= START_SIM]
    eq, cash, pos, curve, trades, invested = 1.0, 1.0, {}, [], [], []
    for d in dates:
        # 1) revalorizar posiciones con la rentabilidad del mes
        for t in list(pos):
            r = R.at[d, t]
            if not np.isnan(r):
                pos[t]["val"] *= 1 + r
        # 2) ventas por cruce a la baja (o si deja de cotizar)
        for t in list(pos):
            if (t in dn.columns and dn.at[d, t]) or np.isnan(C.at[d, t]):
                v = pos.pop(t)
                cash += v["val"] * (1 - COST)
                trades.append((t, v["d0"].strftime("%Y-%m"), d.strftime("%Y-%m"), v["val"] / v["v0"] - 1))
        eq = cash + sum(p["val"] for p in pos.values())
        # 3) compras: señales del mes con filtros
        free = N - len(pos)
        if free > 0:
            cand = [t for t in cols if t not in pos and t in up.columns and up.at[d, t]
                    and C.at[d, t] >= 2 and V.at[d, t] >= 1e6 and (allow is None or allow.at[d, t])]
            cand.sort(key=lambda t: -(mom.at[d, t] if not np.isnan(mom.at[d, t]) else -9))
            for t in cand[:free]:
                amt = min(eq / N, cash)
                if amt <= 0:
                    break
                cash -= amt
                pos[t] = {"val": amt * (1 - COST), "v0": amt, "d0": d}
        eq = cash + sum(p["val"] for p in pos.values())
        curve.append((d, eq))
        invested.append(1 - cash / eq if eq > 0 else 0)
    s = pd.Series(dict(curve))
    return s, trades, float(np.mean(invested))


def stats(s):
    yrs = (s.index[-1] - s.index[0]).days / 365.25
    cagr = (s.iloc[-1] / s.iloc[0]) ** (1 / yrs) - 1
    dd = float((s / s.cummax() - 1).min())
    mr = s.pct_change().dropna()
    sharpe = float(mr.mean() / mr.std() * np.sqrt(12)) if mr.std() > 0 else 0
    yearly = {str(y): round(float(g.iloc[-1] / g.iloc[0] - 1), 4) for y, g in s.groupby(s.index.year) if len(g) > 1}
    return {"cagr": round(float(cagr), 4), "dd": round(dd, 4), "sharpe": round(sharpe, 2),
            "total": round(float(s.iloc[-1] / s.iloc[0] - 1), 4), "yearly": yearly}


def run():
    mk = L.universe()
    tick = sorted(set(t for t, m in mk.items() if m in ("Acciones", "España", "Europa")) | {"SPY", "^STOXX50E"})
    log(f"Descargando {len(tick)} valores…")
    px = L.load_prices(tick)
    C, V, M = monthly_panel(px, mk)
    log(f"Panel mensual: {C.shape[1]} valores × {C.shape[0]} meses")
    bench = {}
    for b in ("SPY", "^STOXX50E"):
        if b in px:
            bc = L.bars(px[b], "ME")["c"]
            bench[b] = bc[bc.index >= START_SIM]
    # acción media (igual peso) de cada universo
    us = [t for t in C.columns if M[t] == "Acciones"]
    eu = [t for t in C.columns if M[t] in ("España", "Europa")]
    ewr = lambda cols: (1 + C[cols].pct_change().clip(-0.5, 1).mean(axis=1).fillna(0))[C.index >= START_SIM].cumprod()
    sano = healthy_mask(C)
    res = {"generated": time.strftime("%Y-%m-%d %H:%M"), "benchmarks": {}, "runs": []}
    for nm, s in {"S&P 500": bench.get("SPY"), "Euro Stoxx 50": bench.get("^STOXX50E"),
                  "Acción media EE.UU.": ewr(us), "Acción media Europa": ewr(eu)}.items():
        if s is not None and len(s) > 12:
            res["benchmarks"][nm] = stats(s)
    universes = {"EE.UU.": (us, None), "EE.UU. negocio sano": (us, sano), "España + Europa": (eu, None)}
    for vname, (n, sm, k) in VARIANTS.items():
        up, dn = signals(C, n, sm, k)
        for uname, (cols, allow) in universes.items():
            if uname.endswith("sano") and allow is None:
                continue
            cols = [c for c in cols if c in up.columns]
            for N in SIZES:
                s, trades, inv = simulate(C, V, up, dn, cols, N, allow[cols] if allow is not None else None)
                st = stats(s)
                tr = pd.DataFrame(trades, columns=["t", "d0", "d1", "r"])
                st.update({"variant": vname, "universe": uname, "N": N, "trades": int(len(tr)),
                           "win": round(float((tr["r"] > 0).mean()), 3) if len(tr) else None,
                           "invested": round(inv, 3),
                           "best": tr.sort_values("r", ascending=False).head(8).round(2).values.tolist() if len(tr) else [],
                           "curve": {d.strftime("%Y-%m"): round(float(v), 4) for d, v in s.items()}})
                res["runs"].append(st)
                log(f"{vname:7} {uname:20} N={N:2} · anual {st['cagr']:+6.1%} · caída máx {st['dd']:+6.1%} · "
                    f"Sharpe {st['sharpe']:.2f} · total {st['total']:+8.0%} · {st['trades']} ops, gana {st['win'] or 0:.0%} · "
                    f"invertido {inv:.0%}")
    log("\nReferencias:")
    for nm, st in res["benchmarks"].items():
        log(f"{nm:22} · anual {st['cagr']:+6.1%} · caída máx {st['dd']:+6.1%} · Sharpe {st['sharpe']:.2f} · total {st['total']:+8.0%}")
    best = sorted(res["runs"], key=lambda r: -r["sharpe"])[:3]
    for b in best:
        log(f"\nAño a año · {b['variant']} {b['universe']} N={b['N']}: " +
            " ".join(f"{y}:{v:+.0%}" for y, v in b["yearly"].items()))
        log("  mejores operaciones: " + ", ".join(f"{t} {d0}→{d1} {r:+.0%}" for t, d0, d1, r in b["best"]))
    with open(OUT, "w") as fh:
        json.dump(res, fh, ensure_ascii=False)
    log(f"✅ {OUT}")


if __name__ == "__main__":
    run()
