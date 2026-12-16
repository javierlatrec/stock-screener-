"""
descubrir_lab.py — Buscar patrones intradía NUEVOS en el Nasdaq (QQQ / MNQ), sin partir de estrategias conocidas
==============================================================================================================
Idea: en vez de probar indicadores de libro, medimos en cada media hora del día un montón de "situaciones"
(cuánto lleva el día, la última media hora, el hueco, ayer, distancia al VWAP, volumen raro, si los
semiconductores o las small caps van por delante o por detrás, qué hacen los bonos, régimen de volatilidad,
día de la semana, cambio de mes…) y miramos qué pasa DESPUÉS (la siguiente media hora, hasta el cierre y
la noche). Dos formas:
  A) reglas simples: "cuando X está en su 20 % más alto/bajo a tal hora → largo/corto"
  B) modelo de aprendizaje automático (árboles) que combina todo, reentrenado cada año solo con el pasado
Protecciones contra engañarnos (cuantas más cosas pruebas, más "ganadoras" falsas salen):
  1. Tres periodos: DESCUBRIR 2016-2021 → VALIDAR 2022-2023 → RESERVA 2024-2026 (no se mira hasta el final)
  2. Umbral de suerte: se repite la búsqueda con los datos barajados; lo que no supera a la suerte no vale
  3. Costes de futuros MNQ (0,3 pb por lado) y entrada un minuto después de la señal
Informe: docs/lab/descubrir.html
"""
import json
import os
import time

import numpy as np
import pandas as pd

import indice_btc_lab as IB
import intradia_lab as ID

COSTE = 0.00003
F1, F2 = pd.Timestamp("2022-01-01"), pd.Timestamp("2024-01-01")
HTML = os.path.join("docs", "lab", "descubrir.html")
OUT = os.path.join("data", "descubrir_lab.json")
SIMS = ["QQQ", "IWM", "SMH", "TLT"]
K = list(range(1, 13))          # decisiones a las 10:00, 10:30 … 15:30 (k = medias horas desde la apertura)


def log(*a):
    print(*a, flush=True)


def hora(k):
    m = 30 * k
    return f"{9 + (30 + m) // 60}:{(30 + m) % 60:02d}"


def cargar(test):
    M = {}
    for i, s in enumerate(SIMS):
        df = ID.falsos(10 + i) if test else ID.alpaca(s)
        X, dias = ID.matrices(df)
        M[s] = (X, dias)
    dias = M["QQQ"][1]
    for s in SIMS[1:]:
        X, d = M[s]
        idx = pd.Index(d).get_indexer(dias)
        ok = idx >= 0
        Y = {}
        for k_, v in X.items():
            a = np.full((len(dias), ID.NMIN), np.nan)
            a[ok] = v[idx[ok]]
            Y[k_] = a
        M[s] = (Y, dias)
    return M, dias


