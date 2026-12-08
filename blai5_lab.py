"""
blai5_lab.py — Laboratorio de los indicadores de Blai5 (Koncorde, Vigía, Astro, Atlas Mini, Doble Bollinger)
===========================================================================================================
Cómo funciona cada uno (según sus descripciones públicas en TradingView / ProRealCode):
  · KONCORDE: manos fuertes (azul, NVI) vs minoristas (verde, PVI) + marrón (RSI+MFI+Bollinger+Estocástico) y su media.
  · VIGÍA: curva SV que pondera RSI, MFI, Bollinger y Estocástico, centrada en 0, con su media EMA20 (roja) y bandas
    variables: cruzar la banda alta = "sobrecarga", la baja = "descarga". Entradas/salidas en el cruce SV/media.
  · ASTRO: componente de tiempo sobre Vigía: MR (rápida) y MF (lenta); Astro = MR − MF, se lee como el histograma
    del MACD (cruce de 0, extremos, divergencias). Ciclo T = 8.
  · ATLAS MINI (fórmula publicada): dbb = √((BBsup−BBinf)/BBsup)·20; si dbb < 0,8·EMA120(dbb) hay estrechamiento
    "bomba a punto de estallar"; la dirección la da la ruptura.
  · DOBLE BOLLINGER: EMA20 ± 1 y ± 2 desviaciones; entre ±1 es zona neutra; cerrar por encima de +1 = "pasillo" alcista.
Se prueban solas y combinadas, en DIARIO, SEMANAL y MENSUAL, con filtros (pánico, caída, calidad).
Guarda resumen en el log + data/blai5_bt.json y, como artefacto, los eventos y las líneas del Koncorde.
Uso: QUICK=0 python blai5_lab.py · TEST=1 (datos falsos)
"""
import json
import os
import time

import numpy as np
import pandas as pd

import indicator_lab as IL
import strategies_lab as L

L.START = "2009-01-01"
OUT = os.path.join("data", "blai5_bt.json")


def log(*a):
    print(*a, flush=True)


def composite(g):
    """Curva tipo Vigía / marrón del Koncorde, centrada en 0."""
    c, h, l, v = g["c"], g["h"], g["l"], g["v"]
    tp = (g["o"] + h + l + c) / 4
    d = tp.diff()
    mf = tp * v
    pos, neg = mf.where(d > 0, 0).rolling(14).sum(), mf.where(d < 0, 0).rolling(14).sum()
    mfi = 100 - 100 / (1 + pos / neg.replace(0, np.nan))
    basis, dev = tp.rolling(25).mean(), 2 * tp.rolling(25).std(ddof=0)
    boll = (tp - basis) / (2 * dev).replace(0, np.nan) * 100
    rsi = L.rsi(tp, 14)
    sto = (100 * (tp - l.rolling(21).min()) / (h.rolling(21).max() - l.rolling(21).min()).replace(0, np.nan)).rolling(3).mean()
    return ((rsi - 50) + (mfi - 50) + boll + (sto - 50) / 3) / 2


