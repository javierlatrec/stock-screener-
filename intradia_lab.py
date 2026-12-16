"""
intradia_lab.py — Estrategias INTRADÍA en el S&P 500 (SPY) y Nasdaq (QQQ), largo y corto, sin dormir con posición
====================================================================================================================
Datos: velas de 1 minuto de Alpaca (secretos ALPACA_KEY / ALPACA_SECRET) desde 2016, sesión 9:30-16:00 Nueva York.
Estrategias (todas cierran al final del día; las que van con apalancamiento lo limitan a 4x):
  RUIDO     "Beat the Market" (Zarattini, Aziz y Barbon 2024): banda con el movimiento medio de los últimos 14 días a esa
            hora; cada 30 min, si el precio sale por arriba → largo, por abajo → corto; sale si vuelve dentro de la banda o
            cruza el VWAP; tamaño para una volatilidad diaria del 2 %.
  ORB5      ruptura de la primera vela de 5 min (Zarattini y Aziz 2023): si la primera vela es verde → largo, roja → corto;
            stop en el otro extremo de la vela, objetivo 10 R o cierre; arriesga el 1 % por operación.
  PRIMERA30 momentum de la primera media hora (Gao et al. 2018): la dirección de 9:30-10:00 se sigue
            (a) de 10:00 al cierre, (b) solo en la última media hora (15:30-16:00).
  HUECO     si abre > 0,3 % por encima/debajo del cierre anterior: (a) seguir el hueco hasta el cierre, (b) ir en contra.
Coste: 1 punto básico (0,01 %) por lado sobre lo operado (comisión + deslizamiento; los futuros MES/MNQ cuestan algo menos).
ENTRENO 2016-2021, PRUEBA 2022→. Se mide también qué hace en los días que el índice cae más de un 1 %.
Informe: docs/lab/intradia.html · Uso: TEST=1 datos falsos.
"""
import json
import os
import time

import numpy as np
import pandas as pd

OUT = os.path.join("data", "intradia_lab.json")
HTML = os.path.join("docs", "lab", "intradia.html")
COSTE = 0.0001
CORTE = pd.Timestamp("2022-01-01")
NMIN = 390


def log(*a):
    print(*a, flush=True)


# ─── datos ───────────────────────────────────────────────────────────
def alpaca(sym):
    import requests
    H = {"APCA-API-KEY-ID": os.environ["ALPACA_KEY"], "APCA-API-SECRET-KEY": os.environ["ALPACA_SECRET"]}
    fin = (pd.Timestamp.now("UTC") - pd.Timedelta(days=1)).strftime("%Y-%m-%dT00:00:00Z")
    filas, tok, feed = [], None, "sip"
    while True:
        p = {"symbols": sym, "timeframe": "1Min", "start": "2016-01-01T00:00:00Z", "end": fin, "limit": 10000,
             "adjustment": "all", "feed": feed, "sort": "asc"}
        if tok:
            p["page_token"] = tok
        for k in range(5):
            try:
                r = requests.get("https://data.alpaca.markets/v2/stocks/bars", headers=H, params=p, timeout=60)
                if r.status_code == 403 and feed == "sip":
                    log("   sin permiso para SIP, uso IEX")
                    feed = "iex"
                    p["feed"] = feed
                    continue
                if r.status_code == 429:
                    time.sleep(5)
                    continue
                r.raise_for_status()
                break
            except Exception as e:
                if k == 4:
                    raise
                time.sleep(3)
        j = r.json()
        filas += j.get("bars", {}).get(sym, []) or []
        tok = j.get("next_page_token")
        if not tok:
            break
    df = pd.DataFrame(filas)
    df["t"] = pd.to_datetime(df["t"], utc=True).dt.tz_convert("America/New_York")
    df = df.set_index("t")[["o", "h", "l", "c", "v"]]
    log(f"{sym}: {len(df)} velas de 1 min ({feed}) {df.index[0]:%Y-%m-%d} → {df.index[-1]:%Y-%m-%d}")
    return df


