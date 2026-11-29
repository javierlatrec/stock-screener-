"""
rockets_research.py — ¿Se pueden detectar las próximas CVNA / RKLB / ASTS / DUOL?
=================================================================================
Investigación (no es la web). Tres pasos, cada uno guarda su resultado para no repetirlo:

  1. Fundamentales históricos de la SEC (XBRL, gratis): ventas, margen bruto, beneficio,
     flujo de caja operativo, caja y nº de acciones por trimestre, con la FECHA EN QUE SE PUBLICÓ
     (sin mirar el futuro).                                   → data/rk_fund.csv.gz
  2. Precios diarios de Yahoo de todas las acciones de EE.UU. → foto técnica a fin de cada mes
     y lo que pasó después (3, 6 y 12 meses y el máximo alcanzado en 12 meses).
                                                             → data/rk_tech.csv.gz
  3. Une las dos fotos y prueba reglas: cuántos cohetes (>+100% en 12 meses) encuentra cada una,
     cuántos desastres (<-50%) y si una cartera de esas apuestas gana de media.
                                                             → data/rockets_bt.json

Limitación honesta: solo empresas que cotizan HOY (las que quebraron no están), lo que infla
los resultados de todas las reglas por igual. Por eso se compara cada regla con el universo.

Uso: python rockets_research.py [fund|tech|rules|all]
"""

import io
import json
import os
import re
import sys
import time
import zipfile
from datetime import datetime

import numpy as np
import pandas as pd
import requests

DATA = "data"
FUND = os.path.join(DATA, "rk_fund.csv.gz")
TECH = os.path.join(DATA, "rk_tech.csv.gz")
OUT = os.path.join(DATA, "rockets_bt.json")
START = "2013-01-01"
SAMPLE_FROM = "2014-06-30"
UA = os.environ.get("SEC_USER_AGENT") or "RadarResearch radar-research@example.com"
BULK = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"

REV_TAGS = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet",
            "SalesRevenueGoodsNet", "SalesRevenueServicesNet", "RevenuesNetOfInterestExpense"]
DUR = {"rev": REV_TAGS, "gp": ["GrossProfit"], "cogs": ["CostOfRevenue", "CostOfGoodsAndServicesSold"],
       "ni": ["NetIncomeLoss", "ProfitLoss"], "ocf": ["NetCashProvidedByUsedInOperatingActivities",
                                                      "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"]}