def signals(g, tf):
    c, h, l = g["c"], g["h"], g["l"]
    cu, cd, rec = IL.cross_up, IL.cross_dn, IL.recent
    z = pd.Series(0.0, index=g.index)
    N = {"M": 3, "W": 6, "D": 10}[tf]          # ventana "reciente" para combinaciones
    S = {}
    # ── Koncorde
    mar, med, ver, az = IL.konkorde(g)
    low_mar = rec(mar < 20, 2 * N)
    acc = (az > 0) & (ver < 0)
    S["b_kk_acumula"] = acc & ~acc.shift(1, fill_value=False)
    S["b_kk_acumula_suelo"] = S["b_kk_acumula"] & low_mar
    S["b_kk_azul0"] = cu(az, z)
    S["b_kk_marron_azul"] = cu(mar, med) & (mar < 40) & (az > 0)
    lb = 2 * N
    S["b_kk_div"] = (l <= l.rolling(lb).min()) & (az > az.rolling(lb).min().shift()) & (az.rolling(lb).min() < 0) & (az > az.shift())
    dist = (az < 0) & (ver > 0)
    S["s_kk_distrib"] = dist & ~dist.shift(1, fill_value=False)
    S["s_kk_marron"] = cd(mar, med) & (mar > 60)
    # ── Vigía
    sv = composite(g)
    sva = sv.ewm(span=20, adjust=False).mean()
    up_b = sva + 2 * sv.rolling(20).std(ddof=0)
    lo_b = sva - 2 * sv.rolling(20).std(ddof=0)
    S["b_vig_cruce"] = cu(sv, sva) & (sv < 0)
    S["b_vig_descarga"] = cu(sv, lo_b)                       # sale de la zona de descarga
    S["b_vig_div"] = (l <= l.rolling(lb).min()) & (sv > sv.rolling(lb).min().shift()) & (sv < 0) & (sv > sv.shift())
    S["s_vig_cruce"] = cd(sv, sva) & (sv > 0)
    S["s_vig_sobrecarga"] = cd(sv, up_b)
    # ── Astro (T = 8)
    mr = sv.ewm(span=3, adjust=False).mean()
    mfl = sv.ewm(span=8, adjust=False).mean().rolling(8).mean()
    astro = mr - mfl
    ext = astro < -astro.rolling(50, min_periods=20).std()
    S["b_astro"] = cu(astro, z)
    S["b_astro_ext"] = cu(astro, z) & rec(ext, N)
    S["s_astro"] = cd(astro, z) & rec(astro > astro.rolling(50, min_periods=20).std(), N)
    # ── Atlas Mini
    ma20, sd20 = c.rolling(20).mean(), c.rolling(20).std()
    bbu, bbd = ma20 + 2 * sd20, ma20 - 2 * sd20
    dbb = np.sqrt(((bbu - bbd) / bbu).clip(lower=0)) * 20
    atl_on = dbb < 0.8 * dbb.ewm(span=120 if tf != "M" else 60, adjust=False).mean()
    S["b_atlas_rompe"] = rec(atl_on, N) & cu(c, bbu)
    S["b_atlas_rompe_mitad"] = rec(atl_on, N) & cu(c, ma20)
    S["s_atlas_rompe"] = rec(atl_on, N) & cd(c, bbd)
    # ── Doble Bollinger (EMA20 ± 1/2 desv.)
    e20 = c.ewm(span=20, adjust=False).mean()
    sd = c.rolling(20).std()
    S["b_dbb_pasillo"] = cu(c, e20 + sd)
    S["b_dbb_vuelve"] = cu(c, e20 - 2 * sd)
    S["b_dbb_pasillo_suelo"] = cu(c, e20 + sd) & rec(c < e20 - 2 * sd, 2 * N)
    S["s_dbb_pasillo"] = cd(c, e20 - sd)
    S["s_dbb_sale"] = cd(c, e20 + sd)
    # ── Vix Fix (referencia)
    gr = IL.wvf(g)
    S["b_wvf_gris"] = (~gr) & gr.shift(1, fill_value=False)
    D = pd.DataFrame(S, index=g.index).fillna(False).astype(bool)
    # ── combinaciones (aviso reciente + gatillo ahora)
    av = {"kkacc": acc, "kkdiv": D["b_kk_div"], "vigdesc": sv < lo_b, "atlas": atl_on, "wvf": gr,
          "vigdiv": D["b_vig_div"]}
    ga = {"vig": D["b_vig_cruce"], "astro": D["b_astro"], "atlas": D["b_atlas_rompe"], "dbb": D["b_dbb_pasillo"],
          "kkaz": D["b_kk_azul0"], "kkmar": D["b_kk_marron_azul"], "dbbv": D["b_dbb_vuelve"]}
    C = {}
    for an, a in av.items():
        ra = rec(a, N)
        for gn, gg in ga.items():
            if (an, gn) in (("atlas", "atlas"),):
                continue
            C[f"cb_{an}+{gn}"] = ra & gg
    # triple: manos fuertes acumulando + Vigía cruza + precio entra en el pasillo alcista
    C["cb_kkacc+vig+dbb"] = rec(acc, N) & rec(D["b_vig_cruce"], N) & D["b_dbb_pasillo"]
    C["cb_kkacc+astro+azul"] = rec(acc, N) & D["b_astro"] & (az > 0)
    C["cb_atlas+dbb+azul"] = rec(atl_on, N) & D["b_dbb_pasillo"] & (az > 0)
    C["cs_kkdist+vig"] = rec(dist, N) & D["s_vig_cruce"]
    C["cs_kkdist+dbb"] = rec(dist, N) & D["s_dbb_pasillo"]
    D = pd.concat([D, pd.DataFrame(C, index=g.index).fillna(False).astype(bool)], axis=1)
    K = pd.DataFrame({"mar": mar, "med": med, "ver": ver, "az": az, "sv": sv, "astro": astro}, index=g.index)
    return D, K