def construir(M, dias):
    """Devuelve rasgos[(nombre, k)] -> vector por día, objetivos[(horizonte, k)] -> vector por día."""
    X = M["QQQ"][0]
    o, c, h, l, v = X["o"], X["c"], X["h"], X["l"], X["v"]
    n = len(dias)
    ap = o[:, 0]
    cd = c[:, -1]
    ca = np.r_[np.nan, cd[:-1]]
    ap_sig = np.r_[ap[1:], np.nan]
    vw = np.cumsum(c * v, axis=1) / np.maximum(np.cumsum(v, axis=1), 1)
    hmax = np.fmax.accumulate(h, axis=1)
    lmin = np.fmin.accumulate(l, axis=1)
    ret_d = cd / ca - 1
    vol14 = pd.Series(ret_d).rolling(14).std().shift(1).values
    vol_reg = vol14 / pd.Series(vol14).rolling(250, min_periods=100).median().values
    ma20 = pd.Series(cd).rolling(20).mean().values
    dist20 = np.r_[np.nan, (cd / ma20 - 1)[:-1]]
    ayer = np.r_[np.nan, ret_d[:-1]]
    ayer_fin = np.r_[np.nan, (cd / c[:, 359] - 1)[:-1]]
    hueco = ap / ca - 1
    vol_slot = {}
    otros = {s: M[s][0]["c"] for s in SIMS[1:]}
    otros_ap = {s: M[s][0]["o"][:, 0] for s in SIMS[1:]}
    dsem = pd.DatetimeIndex(dias).dayofweek.values.astype(float)
    mes = pd.DatetimeIndex(dias).month.values
    pos_mes = np.zeros(n)
    for i in range(n):           # días hasta / desde cambio de mes
        if i + 1 < n and mes[i + 1] != mes[i]:
            pos_mes[i] = 1          # último día
        if i > 0 and mes[i - 1] != mes[i]:
            pos_mes[i] = 2          # primer día
    F, T = {}, {}
    lev = np.clip(0.02 / vol14, 0, 4)
    for k in K + [13]:
        m = 30 * k - 1               # último minuto conocido
        e = min(m + 1, ID.NMIN - 1)  # se entra un minuto después
        px = c[:, m]
        r_dia = px / ap - 1
        g = {
            "lleva el día": r_dia,
            "última media hora": px / c[:, m - 30] - 1 if k > 1 else px / ap - 1,
            "hueco de apertura": hueco,
            "ayer": ayer,
            "última media hora de ayer": ayer_fin,
            "distancia al VWAP": px / vw[:, m] - 1,
            "posición en el rango del día": (px - lmin[:, m]) / np.maximum(hmax[:, m] - lmin[:, m], 1e-9),
            "rango del día vs normal": (hmax[:, m] - lmin[:, m]) / ap,
            "volumen última media hora vs normal": v[:, m - 29:m + 1].sum(1),
            "régimen de volatilidad": vol_reg,
            "distancia a la media de 20 días": dist20,
            "Nasdaq vs small caps (IWM)": r_dia - (otros["IWM"][:, m] / otros_ap["IWM"] - 1),
            "semis (SMH) vs Nasdaq hoy": (otros["SMH"][:, m] / otros_ap["SMH"] - 1) - r_dia,
            "semis vs Nasdaq última media hora": ((otros["SMH"][:, m] / otros["SMH"][:, max(m - 30, 0)] - 1) - (px / c[:, max(m - 30, 0)] - 1)),
            "bonos (TLT) hoy": otros["TLT"][:, m] / otros_ap["TLT"] - 1,
            "día de la semana": dsem,
            "cambio de mes": pos_mes,
        }
        # rango y volumen relativos a la media de los 20 días anteriores a la misma hora
        for nom in ("rango del día vs normal", "volumen última media hora vs normal"):
            x = g[nom]
            g[nom] = x / pd.Series(x).rolling(20, min_periods=10).mean().shift(1).values
        for nom, x in g.items():
            F[(nom, k)] = x
        if k <= 12:
            if k < 12:
                T[("siguiente media hora", k)] = (c[:, m + 30] / c[:, e] - 1, lev)
            T[("hasta el cierre", k)] = (cd / c[:, e] - 1, lev)
        else:
            T[("la noche (cierre → apertura)", 13)] = (ap_sig / cd - 1, lev)
    return F, T


def sharpe(r):
    r = r[np.isfinite(r)]
    if len(r) < 50 or r.std() == 0:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(252))


def reglas(F, T, dias, barajar=None):
    """Para cada (rasgo, hora, horizonte, extremo) mide el Sharpe en DESCUBRIR; dirección elegida ahí."""
    d = pd.DatetimeIndex(dias)
    A = d < F1
    res = []
    for (hz, k), (y, lev) in T.items():
        yy = y.copy()
        if barajar is not None:
            pa = np.where(A)[0]
            yy[pa] = yy[barajar.permutation(pa)]
        for (nom, kf), x in F.items():
            if kf != k:
                continue
            xa = x[A & np.isfinite(x)]
            if len(xa) < 300:
                continue
            if nom in ("día de la semana", "cambio de mes"):
                cortes = [("=", v) for v in np.unique(xa)]
            else:
                q20, q80 = np.nanquantile(xa, [0.2, 0.8])
                cortes = [("<", q20), (">", q80)]
            for op, u in cortes:
                cond = (x == u) if op == "=" else (x < u) if op == "<" else (x > u)
                cond = cond & np.isfinite(x) & np.isfinite(yy) & np.isfinite(lev)
                ra = np.where(cond & A, yy * lev, 0.0)[A]
                dirc = 1.0 if ra.sum() >= 0 else -1.0
                r = np.where(cond, dirc * yy * lev - 2 * COSTE * lev, 0.0)
                r = np.nan_to_num(r)
                res.append({"rasgo": nom, "k": k, "hz": hz, "op": op, "u": float(u), "dir": dirc,
                            "s_desc": sharpe(r[A]), "n": int((cond & A).sum()), "_r": r})
    return res


