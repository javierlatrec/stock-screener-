"""
mercados_lab.py — La zona de ruido en otros mercados + hueco de apertura + el tiempo en Nueva York
=================================================================================================
1) Zona de ruido (original y "con peso" de tendencia) en: Nasdaq (QQQ→MNQ), S&P (SPY→MES), Russell (IWM→M2K),
   Dow (DIA→MYM), semis (SMH), energía (XLE), bancos (XLF), oro (GLD→MGC), bonos (TLT→ZB), petróleo (USO→MCL).
   Correlaciones entre ellos y cartera con los que funcionan (elegidos solo con 2016-21).
2) Hueco de apertura: abre en rojo → corto hasta el cierre (y al revés), con varios umbrales, en todos.
3) El tiempo en Nueva York (Central Park): sol, lluvia, temperatura rara → ¿cambia el día del Nasdaq o la zona de ruido?
Entreno 2016-2021, prueba 2022→.  Informe: docs/lab/mercados.html
"""
import json
import os
import time

import numpy as np
import pandas as pd

import indice_btc_lab as IB
import intradia_lab as ID
import ruido_lab as RL

CORTE = pd.Timestamp("2022-01-01")
HTML = os.path.join("docs", "lab", "mercados.html")
OUT = os.path.join("data", "mercados_lab.json")
MERC = {"QQQ": ("Nasdaq", 0.00003), "SPY": ("S&P 500", 0.00003), "IWM": ("Russell 2000", 0.00004), "DIA": ("Dow Jones", 0.00004),
        "SMH": ("Semiconductores", 0.00006), "XLE": ("Energía", 0.00006), "XLF": ("Bancos", 0.00006),
        "GLD": ("Oro", 0.00004), "TLT": ("Bonos 20 años", 0.00004), "USO": ("Petróleo", 0.00008)}
BASE = {"freq": 30, "mult": 1.0, "look": 14, "salida": "vwap", "tend": "no", "comida": False}
PESO = dict(BASE, tend="peso")


def log(*a):
    print(*a, flush=True)


def sh(r):
    r = r.dropna()
    return round(float(r.mean() / r.std() * np.sqrt(252)), 2) if len(r) > 50 and r.std() > 0 else 0.0


def met(r):
    m = IB.metricas(r.fillna(0), 252)
    m.update({"entreno": sh(r[r.index < CORTE]), "prueba": sh(r[r.index >= CORTE])})
    return m


def tiempo_nyc(test, dias):
    if test:
        rng = np.random.default_rng(3)
        return pd.DataFrame({"sol": rng.uniform(0, 12, len(dias)), "lluvia": rng.exponential(2, len(dias)), "temp": rng.normal(13, 9, len(dias))}, index=dias)
    import requests
    r = requests.get("https://archive-api.open-meteo.com/v1/archive", timeout=60, params={
        "latitude": 40.78, "longitude": -73.97, "start_date": "2016-01-01", "end_date": (pd.Timestamp.now() - pd.Timedelta(days=7)).strftime("%Y-%m-%d"),
        "daily": "sunshine_duration,precipitation_sum,temperature_2m_mean", "timezone": "America/New_York"})
    r.raise_for_status()
    j = r.json()["daily"]
    w = pd.DataFrame({"sol": np.array(j["sunshine_duration"], float) / 3600, "lluvia": j["precipitation_sum"], "temp": j["temperature_2m_mean"]},
                     index=pd.to_datetime(j["time"]))
    return w.reindex(dias)