def per_ticker(t, df):
    out = {}
    for tf, rule in (("M", "ME"), ("W", "W-FRI"), ("D", None)):
        g = (pd.DataFrame({"o": df["Open"], "h": df["High"], "l": df["Low"], "c": df["Close"], "v": df["Volume"]})
             if rule is None else L.bars(df, rule))
        if len(g) < {"M": 30, "W": 120, "D": 500}[tf]:
            continue
        D, K = signals(g, tf)
        O = IL.outcomes(g, tf)[["c", "r12", "r24", "max24", "min24", "dd3y", "dvol"]]
        if tf == "D":
            O["dvol"] = O["dvol"].rolling(20).mean()
        X = pd.concat([O, D], axis=1)
        X["ticker"] = t
        X["first"] = df.index[0]
        X = X[(X["c"] >= 1) & (X["dvol"] >= 5e5)]
        sig = [c for c in D.columns]
        if tf == "M":
            out["K"] = pd.concat([X[["ticker", "c", "r24", "max24", "min24", "dd3y"]], K.loc[X.index]], axis=1)
        X = X[X[sig].any(axis=1)]
        if tf == "D":
            X = X[X["dd3y"] <= -0.3]          # en diario solo acciones caídas (donde buscamos suelos), por memoria
        for c in sig:
            X[c] = X[c].astype("int8")
        for c in ("c", "r12", "r24", "max24", "min24", "dd3y", "dvol"):
            X[c] = X[c].astype("float32")
        out[tf] = X
    return out


def summary(E, tf, mkt_breadth, ff):
    E = E.copy()
    E["date"] = pd.to_datetime(E["date"]).astype("datetime64[ns]")
    E["m"] = E["date"].dt.to_period("M")
    E["breadth"] = E["m"].map(mkt_breadth)
    E = IL.enrich(E, ff, tf)
    E = E[E["r24"].notna()]
    E["y"] = E["date"].dt.year
    pan = E["breadth"] < 0.35
    cai = E["dd3y"].between(-0.8, -0.4)
    cal = (E["nm"] > -0.2) & (E["dil"].fillna(0) <= 0.05) & ((E["runway_y"] > 5) | (E["nm"] > 0))
    F = {"todas": E["c"] > 0, "caída40-80": cai, "pánico": pan, "pánico+caída+calidad": pan & cai & cal.fillna(False),
         "SIN pánico+caída+calidad": ~pan & cai & cal.fillna(False)}
    base = {fn: E[fm.fillna(False)] for fn, fm in F.items()}
    sig = [c for c in E.columns if c[:2] in ("b_", "s_") or c[:3] in ("cb_", "cs_")]
    res = {}
    log(f"\n════════ {tf} ════════  (n · ×2 · ×3 · mediana24 · hunde40 · años+) — una señal por valor y año")
    for fn, B in base.items():
        z = B.sort_values("date").groupby(["ticker", "y"]).head(1)
        log(f"   BASE {fn:24} n {len(z):6} ×2 {np.mean(z.max24 >= 1):4.0%} ×3 {np.mean(z.max24 >= 2):4.0%} "
            f"med24 {z.r24.median():+5.0%} hunde40 {np.mean(z.min24 <= -.4):4.0%}")
    rows = []
    for s in sig:
        for fn, B in base.items():
            z = B[B[s] == 1]
            if len(z) < 25:
                continue
            z = z.sort_values("date").groupby(["ticker", "y"]).head(1)
            if len(z) < 25:
                continue
            yr = z.groupby("y")["r24"].median()
            rows.append({"señal": s, "filtro": fn, "n": len(z), "x2": float((z.max24 >= 1).mean()),
                         "x3": float((z.max24 >= 2).mean()), "med24": float(z.r24.median()),
                         "media24": float(z.r24.clip(-1, 10).mean()), "hunde40": float((z.min24 <= -0.4).mean()),
                         "anos": f"{int((yr > 0).sum())}/{len(yr)}"})
    R = pd.DataFrame(rows)
    if not len(R):
        return {}
    R["score"] = R["med24"] + R["x2"] - R["hunde40"]
    for fn in F:
        x = R[(R["filtro"] == fn) & R["señal"].str[:1].isin(["b", "c"]) & ~R["señal"].str.startswith("cs_")]
        x = x.sort_values("score", ascending=False).head(15)
        log(f"\n── {tf} · {fn} · mejores COMPRAS")
        for r in x.itertuples():
            log(f"   {r.señal:26} n {r.n:6} ×2 {r.x2:4.0%} ×3 {r.x3:4.0%} med24 {r.med24:+5.0%} "
                f"media {r.media24:+5.0%} hunde40 {r.hunde40:4.0%} años {r.anos}")
    x = R[(R["filtro"] == "todas") & R["señal"].str.match(r"^(s_|cs_)")].sort_values("med24").head(10)
    log(f"\n── {tf} · VENTAS (cuanto más negativa la mediana a 24m, mejor avisan)")
    for r in x.itertuples():
        log(f"   {r.señal:26} n {r.n:6} med24 {r.med24:+5.0%} hunde40 {r.hunde40:4.0%} ×2 {r.x2:4.0%} años {r.anos}")
    return R.to_dict("records")