def modelo(F, T, dias):
    """Árboles con todos los rasgos; para cada año se entrena solo con los años anteriores."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    d = pd.DatetimeIndex(dias)
    años = d.year.values
    nombres = sorted({n for n, _ in F})
    out = np.zeros(len(dias))
    filas_X, filas_y, filas_i, filas_k = [], [], [], []
    for (hz, k), (y, lev) in T.items():
        if hz != "hasta el cierre":
            continue
        Xk = np.column_stack([F[(n, k)] for n in nombres] + [np.full(len(dias), k)])
        filas_X.append(Xk)
        filas_y.append(y)
        filas_i.append(np.arange(len(dias)))
        filas_k.append(np.full(len(dias), k))
    Xa, ya, ia, ka = np.vstack(filas_X), np.concatenate(filas_y), np.concatenate(filas_i), np.concatenate(filas_k)
    lev = T[("hasta el cierre", 1)][1]
    pred = np.full(len(ya), np.nan)
    for a in range(2019, años.max() + 1):
        ent = (años[ia] < a) & np.isfinite(ya)
        pru = años[ia] == a
        if ent.sum() < 1000 or pru.sum() == 0:
            continue
        m = HistGradientBoostingRegressor(max_depth=3, learning_rate=0.03, max_iter=200, min_samples_leaf=200, l2_regularization=1.0)
        m.fit(Xa[ent], np.clip(ya[ent], -0.03, 0.03))
        pred[pru] = m.predict(Xa[pru])
    # un trade por día: a la primera hora en que la predicción supera el umbral (umbral = percentil 90 del entreno)
    umbral = np.nanquantile(np.abs(pred[años[ia] < 2022]), 0.9) if np.isfinite(pred[años[ia] < 2022]).any() else np.nan
    hecho = np.zeros(len(dias), bool)
    for k in K:
        sel = (ka == k) & np.isfinite(pred) & (np.abs(pred) > umbral)
        for j in np.where(sel)[0]:
            i = ia[j]
            if hecho[i] or not np.isfinite(ya[j]) or not np.isfinite(lev[i]):
                continue
            out[i] = np.sign(pred[j]) * ya[j] * lev[i] - 2 * COSTE * lev[i]
            hecho[i] = True
    return out


def met(r, dias):
    s = pd.Series(r, index=dias).fillna(0)
    return IB.met(s) if hasattr(IB, "met") else {}


def resumen(r, dias):
    s = pd.Series(np.nan_to_num(r), index=dias)
    eq = (1 + s).cumprod()
    años = len(s) / 252
    return {"cagr": round(float(eq.iloc[-1] ** (1 / años) - 1), 3), "maxdd": round(float((eq / eq.cummax() - 1).min()), 3),
            "sharpe": round(sharpe(s.values), 2),
            "desc": round(sharpe(s[s.index < F1].values), 2), "valid": round(sharpe(s[(s.index >= F1) & (s.index < F2)].values), 2),
            "reserva": round(sharpe(s[s.index >= F2].values), 2), "dias_operados": round(float((s != 0).mean()), 2)}


def run():
    test = os.environ.get("TEST") == "1"
    t0 = time.time()
    M, dias = cargar(test)
    F, T = construir(M, dias)
    d = pd.DatetimeIndex(dias)
    V = (d >= F1) & (d < F2)
    R = d >= F2
    log(f"{len(dias)} días, {len(F)} rasgos×hora, {len(T)} objetivos ({time.time() - t0:.0f}s)")

    # ── A) reglas simples
    res = reglas(F, T, dias)
    log(f"Reglas probadas: {len(res)}")
    # umbral de suerte: mejor Sharpe de DESCUBRIR con los datos barajados (10 veces)
    rng = np.random.default_rng(1)
    suerte = []
    for i in range(10):
        rb = reglas(F, T, dias, barajar=rng)
        suerte.append(max(x["s_desc"] for x in rb))
        log(f"  barajado {i + 1}: mejor Sharpe por pura suerte {suerte[-1]:.2f}")
    umbral = float(np.mean(suerte))
    log(f"UMBRAL DE SUERTE (descubrir): {umbral:.2f}")
    for x in res:
        x["s_valid"] = sharpe(x["_r"][V])
        x["s_res"] = sharpe(x["_r"][R])
    res.sort(key=lambda x: -x["s_desc"])
    log("\nMEJORES EN DESCUBRIR (2016-21) → VALIDAR (22-23) → RESERVA (24-26):")
    for x in res[:25]:
        log(f"  {x['hz']:28s} {hora(x['k']):>5s} {x['rasgo']:38s} {x['op']}{x['u']:+.4f} {'LARGO' if x['dir'] > 0 else 'CORTO':5s} "
            f"n={x['n']:4d} | desc {x['s_desc']:.2f} valid {x['s_valid']:.2f} reserva {x['s_res']:.2f}")
    superan = [x for x in res if x["s_desc"] > umbral and x["s_valid"] > 0.5]
    log(f"\nSuperan la suerte en DESCUBRIR y aguantan en VALIDAR: {len(superan)}")
    for x in superan:
        log(f"  ✓ {x['hz']:28s} {hora(x['k']):>5s} {x['rasgo']:38s} {x['op']}{x['u']:+.4f} {'LARGO' if x['dir'] > 0 else 'CORTO'} | "
            f"desc {x['s_desc']:.2f} valid {x['s_valid']:.2f} → RESERVA {x['s_res']:.2f}")
    # también las 20 mejores de descubrir que aguantan validación aunque no superen el umbral (orientativo)
    casi = [x for x in res[:200] if x["s_valid"] > 0.5][:20]
    log(f"\nDe las 200 mejores de DESCUBRIR, siguen bien en VALIDAR: {len([x for x in res[:200] if x['s_valid'] > 0.5])}; "
        f"media en RESERVA de esas: {np.mean([x['s_res'] for x in casi]) if casi else 0:.2f}")
    # cartera de reglas que pasan (o de las casi, si no pasa ninguna)
    base = superan or casi
    bloques, out = [], {"umbral_suerte": umbral, "probadas": len(res)}
    if base:
        rc = np.mean([x["_r"] for x in base], axis=0)
        rc = rc * (0.15 / 16) / max(np.std(rc[d < F2]), 1e-9)
        out["cartera_reglas"] = resumen(rc, dias)
        log(f"\nCARTERA de {len(base)} reglas ({'superan suerte' if superan else 'orientativa'}): {out['cartera_reglas']}")
        bloques.append({"titulo": f"Cartera de {len(base)} reglas nuevas ({'superan la suerte' if superan else 'orientativa, no superan la suerte'})",
                        "series": [{"n": "Reglas", "curva": IB.curva(pd.Series(rc, index=dias))}],
                        "filas": [{"n": "Reglas", "m": {k_: out['cartera_reglas'][k_] for k_ in ('cagr', 'maxdd', 'sharpe')},
                                   "e": out["cartera_reglas"]["desc"], "p": out["cartera_reglas"]["reserva"]}]})
    out["reglas"] = [{k_: v for k_, v in x.items() if k_ != "_r"} for x in res[:60]]

    # ── B) modelo de árboles
    try:
        rm = modelo(F, T, dias)
        out["modelo"] = resumen(rm, dias)
        log(f"\nMODELO (árboles, reentreno anual, operando desde 2019): {out['modelo']}")
        bloques.append({"titulo": "Modelo de aprendizaje automático (árboles)", "series": [{"n": "Modelo", "curva": IB.curva(pd.Series(rm, index=dias)[d >= pd.Timestamp('2019-01-01')])}],
                        "filas": [{"n": "Modelo", "m": {k_: out['modelo'][k_] for k_ in ('cagr', 'maxdd', 'sharpe')}, "e": out["modelo"]["valid"], "p": out["modelo"]["reserva"]}]})
    except Exception as e:
        log(f"Modelo no disponible: {e}")
    bh = pd.Series(M["QQQ"][0]["c"][:, -1], index=dias).pct_change().fillna(0)
    bloques.append({"titulo": "Referencia: comprar y mantener QQQ", "series": [{"n": "QQQ", "curva": IB.curva(bh)}],
                    "filas": [{"n": "QQQ", "m": IB.metricas(bh, 252), "e": None, "p": None}]})
    IB.HTML = HTML
    IB.informe(bloques)
    h = open(HTML).read().replace("Índice y Bitcoin: sistemas contra comprar y mantener", "Descubrir patrones intradía nuevos en el Nasdaq").replace("<title>Índice y Bitcoin", "<title>Descubrir")
    open(HTML, "w").write(h)
    with open(OUT, "w") as fh:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), **out}, fh, ensure_ascii=False, default=str)
    log(f"\nGuardado {OUT} y {HTML} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    run()