def run():
    test = os.environ.get("TEST") == "1"
    t0 = time.time()
    R, H, bloques, res = {}, {}, [], {"ruido": {}, "hueco": {}, "tiempo": {}}
    datos = {}
    for i, (s, (nom, coste)) in enumerate(MERC.items()):
        try:
            df = ID.falsos(20 + i) if test else ID.alpaca(s)
        except Exception as e:
            log(f"{s}: sin datos ({e})")
            continue
        X, dias = ID.matrices(df)
        P = RL.Prep(X, dias)
        datos[s] = (X, dias)
        rb, rp = RL.ruido(P, BASE, coste), RL.ruido(P, PESO, coste)
        R[s] = rp
        res["ruido"][s] = {"original": met(rb), "con_peso": met(rp)}
        log(f"{nom:16s} ({s}) zona de ruido  original: entreno {res['ruido'][s]['original']['entreno']:5.2f} prueba {res['ruido'][s]['original']['prueba']:5.2f}"
            f" | con peso: entreno {res['ruido'][s]['con_peso']['entreno']:5.2f} prueba {res['ruido'][s]['con_peso']['prueba']:5.2f} dd {res['ruido'][s]['con_peso'].get('maxdd')}")
        # hueco de apertura → hasta el cierre
        o, c = X["o"][:, 0], X["c"][:, -1]
        ca = np.r_[np.nan, c[:-1]]
        hueco = o / ca - 1
        ent = c / X["c"][:, 1] - 1                      # entra al minuto 1
        vol = pd.Series(c / ca - 1).rolling(14).std().shift(1).values
        lev = np.clip(0.02 / vol, 0, 4)
        res["hueco"][s] = {}
        for u in (0.0, 0.003, 0.006, 0.01):
            for modo, sg in (("seguir", 1), ("contra", -1)):
                pos = np.where(hueco > u, 1, np.where(hueco < -u, -1, 0)) * sg
                r = pd.Series(np.nan_to_num(pos * ent * lev - 2 * coste * np.abs(pos) * lev), index=dias)
                res["hueco"][s][f"{modo} >{u:.1%}"] = {"entreno": sh(r[r.index < CORTE]), "prueba": sh(r[r.index >= CORTE])}
                # solo abre en rojo → corto
                pr = np.where(hueco < -u, -1, 0) * sg
                r2 = pd.Series(np.nan_to_num(pr * ent * lev - 2 * coste * np.abs(pr) * lev), index=dias)
                res["hueco"][s][f"solo rojo, {modo} >{u:.1%}"] = {"entreno": sh(r2[r2.index < CORTE]), "prueba": sh(r2[r2.index >= CORTE])}
        mejor = max(res["hueco"][s].items(), key=lambda kv: kv[1]["entreno"])
        log(f"{'':16s} hueco de apertura, mejor en entreno: {mejor[0]} → entreno {mejor[1]['entreno']} prueba {mejor[1]['prueba']}")
        log(f"   ({time.time() - t0:.0f}s)")

    # correlaciones y cartera de zona de ruido
    D = pd.concat(R, axis=1).fillna(0)
    corr = D.corr().round(2)
    log("\nCORRELACIÓN entre zonas de ruido (con peso):\n" + corr.to_string())
    res["correlacion"] = corr.to_dict()
    elegidos = [s for s in D if res["ruido"][s]["con_peso"]["entreno"] > 0.5]
    log(f"\nElegidos con 2016-21 (Sharpe entreno > 0,5): {elegidos}")
    curvas = []
    if "QQQ" in D:
        q = D["QQQ"]
        res["solo_QQQ"] = met(q)
        curvas.append(("Solo Nasdaq", q))
    if elegidos:
        Ent = D[elegidos][D.index < CORTE]
        w = 1 / Ent.std()
        w = w / w.sum()
        cart = (D[elegidos] * w).sum(axis=1)
        cart = cart * (q[q.index < CORTE].std() / cart[cart.index < CORTE].std()) if "QQQ" in D else cart
        res["cartera"] = met(cart)
        res["cartera_pesos"] = w.round(3).to_dict()
        log(f"CARTERA zona de ruido multi-mercado (mismo riesgo que solo Nasdaq): {res['cartera']}")
        log(f"   solo Nasdaq: {res.get('solo_QQQ')}")
        curvas.append((f"Cartera {len(elegidos)} mercados", cart))
    bloques.append({"titulo": "Zona de ruido: solo Nasdaq frente a varios mercados (mismo riesgo)",
                    "series": [{"n": n, "curva": IB.curva(r)} for n, r in curvas],
                    "filas": [{"n": n, "m": met(r), "e": met(r)["entreno"], "p": met(r)["prueba"]} for n, r in curvas]})
    bloques.append({"titulo": "Zona de ruido en cada mercado (con peso de tendencia)",
                    "series": [{"n": MERC[s][0], "curva": IB.curva(D[s])} for s in D],
                    "filas": [{"n": MERC[s][0], "m": res["ruido"][s]["con_peso"], "e": res["ruido"][s]["con_peso"]["entreno"], "p": res["ruido"][s]["con_peso"]["prueba"]} for s in D]})

    # el tiempo en Nueva York
    if "QQQ" in datos:
        X, dias = datos["QQQ"]
        try:
            W = tiempo_nyc(test, dias)
            dia = pd.Series(X["c"][:, -1] / X["o"][:, 0] - 1, index=dias)
            log("\nEL TIEMPO EN NUEVA YORK → Nasdaq de apertura a cierre (media diaria %, entreno | prueba) y zona de ruido (Sharpe):")
            temp_anom = W["temp"] - W["temp"].rolling(30, min_periods=10).mean()
            grupos = {
                "mucho sol (>8 h)": W["sol"] > 8, "poco sol (<3 h)": W["sol"] < 3,
                "llueve (>2 mm)": W["lluvia"] > 2, "no llueve": W["lluvia"] <= 0.1,
                "más calor de lo normal (+4 °C)": temp_anom > 4, "más frío de lo normal (−4 °C)": temp_anom < -4,
            }
            for g, m in grupos.items():
                m = m.fillna(False)
                fila = {}
                for nom_p, sel in (("entreno", dia.index < CORTE), ("prueba", dia.index >= CORTE)):
                    x = dia[m & sel]
                    t = x.mean() / (x.std() / np.sqrt(len(x))) if len(x) > 10 else 0
                    zr = R["QQQ"][m & sel] if "QQQ" in R else pd.Series(dtype=float)
                    fila[nom_p] = {"dias": int(len(x)), "media_%": round(float(x.mean() * 100), 3), "t": round(float(t), 2), "ruido_sharpe": sh(zr.reindex(dia.index[m & sel]))}
                res["tiempo"][g] = fila
                log(f"  {g:34s} entreno {fila['entreno']['media_%']:+.3f}% (t {fila['entreno']['t']:+.1f}, n {fila['entreno']['dias']}) ruido {fila['entreno']['ruido_sharpe']:+.2f} | "
                    f"prueba {fila['prueba']['media_%']:+.3f}% (t {fila['prueba']['t']:+.1f}) ruido {fila['prueba']['ruido_sharpe']:+.2f}")
            log(f"  (todos los días: entreno {dia[dia.index < CORTE].mean() * 100:+.3f}% | prueba {dia[dia.index >= CORTE].mean() * 100:+.3f}%)")
        except Exception as e:
            log(f"Tiempo no disponible: {e}")

    IB.HTML = HTML
    IB.informe(bloques)
    h = open(HTML).read().replace("Índice y Bitcoin: sistemas contra comprar y mantener", "Zona de ruido en varios mercados").replace("<title>Índice y Bitcoin", "<title>Mercados")
    open(HTML, "w").write(h)
    with open(OUT, "w") as fh:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), **res}, fh, ensure_ascii=False, default=str)
    log(f"\nGuardado {OUT} y {HTML} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    run()