def run():
    test = os.environ.get("TEST") == "1"
    if test:
        batches = [None]
    else:
        mk = L.universe()
        tick = sorted(t for t, m in mk.items() if m == "Acciones")
        tick = sorted(set(tick) | set(IL.WATCH))
        log(f"Acciones de EE.UU.: {len(tick)}")
        batches = [tick[i:i + 80] for i in range(0, len(tick), 80)]
    P = {"M": [], "W": [], "D": [], "K": []}
    t0 = time.time()
    for bi, b in enumerate(batches):
        px = IL.fake_prices() if b is None else L.load_prices(b)
        for t, df in px.items():
            try:
                for k, v in per_ticker(t, df).items():
                    P[k].append(v)
            except Exception as e:
                log(f"   ⚠️ {t}: {str(e)[:100]}")
        if bi % 10 == 0:
            log(f"   lote {bi + 1}/{len(batches)} · {len(P['M'])} valores · {time.time() - t0:.0f}s")
    os.makedirs("data", exist_ok=True)
    os.makedirs("artefacto", exist_ok=True)
    K = pd.concat(P["K"]).rename_axis("date").reset_index()
    K["date"] = pd.to_datetime(K["date"]).astype("datetime64[ns]")
    # amplitud del mercado mensual (% sobre media de 10 meses)
    K = K.sort_values(["ticker", "date"])
    K["_ab"] = K["c"] > K.groupby("ticker")["c"].transform(lambda s: s.rolling(10).mean())
    br = K.groupby(K["date"].dt.to_period("M"))["_ab"].mean()
    K.drop(columns="_ab").to_csv("artefacto/blai5_lineas_m.csv.gz", index=False, compression="gzip", float_format="%.4g")
    ff = None
    try:
        import rockets_research as RR
        ff = RR.fund_features()
    except Exception as e:
        log(f"⚠️ sin datos de negocio: {e}")
    res = {}
    for tf in ("M", "W", "D"):
        if not P[tf]:
            continue
        E = pd.concat(P[tf]).rename_axis("date").reset_index()
        E.to_csv(f"artefacto/blai5_eventos_{tf}.csv.gz", index=False, compression="gzip", float_format="%.4g")
        log(f"✅ eventos {tf}: {len(E)} filas")
        res[tf] = summary(E, tf, br, ff)
        del E
    with open(OUT, "w") as f:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "res": res}, f, ensure_ascii=False, default=float)


if __name__ == "__main__":
    run()