def falsos(seed):
    rng = np.random.default_rng(seed)
    dias = pd.bdate_range("2016-01-04", "2026-11-30")
    rows = []
    p = 200.0
    for d in dias:
        p *= np.exp(rng.normal(0.0003, 0.004))          # hueco
        r = rng.standard_t(4, NMIN) * 0.0006
        c = p * np.exp(np.cumsum(r))
        o = np.r_[p, c[:-1]]
        sp = np.abs(rng.normal(0, 0.0003, NMIN)) * c
        idx = pd.date_range(d + pd.Timedelta(hours=9, minutes=30), periods=NMIN, freq="min")
        rows.append(pd.DataFrame({"o": o, "h": np.maximum(o, c) + sp, "l": np.minimum(o, c) - sp, "c": c, "v": 1000.0}, index=idx))
        p = c[-1]
    return pd.concat(rows)


def matrices(df):
    """Una fila por día, 390 columnas (minutos 9:30 … 15:59)."""
    df = df[(df.index.time >= pd.Timestamp("09:30").time()) & (df.index.time < pd.Timestamp("16:00").time())]
    m = (df.index.hour - 9) * 60 + df.index.minute - 30
    d = df.index.tz_localize(None).normalize() if df.index.tz is not None else df.index.normalize()
    X = {}
    for k in "ohlcv":
        t = pd.DataFrame({"d": d, "m": m, "x": df[k].values}).pivot_table(index="d", columns="m", values="x", aggfunc="last")
        t = t.reindex(columns=range(NMIN))
        X[k] = t
    ok = X["c"].notna().sum(axis=1) >= 200          # días completos (o medias sesiones)
    for k in X:
        X[k] = X[k][ok]
    X["c"] = X["c"].ffill(axis=1)
    X["o"] = X["o"].fillna(X["c"])
    X["h"] = X["h"].fillna(X["c"])
    X["l"] = X["l"].fillna(X["c"])
    X["v"] = X["v"].fillna(0)
    return {k: v.values for k, v in X.items()}, X["c"].index


# ─── estrategias: devuelven la rentabilidad de cada día ──────────────
def e_ruido(X, dias):
    o, h, l, c, v = X["o"], X["h"], X["l"], X["c"], X["v"]
    n = len(dias)
    apertura = o[:, 0]
    cierre_ant = np.r_[np.nan, c[:-1, -1]]
    mov = np.abs(c / apertura[:, None] - 1)
    sigma = pd.DataFrame(mov).rolling(14).mean().shift(1).values             # media de los 14 días anteriores
    ret_d = c[:, -1] / cierre_ant - 1
    vol_d = pd.Series(ret_d).rolling(14).std().shift(1).values
    lev = np.clip(0.02 / vol_d, 0, 4)
    vw = np.cumsum(c * v, axis=1) / np.maximum(np.cumsum(v, axis=1), 1)
    sup = np.maximum(apertura, cierre_ant)[:, None] * (1 + sigma)
    inf = np.minimum(apertura, cierre_ant)[:, None] * (1 - sigma)
    checks = list(range(30, NMIN, 30))
    out = np.zeros(n)
    for d in range(n):
        if not np.isfinite(sigma[d, 30]) or not np.isfinite(lev[d]) or not np.isfinite(cierre_ant[d]):
            continue
        pos, r, prev = 0, 0.0, None
        for m in checks + [NMIN - 1]:
            px = c[d, m]
            if prev is not None and pos:
                r += pos * (px / prev - 1)
            nueva = pos
            if m == NMIN - 1:
                nueva = 0
            else:
                if pos == 1 and px < max(sup[d, m], vw[d, m]):
                    nueva = 0
                if pos == -1 and px > min(inf[d, m], vw[d, m]):
                    nueva = 0
                if px > sup[d, m]:
                    nueva = 1
                elif px < inf[d, m]:
                    nueva = -1
            r -= abs(nueva - pos) * COSTE
            pos, prev = nueva, px
        out[d] = r * lev[d]
    return out


