"""
verdict.py — Veredicto de cada empresa (0-100) en 7 pilares
===========================================================
Lee docs/data/radar.json + data/profiles.csv + data/intel.json y añade a cada acción:
  vd   veredicto global 0-100
  vp   [salud, valoración, crecimiento, posición, sector, tendencia, dinero]  (0-100 o null)
  rk   [puesto por tamaño en su industria, nº de empresas]   ·  rkv  puesto por veredicto
  ld   "L" líder · "A" aspirante a líder
  rb   "R" rebote posible · "K" cuchillo cayendo · "O" sobrecomprada
  mc   capitalización en millones  ·  pc / oi  put/call y open interest de opciones (solo ideas)
Y escribe docs/data/ind.json con la foto de cada industria (fase, medianas, líderes).

Importante: el veredicto DESCRIBE la empresa (calidad, precio, viento a favor). No predice
el precio de mañana. La parte técnica y la de sector se pueden validar con histórico;
la fundamental no (Yahoo solo da los datos de hoy).

Uso: python3 verdict.py   (después de radar.py e intel.py)
"""

import json
import os
import time

import numpy as np
import pandas as pd

RADAR = os.path.join("docs", "data", "radar.json")
IND_OUT = os.path.join("docs", "data", "ind.json")
PROFILES = os.path.join("data", "profiles.csv")
INTEL = os.path.join("data", "intel.json")
STOCKS = ("Acciones", "España", "Europa")
PILLARS = ["salud", "valoracion", "crecimiento", "posicion", "sector", "tendencia", "dinero"]
WEIGHTS = [0.20, 0.15, 0.20, 0.10, 0.10, 0.15, 0.10]
SECTOR_ETF = {"Technology": "XLK", "Financial Services": "XLF", "Healthcare": "XLV", "Industrials": "XLI",
              "Consumer Cyclical": "XLY", "Consumer Defensive": "XLP", "Energy": "XLE", "Utilities": "XLU",
              "Basic Materials": "XLB", "Real Estate": "XLRE", "Communication Services": "XLC"}
INDUSTRY_ETF = {"Semiconductors": "SMH", "Semiconductor Equipment & Materials": "SMH", "Biotechnology": "XBI",
                "Gold": "GDX", "Other Precious Metals & Mining": "GDX", "Airlines": "JETS", "Solar": "TAN",
                "Uranium": "URA", "Software - Infrastructure": "HACK"}
SECTOR_ES = {"Technology": "Tecnología", "Financial Services": "Financiero", "Healthcare": "Salud",
             "Industrials": "Industrial", "Consumer Cyclical": "Consumo discrecional",
             "Consumer Defensive": "Consumo básico", "Energy": "Energía", "Utilities": "Utilities",
             "Basic Materials": "Materiales", "Real Estate": "Inmobiliario", "Communication Services": "Comunicaciones"}
QUAD_SCORE = {"Líder": 80, "Mejorando": 70, "Debilitándose": 40, "Rezagado": 20}
OPTIONS_MAX = 90
OPTIONS_BUDGET_S = 360


def f(x):
    try:
        x = float(x)
        return None if np.isnan(x) or np.isinf(x) else x
    except (TypeError, ValueError):
        return None


def clamp(x):
    return None if x is None else int(round(max(0, min(100, x))))


def quadrant(rs1, rs3):
    if rs1 is None or rs3 is None:
        return None
    if rs3 >= 0:
        return "Líder" if rs1 >= 0 else "Debilitándose"
    return "Mejorando" if rs1 >= 0 else "Rezagado"


def load_json(p, d):
    try:
        with open(p) as fh:
            return json.load(fh)
    except Exception:
        return d


def pct_rank(series, higher_better=True):
    """Percentil 0-100 dentro del grupo (NaN se queda NaN)."""
    return series.rank(pct=True, ascending=higher_better) * 100