INST = {"cash": ["CashAndCashEquivalentsAtCarryingValue",
                 "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash"],
        "sti": ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"]}


def log(*a):
    print(*a, flush=True)


def universe():
    import universe_ext
    u = universe_ext.load()
    u = u[u["market"] == "Acciones"]
    return sorted(set(u["ticker"].astype(str)))


# ─────────────────────────── 1 · FUNDAMENTALES SEC ───────────────────────────
def _quarters(units, instant=False):
    """Lista de hechos XBRL → {fin_trimestre: (valor, fecha_publicación)} sin mirar el futuro."""
    rows = []
    for x in units:
        try:
            rows.append((x.get("start"), x["end"], float(x["val"]), x["filed"]))
        except Exception:
            pass
    if not rows:
        return {}
    df = pd.DataFrame(rows, columns=["start", "end", "val", "filed"])
    df["end"] = pd.to_datetime(df["end"], errors="coerce")
    df["filed"] = pd.to_datetime(df["filed"], errors="coerce")
    df = df.dropna(subset=["end", "filed"])
    if instant:
        df = df.sort_values("filed").drop_duplicates("end", keep="first")
        return {e: (v, f) for e, v, f in zip(df["end"], df["val"], df["filed"])}
    df["start"] = pd.to_datetime(df["start"], errors="coerce")
    df = df.dropna(subset=["start"])
    df["days"] = (df["end"] - df["start"]).dt.days
    df = df.sort_values("filed").drop_duplicates(["start", "end"], keep="first")
    out = {}
    q = df[df["days"].between(80, 100)]
    for e, v, f in zip(q["end"], q["val"], q["filed"]):
        if e not in out or f < out[e][1]:
            out[e] = (v, f)
    # acumulados (6M, 9M, 12M desde el mismo inicio): el trimestre = diferencia
    for s, g in df[df["days"] > 100].groupby("start"):
        g = g.sort_values("end")
        prev_end, prev_val = s - pd.Timedelta(days=1), 0.0
        first_q = q[(q["start"] == s)]
        if not first_q.empty:
            prev_end, prev_val = first_q["end"].iloc[0], first_q["val"].iloc[0]
        for e, v, f in zip(g["end"], g["val"], g["filed"]):
            gap = (e - prev_end).days
            if 80 <= gap <= 100 and e not in out:
                out[e] = (v - prev_val, f)
            if gap >= 80:
                prev_end, prev_val = e, v
    return out


def _metric(facts, tags, instant=False, unit="USD"):
    merged = {}
    for t in tags:
        u = facts.get(t, {}).get("units", {}).get(unit)
        if not u:
            continue
        for e, vf in _quarters(u, instant).items():
            merged.setdefault(e, vf)
    return merged


def build_fund():
    tick = universe()
    log(f"1️⃣  Fundamentales SEC para {len(tick)} acciones")
    h = {"User-Agent": UA, "Accept-Encoding": "gzip, deflate"}
    m = requests.get(TICKERS_URL, headers=h, timeout=60).json()
    cik = {}
    for v in m.values():
        cik.setdefault(str(v["ticker"]).upper().replace(".", "-"), int(v["cik_str"]))
    want = {}
    for t in tick:
        c = cik.get(t.upper().replace(".", "-"))
        if c:
            want.setdefault(c, t)
    log(f"   {len(want)} con CIK de la SEC. Descargando el fichero masivo (~1,3 GB)…")
    path = "/tmp/companyfacts.zip"
    t0 = time.time()
    with requests.get(BULK, headers={"User-Agent": UA}, stream=True, timeout=600) as r:
        r.raise_for_status()
        with open(path, "wb") as fh:
            for chunk in r.iter_content(1 << 22):
                fh.write(chunk)
    log(f"   descargado en {time.time() - t0:.0f}s ({os.path.getsize(path) / 1e9:.2f} GB)")
    rows, done = [], 0
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            mm = re.match(r"CIK(\d+)\.json", name)
            if not mm or int(mm.group(1)) not in want:
                continue
            t = want[int(mm.group(1))]
            try:
                j = json.loads(z.read(name))
                g = j.get("facts", {}).get("us-gaap", {})
                dei = j.get("facts", {}).get("dei", {})
                ser = {k: _metric(g, v) for k, v in DUR.items()}
                ser.update({k: _metric(g, v, True) for k, v in INST.items()})
                sh = _metric(dei, ["EntityCommonStockSharesOutstanding"], True, "shares")
                if not sh:
                    sh = _metric(g, ["CommonStockSharesOutstanding"], True, "shares")
                ser["shares"] = sh
                ends = sorted(ser["rev"].keys())
                for e in ends:
                    rec = {"ticker": t, "end": e.date().isoformat(), "filed": ser["rev"][e][1].date().isoformat()}
                    for k, d in ser.items():
                        if k == "shares":
                            # nº de acciones más cercano (portada del 10-Q, publicada poco después del cierre)
                            near = [(abs((x - e).days), v) for x, (v, f) in d.items() if abs((x - e).days) <= 120]
                            rec[k] = min(near)[1] if near else None
                        elif e in d:
                            rec[k] = d[e][0]
                    rows.append(rec)
            except Exception as ex:
                log(f"   ⚠️ {t}: {str(ex)[:80]}")
            done += 1
            if done % 500 == 0:
                log(f"   {done}/{len(want)} empresas leídas")
    df = pd.DataFrame(rows)
    df.to_csv(FUND, index=False, compression="gzip", float_format="%.6g")
    log(f"✅ {FUND}: {len(df)} trimestres de {df['ticker'].nunique()} empresas")
    os.remove(path)


# ─────────────────────────── 2 · TÉCNICO MENSUAL ───────────────────────────
def _dl(batch, tries=4):
    import yfinance as yf
    for k in range(tries):
        try:
            data = yf.download([x.replace(".", "-") for x in batch], start=START, interval="1d", group_by="ticker",
                               auto_adjust=True, progress=False, threads=False)
            if data is not None and not data.empty:
                return data
        except Exception as e:
            log(f"    reintento {k + 1}: {str(e)[:80]}")
        time.sleep(20 * (k + 1))
    return None


def _rsi(c, n=14):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def tech_features(t, c, v):
    c = c.astype(float)
    v = v.astype(float).fillna(0)
    if len(c) < 300:
        return None
    ma200 = c.rolling(200).mean()
    r = c.pct_change()
    f = pd.DataFrame({
        "price": c,
        "dd3y": c / c.rolling(756, min_periods=252).max() - 1,
        "fromlow1y": c / c.rolling(252, min_periods=200).min() - 1,
        "dist200": c / ma200 - 1,
        "slope200": ma200 / ma200.shift(21) - 1,
        "mom1": c / c.shift(21) - 1, "mom3": c / c.shift(63) - 1, "mom6": c / c.shift(126) - 1, "mom12": c / c.shift(252) - 1,
        "vol60": r.rolling(60).std() * np.sqrt(252),
        "vrel": v.rolling(20).mean() / v.rolling(120).mean().replace(0, np.nan),
        "dvol20": (c * v).rolling(20).mean(),
        "hi50": (c >= c.rolling(50).max()).astype(int),
        "hi250": (c >= c.rolling(250).max()).astype(int),
        "rsi": _rsi(c),
        "f3": c.shift(-63) / c - 1, "f6": c.shift(-126) / c - 1, "f12": c.shift(-252) / c - 1,
        "fmax12": c[::-1].rolling(252, min_periods=1).max()[::-1].shift(-1) / c - 1,
        "fmin12": c[::-1].rolling(252, min_periods=1).min()[::-1].shift(-1) / c - 1,
    })
    m = f.groupby(f.index.to_period("M")).tail(1)
    m = m[m.index >= SAMPLE_FROM]
    m = m.assign(ticker=t, date=m.index.strftime("%Y-%m-%d"))
    # sin 12 meses de futuro el f12 queda vacío (no se usa); el fmax12 parcial se anula
    m.loc[m["f12"].isna(), ["fmax12", "fmin12"]] = np.nan
    return m


def build_tech():
    tick = ["IWM", "SPY"] + universe()
    log(f"2️⃣  Precios diarios de {len(tick)} valores desde {START}")
    parts, ok = [], 0
    for i in range(0, len(tick), 80):
        batch = tick[i:i + 80]
        data = _dl(batch)
        if data is None:
            log(f"   ❌ lote {i}: sin datos")
            continue
        for t in batch:
            try:
                x = data[t.replace(".", "-")] if isinstance(data.columns, pd.MultiIndex) else data
                x = x.dropna(subset=["Close"])
                m = tech_features(t, x["Close"], x["Volume"])
                if m is not None:
                    parts.append(m)
                    ok += 1
            except Exception:
                pass
        if i % 800 == 0:
            log(f"   {i + len(batch)}/{len(tick)} · con datos {ok}")
        time.sleep(2)
    df = pd.concat(parts, ignore_index=True)
    cols = ["ticker", "date"] + [c for c in df.columns if c not in ("ticker", "date")]
    df[cols].to_csv(TECH, index=False, compression="gzip", float_format="%.4g")
    log(f"✅ {TECH}: {len(df)} fotos mensuales de {ok} valores")


# ─────────────────────────── 3 · UNIR Y PROBAR REGLAS ───────────────────────────
def fund_features():
    f = pd.read_csv(FUND, keep_default_na=False, na_values=[""], parse_dates=["end", "filed"])
    f = f.sort_values(["ticker", "end"])
    out = []
    for t, g in f.groupby("ticker"):
        g = g.drop_duplicates("end").set_index("end")
        if len(g) < 5:
            continue
        rev = g["rev"]
        gp = g["gp"].where(g["gp"].notna(), rev - g.get("cogs", np.nan))
        cash = g.get("cash", pd.Series(np.nan, g.index)).fillna(0) + g.get("sti", pd.Series(np.nan, g.index)).fillna(0)
        res = pd.DataFrame(index=g.index)
        res["filed"] = g["filed"]
        # mismo trimestre del año anterior (fin a 350-380 días)
        def yago(s):
            vals = []
            for e in s.index:
                prev = s[(s.index <= e - pd.Timedelta(days=350)) & (s.index >= e - pd.Timedelta(days=380))]
                vals.append(prev.iloc[-1] if len(prev) else np.nan)
            return pd.Series(vals, index=s.index)
        rev_y = yago(rev)
        res["rev_q"] = rev
        res["rev_yoy"] = np.where(rev_y > 0, rev / rev_y - 1, np.nan)
        res["rev_yoy_prev"] = res["rev_yoy"].shift(1)
        res["rev_accel"] = res["rev_yoy"] - res["rev_yoy"].shift(2)
        ttm = lambda s: s.rolling(4, min_periods=4).sum()
        rev_ttm, gp_ttm, ni_ttm, ocf_ttm = ttm(rev), ttm(gp), ttm(g["ni"]) if "ni" in g else np.nan, ttm(g["ocf"]) if "ocf" in g else np.nan
        res["rev_ttm"] = rev_ttm
        res["gm"] = gp_ttm / rev_ttm
        res["gm_chg"] = res["gm"] - res["gm"].shift(4)
        res["nm"] = ni_ttm / rev_ttm
        res["nm_chg"] = res["nm"] - res["nm"].shift(4)
        res["ocf_ttm"] = ocf_ttm
        res["ocf_m"] = ocf_ttm / rev_ttm
        res["cash"] = cash
        res["runway_y"] = np.where(ocf_ttm < 0, cash / (-ocf_ttm), 9.9)
        res["shares"] = g["shares"]
        res["dil"] = g["shares"] / yago(g["shares"]) - 1
        res["ticker"] = t
        out.append(res.reset_index())
    return pd.concat(out, ignore_index=True)


def panel():
    tech = pd.read_csv(TECH, keep_default_na=False, na_values=[""], parse_dates=["date"])
    ff = fund_features().sort_values("filed")
    tech = tech.sort_values("date")
    p = pd.merge_asof(tech, ff.rename(columns={"filed": "avail"}), left_on="date", right_on="avail", by="ticker",
                      direction="backward", tolerance=pd.Timedelta(days=200))
    p["mcap"] = p["price"] * p["shares"]
    return p


def rules_eval():
    p = panel()
    p = p[p["f12"].notna() & (p["price"] >= 2) & (p["dvol20"] >= 1e6)]
    p["y"] = p["date"].dt.year
    for c in ("f3", "f6", "f12"):
        p[c + "c"] = p[c].clip(-0.95, 5)
    u = p[p["mcap"].between(3e8, 1e10)].copy()
    log(f"3️⃣  Panel: {len(p)} fotos · universo 300 M$-10.000 M$: {len(u)} ({u['ticker'].nunique()} empresas)")
    m_univ = u.groupby("date")["f12c"].mean()
    hv = u.groupby("date")["vol60"].transform(lambda s: s.rank(pct=True))
    u["q_vol"] = hv
    T_base = (u["dd3y"] < -0.5)
    T_turn = (u["dist200"] > 0) & (u["slope200"] > -0.02) & (u["mom3"] > 0.2)
    T_ign = T_turn & (u["vrel"] > 1.3)
    F_grow = (u["rev_yoy"] > 0.25)
    F_accel = F_grow & (u["rev_accel"] > 0)
    F_margin = (u["gm_chg"] > 0) | (u["nm_chg"] > 0.05)
    F_cash = (u["runway_y"] > 1.5) & (u["dil"].fillna(0) < 0.25)
    rules = {
        "Universo 300M-10B": u.index == u.index,
        "T1 Hundida >50% (3 años)": T_base,
        "T2 Despegando: sobre MA200, +20% en 3m": T_turn,
        "T3 T2 + volumen": T_ign,
        "T4 Hundida + despegando + volumen": T_base & T_ign,
        "F1 Ventas +25%": F_grow,
        "F2 Ventas +25% y acelerando": F_accel,
        "F3 F2 + márgenes mejorando": F_accel & F_margin,
        "F4 F3 + caja suficiente": F_accel & F_margin & F_cash,
        "C1 F2 + despegando": F_accel & T_turn,
        "C2 F3 + despegando": F_accel & F_margin & T_turn,
        "C3 F4 + despegando": F_accel & F_margin & F_cash & T_turn,
        "C4 Hundida + F3 + despegando": T_base & F_accel & F_margin & T_turn,
        "C5 Hundida + F3 (aún en el suelo)": T_base & F_accel & F_margin & (u["dist200"] <= 0),
        "C6 F2 + alta volatilidad": F_accel & (u["q_vol"] > 0.7),
        "C7 F3 + despegando + alta volat.": F_accel & F_margin & T_turn & (u["q_vol"] > 0.7),
    }
    base2x = (u["f12"] > 1).mean()
    res = []
    for k, mk in rules.items():
        x = u[mk]
        if len(x) < 30:
            res.append({"rule": k, "n": int(len(x))})
            continue
        per_date = x.groupby("date")["f12c"].mean()
        exc = (per_date - m_univ.reindex(per_date.index))
        by_y = {}
        for y, g in x.groupby("y"):
            ug = u[u["y"] == y]
            by_y[int(y)] = {"n": int(len(g)), "p2x": round(float((g["f12"] > 1).mean()), 3),
                            "exc": round(float(g["f12c"].mean() - ug["f12c"].mean()), 3)}
        res.append({
            "rule": k, "n": int(len(x)), "firms": int(x["ticker"].nunique()), "months": int(per_date.size),
            "p2x": round(float((x["f12"] > 1).mean()), 4), "lift2x": round(float((x["f12"] > 1).mean() / base2x), 2),
            "p3x": round(float((x["f12"] > 2).mean()), 4), "pmax2x": round(float((x["fmax12"] > 1).mean()), 4),
            "pcrash": round(float((x["f12"] < -0.5).mean()), 4),
            "mean12": round(float(x["f12c"].mean()), 4), "med12": round(float(x["f12"].median()), 4),
            "port_exc12": round(float(exc.mean()), 4), "port_beat": round(float((exc > 0).mean()), 3),
            "by_year": by_y,
            "examples": x.sort_values("f12", ascending=False).head(12)[["ticker", "date", "f12"]].assign(
                date=lambda d: d["date"].dt.strftime("%Y-%m")).round(2).values.tolist(),
        })
    out = {"generated": datetime.utcnow().strftime("%Y-%m-%d %H:%M"), "n_panel": int(len(p)), "n_universe": int(len(u)),
           "base": {"p2x": round(float(base2x), 4), "mean12": round(float(u["f12c"].mean()), 4)},
           "note": "Solo empresas que cotizan hoy (sesgo de supervivencia). Rentabilidades a 12 meses recortadas a [-95%, +500%].",
           "rules": res}
    with open(OUT, "w") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    log(f"✅ {OUT}")
    log(f"{'regla':44} {'n':>6} {'P(x2)':>6} {'lift':>5} {'P(<-50%)':>8} {'media':>7} {'cartera vs univ':>15} {'gana':>5}")
    for r in res:
        if "p2x" in r:
            log(f"{r['rule'][:44]:44} {r['n']:6} {r['p2x']:6.1%} {r['lift2x']:5.1f} {r['pcrash']:8.1%} {r['mean12']:+7.1%} {r['port_exc12']:+15.1%} {r['port_beat']:5.0%}")


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step in ("fund", "all"):
        build_fund()
    if step in ("tech", "all"):
        build_tech()
    if step in ("rules", "all"):
        rules_eval()