def e_orb5(X, dias, objetivo=10.0):
    o, h, l, c = X["o"], X["h"], X["l"], X["c"]
    n = len(dias)
    out = np.zeros(n)
    for d in range(n):
        o0, c4 = o[d, 0], c[d, 4]
        hi, lo = np.nanmax(h[d, :5]), np.nanmin(l[d, :5])
        if c4 == o0 or hi <= lo:
            continue
        lado = 1 if c4 > o0 else -1
        e = o[d, 5]
        stop = lo if lado == 1 else hi
        riesgo = abs(e - stop) / e
        if riesgo <= 0 or (lado == 1 and e <= stop) or (lado == -1 and e >= stop):
            continue
        tp = e * (1 + lado * objetivo * riesgo)
        sal = c[d, -1]
        for m in range(5, NMIN):
            if (lado == 1 and l[d, m] <= stop) or (lado == -1 and h[d, m] >= stop):
                sal = stop
                break
            if (lado == 1 and h[d, m] >= tp) or (lado == -1 and l[d, m] <= tp):
                sal = tp
                break
        lev = min(4.0, 0.01 / riesgo)
        out[d] = lev * (lado * (sal / e - 1) - 2 * COSTE)
    return out


def e_primera30(X, dias, modo):
    o, c = X["o"], X["c"]
    s = np.sign(c[:, 29] / o[:, 0] - 1)
    if modo == "resto":
        r = c[:, -1] / c[:, 29] - 1
    else:
        r = c[:, -1] / c[:, 359] - 1
    return s * r - 2 * COSTE * (s != 0)


def e_hueco(X, dias, modo, umbral=0.003):
    o, c = X["o"], X["c"]
    cierre_ant = np.r_[np.nan, c[:-1, -1]]
    g = o[:, 0] / cierre_ant - 1
    s = np.where(g > umbral, 1, np.where(g < -umbral, -1, 0)) * (1 if modo == "seguir" else -1)
    return np.nan_to_num(s * (c[:, -1] / o[:, 0] - 1) - 2 * COSTE * (s != 0))


# ─── métricas ────────────────────────────────────────────────────────
def metricas(r):
    r = r.dropna()
    if len(r) < 50 or r.std() == 0:
        return {}
    eq = (1 + r).cumprod()
    años = len(r) / 252
    m = (1 + r).resample("ME").prod() - 1
    return {"cagr": round(float(eq.iloc[-1] ** (1 / años) - 1), 3), "maxdd": round(float((eq / eq.cummax() - 1).min()), 3),
            "sharpe": round(float(r.mean() / r.std() * np.sqrt(252)), 2), "dias_operados": round(float((r != 0).mean()), 2),
            "meses_pos": round(float((m > 0).mean()), 2)}


def curva(r):
    eq = (1 + r).cumprod().resample("W").last().dropna()
    return [[d.strftime("%Y-%m-%d"), round(float(v), 4)] for d, v in eq.items()]


def informe(bloques):
    os.makedirs(os.path.dirname(HTML), exist_ok=True)
    html = """<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Intradía S&P y Nasdaq</title><script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<style>body{font-family:-apple-system,system-ui,sans-serif;background:#0f1a24;color:#e6edf3;margin:0 auto;padding:18px;max-width:1100px}
h1{font-size:24px}h2{font-size:18px;margin-top:28px}p{color:#9fb0c0;font-size:14px}.c{background:#17232f;border-radius:14px;padding:14px;margin:12px 0}
table{width:100%;border-collapse:collapse;font-size:13px}td,th{padding:6px;border-bottom:1px solid #26374a;text-align:right}td:first-child,th:first-child{text-align:left}
.g{color:#3ecf8e}.b{color:#f2555a}</style></head><body><h1>Intradía en S&P 500 y Nasdaq</h1>
<p>Generado GEN. Todas cierran al final del día. Con costes de 0,01 % por lado. "Días de caída": días en que el índice cae más de un 1 %.</p><div id="z"></div>
<script>const B=DATA;const P=v=>v==null?'—':(v*100).toFixed(1)+' %';const col=['#9fb0c0','#e8833a','#3b82f6','#3ecf8e','#c084fc','#f2c94c'];
B.forEach((b,k)=>{const d=document.createElement('div');d.innerHTML=`<h2>${b.titulo}</h2><div class="c"><canvas id="c${k}" height="120"></canvas></div><div class="c"><table>
<tr><th>Estrategia</th><th>Rent./año</th><th>Caída máx.</th><th>Sharpe</th><th>Sharpe entreno</th><th>Sharpe prueba</th><th>Media en días de caída</th></tr>${b.filas.map(f=>`<tr><td>${f.n}</td><td class="${f.m.cagr>0?'g':'b'}">${P(f.m.cagr)}</td><td class="b">${P(f.m.maxdd)}</td><td>${f.m.sharpe}</td><td>${f.e??'—'}</td><td>${f.p??'—'}</td><td class="${f.caida>0?'g':'b'}">${P(f.caida)}</td></tr>`).join('')}</table></div>`;
document.getElementById('z').appendChild(d);const lab=b.series[0].curva.map(c=>c[0]);
new Chart(document.getElementById('c'+k),{type:'line',data:{labels:lab,datasets:b.series.map((s,i)=>{const m=new Map(s.curva);return {label:s.n,data:lab.map(x=>m.has(x)?(m.get(x)-1)*100:null),borderColor:col[i%col.length],borderWidth:i?2:1.5,pointRadius:0,spanGaps:true}})},
options:{scales:{x:{ticks:{color:'#9fb0c0',maxTicksLimit:10}},y:{ticks:{color:'#9fb0c0',callback:v=>v+' %'},grid:{color:'#26374a'}}},plugins:{legend:{labels:{color:'#e6edf3',boxWidth:12}}}}});});
</script></body></html>""".replace("DATA", json.dumps(bloques, ensure_ascii=False)).replace("GEN", time.strftime("%Y-%m-%d %H:%M"))
    with open(HTML, "w") as f:
        f.write(html)