def run():
    R = load_json(RADAR, None)
    if not R:
        print("⚠️  No hay radar.json")
        return
    I = load_json(INTEL, {})
    rows = R.get("results", [])
    for r in rows:   # se recalcula todo: quita lo de la pasada anterior
        for k in ("vd", "vp", "rk", "rkv", "ld", "rb", "mc", "pc", "oi", "loss"):
            r.pop(k, None)
    prof = pd.read_csv(PROFILES, keep_default_na=False, na_values=[""]) if os.path.exists(PROFILES) else pd.DataFrame(columns=["ticker"])
    prof = prof.drop_duplicates("ticker").set_index("ticker")
    rot = {x["ticker"]: x for x in ((I.get("rotation") or {}).get("data") or [])}
    ins = {str(x.get("ticker", "")).upper(): x for x in ((I.get("insiders") or {}).get("data") or [])}
    sq = {x["ticker"]: x for x in ((I.get("squeeze") or {}).get("data") or [])}
    spy = next((r for r in rows if r["ticker"] == "SPY"), {})
    spy1, spy3 = spy.get("perf_1m") or 0, spy.get("perf_3m") or 0

    # ── tabla de acciones con datos de ficha ──
    recs = []
    for r in rows:
        if r.get("market") not in STOCKS:
            continue
        p = prof.loc[r["ticker"]].to_dict() if r["ticker"] in prof.index else {}
        mc = f(p.get("market_cap"))
        debt = f(p.get("total_debt"))
        cash = f(p.get("cash"))
        ebitda_ev = f(p.get("ev_ebitda"))
        recs.append({
            "ticker": r["ticker"], "market": r["market"],
            "industry": p.get("industry") if isinstance(p.get("industry"), str) else (r.get("industry") or None),
            "sector": p.get("sector") if isinstance(p.get("sector"), str) else None,
            "mc": mc, "cash": cash, "debt": debt, "fcf": f(p.get("fcf")), "cr": f(p.get("current_ratio")),
            "de": f(p.get("debt_eq")), "roe": f(p.get("roe")), "pe": f(p.get("pe")), "pe_fwd": f(p.get("pe_fwd")),
            "ps": f(p.get("ps")), "ev_ebitda": ebitda_ev if ebitda_ev and ebitda_ev > 0 else None,
            "rev_g": f(p.get("rev_growth")), "eps_g": f(p.get("eps_growth")), "margin": f(p.get("profit_margin")),
            "rec": f(p.get("rec_mean")), "n_an": f(p.get("n_analysts")), "target": f(p.get("target_mean")),
            "short_chg": f(p.get("short_change")),
            "price": f(r.get("price")), "mom12": f(r.get("mom12")), "mom3": f(r.get("mom3")),
            "dist200": f(r.get("dist200")), "p1m": f(r.get("perf_1m")), "p3m": f(r.get("perf_3m")),
            "p1y": f(r.get("perf_1y")), "rsi": f(r.get("rsi")), "fh": f(r.get("from_high52")),
            "new_low": bool(r.get("new_low")),
        })
    df = pd.DataFrame(recs)
    if df.empty:
        print("⚠️  Sin acciones")
        return
    df["has_prof"] = df["mc"].notna()
    df["ind"] = df["industry"].where(df["industry"].notna() & (df["industry"] != ""), None)
    df["pe_use"] = df["pe_fwd"].where(df["pe_fwd"] > 0, df["pe"].where(df["pe"] > 0))
    df["upside"] = df["target"] / df["price"] - 1

    # ── industrias ──
    ind = {}
    for name, g in df[df["ind"].notna()].groupby("ind"):
        gp = g[g["has_prof"]]
        rs1 = (g["p1m"].median() - spy1) if g["p1m"].notna().sum() >= 3 else None
        rs3 = (g["p3m"].median() - spy3) if g["p3m"].notna().sum() >= 3 else None
        sector = gp["sector"].mode().iloc[0] if gp["sector"].notna().any() else None
        etf = INDUSTRY_ETF.get(name) or SECTOR_ETF.get(sector)
        ind[name] = {"n": int(len(g)), "sector": sector, "sector_es": SECTOR_ES.get(sector, sector), "etf": etf,
                     "etf_phase": (rot.get(etf) or {}).get("quadrant"),
                     "rs1": None if rs1 is None else round(float(rs1), 4), "rs3": None if rs3 is None else round(float(rs3), 4),
                     "phase": quadrant(rs1, rs3),
                     "med": {k: (None if gp[k].notna().sum() < 3 else round(float(gp[k].median()), 3))
                             for k in ("pe_use", "ps", "ev_ebitda", "rev_g", "margin", "roe", "p1y")}}

    # ── pilares ──
    out = {}
    df["pr_growth"] = pd.concat([pct_rank(df["rev_g"]), pct_rank(df["eps_g"]), pct_rank(df["margin"]),
                                 pct_rank(df["roe"])], axis=1).mean(axis=1, skipna=True)
    df["pr_mom"] = pct_rank(df["mom12"])
    for name, g in df.groupby(df["ind"].fillna("_")):
        big = name != "_" and len(g) >= 5
        base = g if big else df
        val = pd.concat([pct_rank(base["pe_use"], False), pct_rank(base["ps"], False),
                         pct_rank(base["ev_ebitda"], False)], axis=1).reindex(g.index).mean(axis=1, skipna=True)
        rel3 = g["p3m"] - g["p3m"].median() if big else g["p3m"] * 0
        size_rank = g["mc"].rank(ascending=False, method="min")
        n_sized = int(g["mc"].notna().sum())
        ip = ind.get(name, {})
        for i, x in g.iterrows():
            x = {k: (None if isinstance(val, float) and np.isnan(val) else val) for k, val in x.items()}
            v = {}
            # 1 · salud financiera
            if x["has_prof"]:
                s, cnt = 50, 0
                if x["fcf"] is not None:
                    s += 15 if x["fcf"] > 0 else -20
                    cnt += 1
                    if x["fcf"] < 0 and x["cash"]:
                        runway = x["cash"] / abs(x["fcf"])
                        if runway < 1.5:
                            s -= 20
                if x["cash"] is not None and x["debt"] is not None:
                    cnt += 1
                    net = x["cash"] - x["debt"]
                    s += 15 if net > 0 else (-15 if x["mc"] and -net > 0.5 * x["mc"] else -3)
                if x["cr"] is not None:
                    cnt += 1
                    s += 10 if x["cr"] >= 1.5 else (-10 if x["cr"] < 1 else 0)
                if x["de"] is not None:
                    cnt += 1
                    s += 10 if x["de"] < 50 else (-15 if x["de"] > 200 else 0)
                v["salud"] = clamp(s) if cnt >= 2 else None
                # 2 · valoración (barata = alto), penaliza pérdidas
                vv = val.get(i)
                if vv is not None and not np.isnan(vv):
                    if x["pe"] is not None and x["pe"] < 0 and (x["pe_fwd"] is None or x["pe_fwd"] < 0):
                        vv -= 15
                    if x["upside"] is not None and not np.isnan(x["upside"]) and (x["n_an"] or 0) >= 3:
                        vv += 10 if x["upside"] > 0.2 else (-10 if x["upside"] < -0.05 else 0)
                    v["valoracion"] = clamp(vv)
                gr = x["pr_growth"]
                v["crecimiento"] = clamp(gr) if gr is not None and not np.isnan(gr) else None
            # 4 · posición en su industria (tamaño)
            rk = size_rank.get(i)
            if big and rk is not None and not np.isnan(rk) and n_sized >= 3:
                rk = int(rk)
                v["posicion"] = clamp(100 * (1 - (rk - 1) / n_sized)) if rk > 1 else 100
                out.setdefault(x["ticker"], {})["rk"] = [rk, n_sized]
            # 5 · viento del sector
            sc = [QUAD_SCORE[q] for q in (ip.get("phase"), ip.get("etf_phase")) if q in QUAD_SCORE]
            if sc:
                v["sector"] = clamp(sum(sc) / len(sc))
            # 6 · tendencia
            if x["mom12"] is not None or x["dist200"] is not None:
                t, k = 0, 0
                if x["pr_mom"] is not None and not np.isnan(x["pr_mom"]):
                    t += x["pr_mom"]
                    k += 1
                if x["dist200"] is not None:
                    t += 75 if x["dist200"] > 0 else 25
                    k += 1
                rr = rel3.get(i)
                if rr is not None and not np.isnan(rr):
                    t += 50 + max(-40, min(40, rr * 200))
                    k += 1
                v["tendencia"] = clamp(t / k) if k else None
            # 7 · dinero listo
            d, dk = 45, 0
            if x["ticker"] in ins:
                d += 30
                dk += 1
            sqx = sq.get(x["ticker"])
            if sqx:
                d += 20 if sqx.get("stage") == "Encendido" else 5
                dk += 1
            if x["rec"] is not None and (x["n_an"] or 0) >= 3:
                d += 15 if x["rec"] <= 2 else (-15 if x["rec"] >= 3 else 0)
                dk += 1
            if x["short_chg"] is not None:
                d += -8 if x["short_chg"] > 0.15 else (5 if x["short_chg"] < -0.15 else 0)
                dk += 1
            v["dinero"] = clamp(d) if dk else None

            vp = [v.get(k) for k in PILLARS]
            have = [(s, w) for s, w in zip(vp, WEIGHTS) if s is not None]
            o = out.setdefault(x["ticker"], {})
            o["vp"] = vp
            if len(have) >= 4 and x["has_prof"]:
                vd = sum(s * w for s, w in have) / sum(w for _, w in have)
                # Pierde dinero y quema caja: como mucho "Normal" (más riesgo, depende de financiarse)
                if (x["margin"] is not None and x["margin"] < 0) and (x["fcf"] is not None and x["fcf"] < 0):
                    vd = min(vd, 58)
                    o["loss"] = True
                o["vd"] = int(round(vd))
            if x["mc"]:
                o["mc"] = int(round(x["mc"] / 1e6))
            # rebote
            rsi, fh = x["rsi"], x["fh"]
            if rsi is not None and rsi >= 78:
                o["rb"] = "O"
            elif rsi is not None and rsi <= 32 and fh is not None and fh <= -0.2:
                weak = (v.get("salud") is not None and v["salud"] < 40) or (x["new_low"] and (x["dist200"] or 0) < -0.25)
                good = x["ticker"] in ins or (x["dist200"] or -1) > 0 or (v.get("salud") or 0) >= 60
                o["rb"] = "K" if weak and not good else ("R" if good else None)
                if o["rb"] is None:
                    o.pop("rb")

    # ── líderes y aspirantes, puesto por veredicto ──
    df["vd"] = df["ticker"].map(lambda t: out.get(t, {}).get("vd"))
    for name, g in df[df["ind"].notna()].groupby("ind"):
        if len(g) < 5:
            continue
        info = ind[name]
        sized = g[g["mc"].notna()].sort_values("mc", ascending=False)
        n_lead = 1 if len(sized) < 8 else (2 if len(sized) < 20 else 3)
        leaders = sized.head(n_lead)["ticker"].tolist()
        med_g, med_y = g["rev_g"].median(), g["p1y"].median()
        asp = [t for t, rg, y in sized.iloc[n_lead:max(n_lead + 1, int(len(sized) * 0.25) + n_lead)][["ticker", "rev_g", "p1y"]].itertuples(index=False)
               if rg is not None and not np.isnan(rg) and rg > med_g and y is not None and not np.isnan(y) and y > med_y]
        for t in leaders:
            out.setdefault(t, {})["ld"] = "L"
        for t in asp[:5]:
            out.setdefault(t, {})["ld"] = "A"
        rv = g[g["vd"].notna()].sort_values("vd", ascending=False)
        for k, t in enumerate(rv["ticker"], 1):
            out[t]["rkv"] = [k, len(rv)]
        info["leaders"] = leaders
        info["aspirants"] = asp[:5]
        info["best"] = rv["ticker"].head(5).tolist()
        info["vd_med"] = None if rv.empty else int(rv["vd"].median())

    # ── opciones (put/call) solo para ideas de acciones de EE.UU. ──
    opt = options_ratio([r["ticker"] for r in sorted(rows, key=lambda r: -max(r.get("long_score", 0), r.get("short_score", 0)))
                         if r.get("market") == "Acciones" and r.get("side") in ("LARGO", "CORTO")][:OPTIONS_MAX])
    for t, (pc, oi) in opt.items():
        out.setdefault(t, {}).update({"pc": pc, "oi": oi})

    for r in rows:
        o = out.get(r["ticker"])
        if o:
            for k, val in o.items():
                if val is not None:
                    r[k] = val
            if r.get("vp") and all(s is None for s in r["vp"]):
                r.pop("vp")
    with open(RADAR, "w") as fh:
        json.dump(R, fh, separators=(",", ":"))
    with open(IND_OUT, "w") as fh:
        json.dump(ind, fh, separators=(",", ":"), ensure_ascii=False)
    n_vd = sum(1 for r in rows if r.get("vd") is not None)
    print(f"✅ Veredicto: {n_vd} empresas con nota · {len(ind)} industrias · {len(opt)} con opciones")
    top = sorted([r for r in rows if r.get("vd") is not None], key=lambda r: -r["vd"])[:8]
    print("   Mejores: " + ", ".join(f"{r['ticker']} {r['vd']}" for r in top))


def options_ratio(tickers):
    out = {}
    if not tickers:
        return out
    try:
        import yfinance as yf
    except Exception:
        return out
    t0 = time.time()
    for t in tickers:
        if time.time() - t0 > OPTIONS_BUDGET_S:
            break
        try:
            tk = yf.Ticker(t)
            exps = list(tk.options or [])[:2]
            puts = calls = 0
            for e in exps:
                ch = tk.option_chain(e)
                calls += float(ch.calls["openInterest"].fillna(0).sum())
                puts += float(ch.puts["openInterest"].fillna(0).sum())
            if calls > 0:
                out[t] = (round(puts / calls, 2), int(puts + calls))
        except Exception:
            pass
        time.sleep(0.4)
    return out


if __name__ == "__main__":
    run()
