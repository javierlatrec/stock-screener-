"""
mfash_lab.py — Prueba en masa del indicador de Javier "MF + ASH Panel" (Pine) en semanal, diario y mensual
===========================================================================================================
Port exacto del Pine:
  Money Flow (onda Cipher B) con Heikin Ashi: sma((haC-haO)/(haH-haL)*150, 60) - 2.5
     fases ROJO (negativo y cayendo vs hace 3 velas) / RECUPERA (negativo y subiendo) / VERDE (≥0)
     etapa roja larga = ≥70% de las últimas 26 velas en rojo; base roja = la hubo en las últimas 8 velas
  ASH (RSI, EMA 16/4) normalizado -100..100: verde = toros > osos; fuerte = verde, creciendo y ≥30
  ENTRADA = (ASH gira a verde con MF recuperando tras base roja, o al revés, en 8 velas) y MF no en ROJO; 26 velas
            mínimo entre entradas. ENTRADA+ = ENTRADA con MF ya en verde.
  En diario: solo si el MF SEMANAL (vela cerrada) no está en rojo cayendo.
  SALIDA? = MF cruza bajo 0 tras ≥26 velas en verde y ASH no verde.
Entradas probadas: ENT, ENT_PLUS, ENT_PLUS_VOL (con volumen ≥2× media en las últimas 4 velas), ENT_PRIMERA (la
  primera de cada suelo), REENT (MF vuelve a cruzar 0 al alza con ASH verde, sin base roja: recompra en tendencia),
  ACUM (un tercio en cada ENTRADA de un mismo suelo, hasta 3) y AZAR (fechas al azar) como referencia.
Salidas: x_sal (SALIDA?), x_mf0 (MF cruza bajo 0), x_rojo (MF en fase ROJO), x_ma (cierre bajo media 40s/200d/10m),
  x_salD (SALIDA? DIARIA, para operaciones semanales), hold24 — y todas con "+stop" (cierre bajo el mínimo del suelo:
  mínimo de las 26 velas anteriores a la entrada).
Negocio en la fecha de entrada (SEC, publicado antes, sin mirar el futuro) → grupos:
  CAL     ventas +10% o más y (caja > 1,5 años o gana dinero) y dilución < 15%
  MEJORA  caída ≥ 75% desde máximos de 3 años, no CAL, y margen bruto o neto mejorando vs hace un año (tipo CVNA)
  RESTO / SIN (sin datos)
Resumen: por temporalidad × entrada × salida × grupo, contra AZAR del mismo grupo; y cartera simulada (10 huecos,
  o 33 huecos para MEJORA = posiciones del 3%) con rentabilidad anual compuesta 2012-hoy.
Guarda: data/mfash_bt.json y data/mfash_ops.csv.gz. Uso: QUICK=1 (muestra) · TEST=1 (datos falsos)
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
OUT = os.path.join("data", "mfash_bt.json")
OPS = os.path.join("data", "mfash_ops.csv.gz")
H = {"M": 24, "W": 104, "D": 504}
MA = {"M": 10, "W": 40, "D": 200}
WATCH = sorted(set(IL.WATCH) | {"HIMS", "DUOL", "AMD", "CVNA", "PLTR", "APP", "RKLB", "ASTS", "HOOD", "SMCI",
                                "CELH", "MSTR", "NVDA", "SNDK", "AFRM", "SOFI", "UPST", "TSLA", "META", "NFLX"})
COLS = ["ticker", "tf", "entrada", "salida", "date", "xdate", "r", "velas", "maxr", "dd", "abierta"]
P = dict(per=60, mult=150.0, posy=2.5, red_len=26, red_pct=70.0, rise=3, win=8,
         ash_len=16, ash_s=4, fmin=30.0, cool=26)


def log(*a):
    print(*a, flush=True)


# ─────────────── indicador (port del Pine) ───────────────
def heikin(g):
    o, h, l, c = (g[k].values.astype(float) for k in ("o", "h", "l", "c"))
    hc = (o + h + l + c) / 4
    ho = np.empty_like(hc)
    ho[0] = (o[0] + c[0]) / 2
    for i in range(1, len(hc)):
        ho[i] = (ho[i - 1] + hc[i - 1]) / 2
    hh = np.maximum(h, np.maximum(ho, hc))
    hl = np.minimum(l, np.minimum(ho, hc))
    return ho, hh, hl, hc


def money_flow(g):
    ho, hh, hl, hc = heikin(g)
    r = hh - hl
    x = np.where(r == 0, 0.0, (hc - ho) / np.where(r == 0, 1, r) * P["mult"])
    return pd.Series(x, index=g.index).rolling(P["per"]).mean() - P["posy"]


def ash(g):
    c = g["c"]
    d = c.diff()
    b0, s0 = 0.5 * (d.abs() + d), 0.5 * (d.abs() - d)
    e = lambda x, n: x.ewm(span=n, adjust=False).mean()
    b, s = e(e(b0, P["ash_len"]), P["ash_s"]), e(e(s0, P["ash_len"]), P["ash_s"])
    return ((b - s) / (b + s).replace(0, np.nan) * 100).fillna(0)


def rmax(flag, n):
    return flag.astype(float).rolling(n, min_periods=1).max() > 0


def cooldown(flag, n):
    v = flag.values
    out = np.zeros(len(v), bool)
    last = -10 ** 9
    for i in range(len(v)):
        if v[i] and i - last >= n:
            out[i] = True
            last = i
    return pd.Series(out, index=flag.index)


def indicator(g, htf_ok=None):
    mf = money_flow(g)
    neg = (mf < 0)
    red_share = neg.astype(float).rolling(P["red_len"]).sum() / P["red_len"] * 100
    was_red = red_share.shift(1) >= P["red_pct"]
    rising = mf > mf.shift(P["rise"])
    rojo, rec, verde = neg & ~rising, neg & rising, mf >= 0
    base = rmax(was_red.fillna(False), P["win"])
    a = ash(g)
    a_verde = a > 0
    a_fuerte = a_verde & (a > a.shift()) & (a >= P["fmin"])
    a_gira = (IL.cross_up(a, pd.Series(0.0, index=g.index)) | (a_fuerte & ~a_fuerte.shift(1, fill_value=False))).fillna(False)
    mf_ok = base & (rec | verde)
    raw = ((a_gira & rmax(mf_ok, P["win"])) | (mf_ok & ~mf_ok.shift(1, fill_value=False) & rmax(a_gira, P["win"]) & a_verde)) & ~rojo
    if htf_ok is not None:
        raw = raw & htf_ok
    ent = cooldown(raw.fillna(False), P["cool"])
    grun = verde.astype(int).groupby((~verde).cumsum()).cumsum()
    sal = (IL.cross_dn(mf, pd.Series(0.0, index=g.index)) & (grun.shift() >= P["red_len"]) & ~a_verde).fillna(False)
    reent = cooldown((IL.cross_up(mf, pd.Series(0.0, index=g.index)) & a_verde & ~base & ~ent).fillna(False), P["cool"])
    return dict(mf=mf, rojo=rojo, rec=rec, verde=verde, ash=a, ent=ent, plus=ent & verde, sal=sal, reent=reent,
                mf0=IL.cross_dn(mf, pd.Series(0.0, index=g.index)).fillna(False),
                rojo_in=(rojo & ~rojo.shift(1, fill_value=False)))


def weekly_ok_on_daily(gw, gd):
    """MF semanal de la semana CERRADA anterior: no en rojo cayendo."""
    mf = money_flow(gw)
    bad = (mf < 0) & ~(mf > mf.shift(P["rise"]))
    s = pd.Series((~bad).values, index=gw.index)
    pos = s.index.searchsorted(gd.index, side="left") - 1           # última semana con fecha < día
    ok = np.where(pos >= 0, s.values[np.clip(pos, 0, None)], True)
    return pd.Series(ok, index=gd.index)


# ─────────────── simulación ───────────────
def next_true(f):
    n = len(f)
    arr = np.full(n + 1, n, dtype=int)
    for i in range(n - 1, -1, -1):
        arr[i] = i if f[i] else arr[i + 1]
    return arr


def first_below(c, i, lvl, lim):
    seg = c[i + 1:lim + 1]
    k = np.where(seg < lvl)[0]
    return i + 1 + k[0] if len(k) else None


def simulate(t, tf, g, I, extra_exits, rows):
    c, lo, v = g["c"].values, g["l"].values, g["v"].values
    n = len(c)
    k = {"M": 1, "W": 4.35, "D": 21}[tf]
    hi3 = g["h"].rolling(int(36 * k), min_periods=int(12 * k)).max().values
    exits = {"x_sal": I["sal"].values, "x_mf0": I["mf0"].values, "x_rojo": I["rojo_in"].values,
             "x_ma": IL.cross_dn(g["c"], g["c"].rolling(MA[tf]).mean()).fillna(False).values}
    exits.update(extra_exits)
    nxt = {x: next_true(f) for x, f in exits.items()}
    ent, plus = I["ent"].values, I["plus"].values
    volx = pd.Series(v).rolling(26).mean().values
    vspike = pd.Series(v >= 2 * volx).rolling(4, min_periods=1).max().values > 0
    E = {"ENT": np.where(ent)[0], "ENT_PLUS": np.where(plus)[0], "ENT_PLUS_VOL": np.where(plus & vspike)[0],
         "REENT": np.where(I["reent"].values)[0]}
    prev = pd.Series(ent).astype(float).shift().rolling(int(12 * k), min_periods=1).max().fillna(0).values > 0
    E["ENT_PRIMERA"] = np.where(ent & ~prev)[0]
    rng = np.random.default_rng(zlib.crc32((t + tf).encode()))
    nr = max(len(E["ENT"]), 2)
    E["AZAR"] = np.sort(rng.choice(np.arange(60, max(n - 2, 61)), size=min(nr, max(n - 62, 1)), replace=False))
    lowbase = pd.Series(lo).rolling(26, min_periods=5).min().shift(1).values
    # ACUM: tramos = ENTRADAs de un mismo suelo (12 meses desde la primera), máx 3
    acum = []
    for i0 in E["ENT_PRIMERA"]:
        tr = [i for i in E["ENT"] if i0 <= i <= i0 + int(12 * k)][:3]
        acum.append(tr)
    xnames = list(exits) + ["hold24"]
    if tf == "D":                                            # diario: menos combinaciones (memoria)
        xnames = ["x_sal", "x_mf0", "x_ma", "hold24"]
        E = {k_: v_ for k_, v_ in E.items() if k_ in ("ENT", "ENT_PLUS", "REENT", "AZAR")}
        acum = []

    def exit_idx(i, xn, stop_lvl):
        lim = min(i + (H[tf] if xn == "hold24" else H[tf] * 2), n - 1)
        j = lim if xn == "hold24" else min(nxt[xn][i + 1], lim)
        if stop_lvl is not None and not np.isnan(stop_lvl):
            js = first_below(c, i, stop_lvl, j)
            if js is not None and js < j:
                return js
        return j

    def rec(en, i, xn, j, r):
        mx = np.nanmax(c[i:min(i + H[tf], n - 1) + 1]) / c[i] - 1
        dd = c[i] / hi3[i] - 1 if hi3[i] > 0 else np.nan
        rows.append((t, tf, en, xn, g.index[i], g.index[j], round(r, 4), j - i, round(mx, 3),
                     round(float(dd), 3) if not np.isnan(dd) else np.nan, int(j == n - 1)))

    for en, idx in E.items():
        for i in idx:
            if i + 2 >= n or c[i] < 1:
                continue
            for xn in xnames:
                for st in (False, True):
                    j = exit_idx(i, xn, lowbase[i] if st else None)
                    rec(en, i, xn + ("+stop" if st else ""), j, c[j] / c[i] - 1)
    for tr in acum:
        i0 = tr[0]
        if i0 + 2 >= n or c[i0] < 1:
            continue
        for xn in xnames:
            for st in (False, True):
                j = exit_idx(i0, xn, lowbase[i0] if st else None)
                bought = [i for i in tr if i < j]
                r = float(np.mean([c[j] / c[i] - 1 for i in bought]))
                rec("ACUM", i0, xn + ("+stop" if st else ""), j, r)


def per_ticker(t, df, rows, starts):
    gd = pd.DataFrame({"o": df["Open"], "h": df["High"], "l": df["Low"], "c": df["Close"], "v": df["Volume"]})
    if (gd["c"] * gd["v"]).rolling(20).mean().iloc[-500:].median() < 1e6:
        return
    gw, gm = L.bars(df, "W-FRI"), L.bars(df, "ME")
    if len(gw) < 156:
        return
    Iw = indicator(gw)
    Id = indicator(gd, weekly_ok_on_daily(gw, gd)) if len(gd) > 750 else None
    # SALIDA? diaria llevada a la vela semanal en la que ocurre
    xsd = np.zeros(len(gw), bool)
    if Id is not None:
        for d in gd.index[Id["sal"].values]:
            p = gw.index.searchsorted(d)
            if p < len(gw):
                xsd[p] = True
    simulate(t, "W", gw, Iw, {"x_salD": xsd}, rows)
    if Id is not None:
        simulate(t, "D", gd, Id, {}, rows)
    if len(gm) >= 72:
        simulate(t, "M", gm, indicator(gm), {}, rows)
    if t in WATCH:
        for k in ("ent", "plus", "reent", "sal"):
            for d in gw.index[Iw[k].values]:
                starts.append((t, "W", k, str(pd.Timestamp(d).date()), round(float(gw["c"].loc[d]), 2)))


# ─────────────── negocio en la fecha de entrada ───────────────
def tag_fund(T):
    try:
        import rockets_research as RR
        ff = RR.fund_features()
    except Exception as e:
        log(f"⚠️ sin fundamentales: {e}")
        T["grupo"] = "SIN"
        return T
    ff = ff.dropna(subset=["filed"]).sort_values("filed")[["ticker", "filed", "rev_yoy", "nm", "nm_chg", "gm_chg",
                                                           "runway_y", "dil"]]
    T = T.copy()
    T["date"] = pd.to_datetime(T["date"]).astype("datetime64[ns]")
    ff["filed"] = pd.to_datetime(ff["filed"]).astype("datetime64[ns]")
    T = T.sort_values("date")
    T = pd.merge_asof(T, ff, left_on="date", right_on="filed", by="ticker", direction="backward",
                      tolerance=pd.Timedelta(days=200))
    cal = (T.rev_yoy >= 0.10) & ((T.runway_y > 1.5) | (T.nm > 0)) & (T.dil.fillna(0) < 0.15)
    mej = (T.dd <= -0.75) & ~cal & ((T.gm_chg > 0) | (T.nm_chg > 0.05))
    T["grupo"] = np.where(T.rev_yoy.isna() & T.nm.isna(), "SIN", np.where(cal, "CAL", np.where(mej, "MEJORA", "RESTO")))
    return T


# ─────────────── resumen ───────────────
def stats(z, tf):
    per = {"M": 12, "W": 52, "D": 252}[tf]
    yrs = z["velas"].sum() / per
    ann = float(np.exp(np.log1p(z["r"].clip(-0.99, 50)).sum() / yrs) - 1) if yrs > 0 else np.nan
    yr = z.groupby(pd.to_datetime(z["date"]).dt.year)["r"].median()
    return {"n": int(len(z)), "acierto": float((z.r > 0).mean()), "mediana": float(z.r.median()),
            "media": float(z.r.clip(-1, 20).mean()), "x3": float((z.r >= 2).mean()), "x5max": float((z.maxr >= 4).mean()),
            "muere50": float((z.r <= -0.5).mean()), "meses": float(z.velas.mean() * 12 / per),
            "anual_invertido": ann, "anos": f"{int((yr > 0).sum())}/{len(yr)}"}


def cartera(z, slots, start="2012-01-01"):
    z = z[pd.to_datetime(z["date"]) >= start].sort_values("date")
    if len(z) < 20:
        return None
    cash, pos, taken = 1.0, [], 0
    for d, xd, r in zip(pd.to_datetime(z["date"]), pd.to_datetime(z["xdate"]), z["r"]):
        still = []
        for (e, a, rr) in pos:
            if e <= d:
                cash += a * (1 + rr)
            else:
                still.append((e, a, rr))
        pos = still
        if len(pos) < slots:
            eq = cash + sum(a for _, a, _ in pos)
            a = min(eq / slots, cash)
            if a > 0:
                cash -= a
                pos.append((xd, a, r))
                taken += 1
    fin = cash + sum(a * (1 + rr) for _, a, rr in pos)
    yrs = (pd.to_datetime(z["xdate"]).max() - pd.Timestamp(start)).days / 365.25
    return {"cagr": float(fin ** (1 / yrs) - 1) if fin > 0 else -1.0, "x_final": float(fin), "ops": taken}


def summarize(T):
    res, port = {}, {}
    for (tf, en, xn), z in T.groupby(["tf", "entrada", "salida"]):
        for gr in ("TODO", "CAL", "MEJORA", "RESTO"):
            zz = z if gr == "TODO" else z[z.grupo == gr]
            if len(zz) >= 30:
                res[f"{tf}|{en}|{xn}|{gr}"] = stats(zz, tf)
    W = T[T.tf == "W"]
    for (en, xn), z in W.groupby(["entrada", "salida"]):
        for gr, slots in (("TODO", 10), ("CAL", 10), ("MEJORA", 33)):
            zz = z if gr == "TODO" else z[z.grupo == gr]
            p = cartera(zz, slots)
            if p:
                port[f"W|{en}|{xn}|{gr}"] = p
    for tf in ("W", "D", "M"):
        for gr in ("TODO", "CAL", "MEJORA"):
            log(f"\n════ {tf} · grupo {gr} — mejores entrada→salida (rentab. anual mientras invertido) ════")
            ks = sorted([k for k in res if k.startswith(tf + "|") and k.endswith("|" + gr) and "|AZAR|" not in k],
                        key=lambda k: -res[k]["anual_invertido"])
            for k in ks[:15]:
                d = res[k]
                az = res.get(f"{tf}|AZAR|{k.split('|')[2]}|{gr}", {})
                log(f"   {k.split('|')[1]:13} {k.split('|')[2]:12} n {d['n']:5} acierto {d['acierto']:4.0%} mediana {d['mediana']:+6.0%} "
                    f"×3 {d['x3']:4.0%} muere50 {d['muere50']:4.0%} meses {d['meses']:4.1f} anual {d['anual_invertido']:+6.1%} "
                    f"(azar {az.get('anual_invertido', np.nan):+6.1%}) años {d['anos']}")
    log("\n════ CARTERAS SEMANALES (2012-hoy, 10 huecos; MEJORA 33 huecos del 3%) — top 25 por rentabilidad compuesta ════")
    for k in sorted(port, key=lambda k: -port[k]["cagr"])[:25]:
        log(f"   {k:45} {port[k]['cagr']:+6.1%}/año  ×{port[k]['x_final']:.1f}  ops {port[k]['ops']}")
    log("   — AZAR —")
    for k in [k for k in port if "|AZAR|" in k and k.split("|")[2] in ("x_sal", "hold24", "x_ma")]:
        log(f"   {k:45} {port[k]['cagr']:+6.1%}/año  ×{port[k]['x_final']:.1f}")
    return res, port


def run():
    test = os.environ.get("TEST") == "1"
    if test:
        batches = [None]
    else:
        mk = L.universe()
        tick = sorted(set(t for t, m in mk.items() if m == "Acciones"))
        if os.environ.get("QUICK") == "1":
            rng = np.random.default_rng(1)
            tick = sorted(rng.choice(tick, size=min(400, len(tick)), replace=False).tolist())
        tick = sorted(set(tick) | set(WATCH))
        log(f"Acciones: {len(tick)}")
        batches = [tick[i:i + 80] for i in range(0, len(tick), 80)]
    rows, starts, parts = [], [], []
    t0 = time.time()
    for bi, b in enumerate(batches):
        px = IL.fake_prices() if b is None else L.load_prices(b)
        for t, df in px.items():
            try:
                per_ticker(t, df, rows, starts)
            except Exception as e:
                log(f"   ⚠️ {t}: {str(e)[:120]}")
        if rows:
            z = pd.DataFrame(rows, columns=COLS)
            for c_ in ("ticker", "tf", "entrada", "salida"):
                z[c_] = z[c_].astype("category")
            parts.append(z)
            rows = []
        if bi % 10 == 0:
            log(f"   lote {bi + 1}/{len(batches)} · {sum(len(x) for x in parts)} filas · {time.time() - t0:.0f}s")
    T = pd.concat(parts, ignore_index=True)
    for c_ in ("ticker", "tf", "entrada", "salida"):
        T[c_] = T[c_].astype(str)
    T = tag_fund(T)
    os.makedirs("data", exist_ok=True)
    T[T.tf == "W"].drop(columns=["abierta"]).to_csv(OPS, index=False, compression="gzip")
    log(f"✅ {OPS} (solo semanal): {len(T)} filas en total · {os.path.getsize(OPS) / 1e6:.1f} MB · grupos {T.groupby('grupo').size().to_dict()}")
    res, port = summarize(T)
    S = pd.DataFrame(starts, columns=["t", "tf", "k", "d", "precio"])
    log("\n════ Señales semanales en las vigiladas ════")
    for t in WATCH:
        z = S[S.t == t]
        if len(z):
            log(f"  {t:5} " + " · ".join(f"{k}: {', '.join(f'{a}@{p}' for a, p in zip(g.d.tolist()[-6:], g.precio.tolist()[-6:]))}"
                                         for k, g in z.groupby('k')))
    with open(OUT, "w") as f:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "params": P, "res": res, "carteras": port,
                   "vigiladas": S.to_dict("records")}, f, ensure_ascii=False, default=float)


if __name__ == "__main__":
    run()