def run():
    test = os.environ.get("TEST") == "1"
    t0 = time.time()
    res, bloques = {}, []
    for k, sym in enumerate(("SPY", "QQQ")):
        df = falsos(k) if test else alpaca(sym)
        X, dias = matrices(df)
        log(f"{sym}: {len(dias)} días ({time.time() - t0:.0f}s)")
        bh = pd.Series(X["c"][:, -1], index=dias).pct_change().fillna(0)
        caida = bh < -0.01
        E = {"RUIDO (Beat the Market)": e_ruido(X, dias), "ORB5": e_orb5(X, dias),
             "PRIMERA30 → cierre": e_primera30(X, dias, "resto"), "PRIMERA30 → última media hora": e_primera30(X, dias, "ultima"),
             "HUECO seguir": e_hueco(X, dias, "seguir"), "HUECO en contra": e_hueco(X, dias, "contra")}
        filas = [{"n": "Comprar y mantener", "m": metricas(bh), "e": metricas(bh[bh.index < CORTE]).get("sharpe"),
                  "p": metricas(bh[bh.index >= CORTE]).get("sharpe"), "caida": round(float(bh[caida].mean()), 4)}]
        series = [{"n": "Comprar y mantener", "curva": curva(bh)}]
        log(f"\n══════ {sym} — comprar y mantener {filas[0]['m']} ══════")
        R = {}
        for n, r in E.items():
            r = pd.Series(np.nan_to_num(r), index=dias)
            R[n] = r
            f = {"n": n, "m": metricas(r), "e": metricas(r[r.index < CORTE]).get("sharpe"), "p": metricas(r[r.index >= CORTE]).get("sharpe"),
                 "caida": round(float(r[caida].mean()), 4), "por_año": {str(y): round(float((1 + x).prod() - 1), 3) for y, x in r.groupby(r.index.year)}}
            filas.append(f)
            series.append({"n": n, "curva": curva(r)})
            log(f"{n:32s} {f['m']} | sharpe entreno {f['e']} prueba {f['p']} | media en días de caída {f['caida']:+.4f}")
            log(f"{'':32s} por año: {f['por_año']}")
        # correlación con el índice (lo que se busca: que no dependa de que suba)
        cor = {n: round(float(r.corr(bh)), 2) for n, r in R.items()}
        log(f"correlación con el índice: {cor}")
        res[sym] = {"filas": filas, "correlacion": cor}
        bloques.append({"titulo": sym, "series": series, "filas": filas})
    informe(bloques)
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump({"generado": time.strftime("%Y-%m-%d %H:%M"), "res": res}, fh, ensure_ascii=False, default=str)
    log(f"\nGuardado {OUT} y {HTML} ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    run()
